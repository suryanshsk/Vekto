import base64
import json
import os
from typing import Iterator, Optional
from urllib.parse import urlsplit

import httpx
from google import genai
from google.genai import types

from core.config import VektoConfig, load_config

_REQUIRED_KEYS = {
    "gemini": ("gemini_api_key", "GEMINI_API_KEY"),
    "nvidia": ("nvidia_api_key", "NVIDIA_API_KEY"),
    "openai": ("openai_api_key", "OPENAI_API_KEY"),
    "anthropic": ("anthropic_api_key", "ANTHROPIC_API_KEY"),
    "openrouter": ("openrouter_api_key", "OPENROUTER_API_KEY"),
    "openai-compatible": ("openai_compatible_api_key", "OPENAI_COMPATIBLE_API_KEY"),
}
_OPENAI_COMPATIBLE_PROVIDERS = {"nvidia", "openai", "openrouter", "ollama", "lmstudio", "openai-compatible"}


def _provider_config(config: VektoConfig) -> tuple[str, str, str]:
    if config.provider == "nvidia":
        return config.nvidia_model, config.nvidia_base_url, "NVIDIA_API_KEY"
    if config.provider == "openai":
        return config.openai_model, "https://api.openai.com/v1", "OPENAI_API_KEY"
    if config.provider == "openrouter":
        return config.openrouter_model, "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"
    if config.provider == "ollama":
        return config.ollama_model, config.ollama_base_url, ""
    if config.provider == "lmstudio":
        return config.lmstudio_model, config.lmstudio_base_url, ""
    if config.provider == "openai-compatible":
        return config.openai_compatible_model, config.openai_compatible_base_url, "OPENAI_COMPATIBLE_API_KEY"
    raise ValueError(f"{config.provider!r} is not an OpenAI-compatible provider.")


def _api_key(config: VektoConfig, provider: str) -> str:
    if provider in {"ollama", "lmstudio"}:
        return ""
    config_field, env_name = _REQUIRED_KEYS[provider]
    value = getattr(config, config_field) or os.getenv(env_name, "")
    if not value:
        raise RuntimeError(f"Missing {provider} API key. Add it in Vekto Settings or set {env_name}.")
    return value


def _validate_api_base(base_url: str) -> str:
    parsed = urlsplit(base_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Provider base URL must be an http(s) URL without credentials, query, or fragment.")
    if parsed.scheme == "http" and parsed.hostname.casefold() not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Remote provider base URLs must use HTTPS.")
    return base_url.rstrip("/")


def _openai_content(user_prompt: str, image_b64: Optional[str]) -> object:
    if not image_b64:
        return user_prompt
    return [
        {"type": "text", "text": user_prompt},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
    ]


def _stream_openai_compatible(
    config: VektoConfig,
    system_prompt: str,
    user_prompt: str,
    image_b64: Optional[str],
) -> Iterator[str]:
    model, base_url, _ = _provider_config(config)
    base_url = _validate_api_base(base_url)
    key = _api_key(config, config.provider)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

    with httpx.Client(timeout=45.0) as client:
        with client.stream(
            "POST",
            f"{base_url}/chat/completions",
            headers=headers,
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": _openai_content(user_prompt, image_b64)},
                ],
                "temperature": 0.1,
                "max_tokens": 1024,
                "stream": True,
            },
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                choices = chunk.get("choices", [])
                if not choices:
                    continue
                text = choices[0].get("delta", {}).get("content")
                if isinstance(text, str) and text:
                    yield text


def _stream_anthropic(
    config: VektoConfig,
    system_prompt: str,
    user_prompt: str,
    image_b64: Optional[str],
) -> Iterator[str]:
    key = _api_key(config, "anthropic")
    content: list[dict] = [{"type": "text", "text": user_prompt}]
    if image_b64:
        content.insert(
            0,
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64},
            },
        )

    with httpx.Client(timeout=45.0) as client:
        with client.stream(
            "POST",
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": config.anthropic_model,
                "system": system_prompt,
                "messages": [{"role": "user", "content": content}],
                "max_tokens": 1024,
                "temperature": 0.1,
                "stream": True,
            },
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:].strip())
                if event.get("type") == "content_block_delta":
                    text = event.get("delta", {}).get("text")
                    if isinstance(text, str) and text:
                        yield text
                elif event.get("type") == "error":
                    raise RuntimeError(f"Anthropic streaming error: {event.get('error', {}).get('message', 'unknown error')}")


def stream_llm_response(
    system_prompt: str,
    user_prompt: str,
    image_b64: Optional[str] = None,
) -> Iterator[str]:
    """Yield response text from the configured hosted or local model."""
    config = load_config()
    if config.provider == "gemini":
        key = _api_key(config, "gemini")
        content: list = []
        if image_b64:
            content.append(types.Part.from_bytes(data=base64.b64decode(image_b64), mime_type="image/jpeg"))
        content.append(user_prompt)
        client = genai.Client(api_key=key)
        for chunk in client.models.generate_content_stream(
            model=config.gemini_model,
            contents=content,
            config=types.GenerateContentConfig(system_instruction=system_prompt, temperature=0.1),
        ):
            if chunk.text:
                yield chunk.text
        return

    if config.provider == "anthropic":
        yield from _stream_anthropic(config, system_prompt, user_prompt, image_b64)
        return
    if config.provider in _OPENAI_COMPATIBLE_PROVIDERS:
        yield from _stream_openai_compatible(config, system_prompt, user_prompt, image_b64)
        return
    raise ValueError(f"Unsupported Vekto provider: {config.provider}")


def ask_llm(system_prompt: str, user_prompt: str, image_b64: Optional[str] = None) -> str:
    """Collect a complete response from the configured provider."""
    return "".join(stream_llm_response(system_prompt, user_prompt, image_b64))
