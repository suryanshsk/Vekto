import base64
import os
from typing import Optional

import httpx
from google import genai
from google.genai import types

from core.config import load_config


def ask_llm(system_prompt: str, user_prompt: str, image_b64: Optional[str] = None) -> str:
    """Unified config-driven LLM caller supporting Google Gemini and NVIDIA NIM."""
    cfg = load_config()

    if cfg.provider == "nvidia":
        api_key = cfg.nvidia_api_key or os.getenv("NVIDIA_API_KEY", "")
        if not api_key:
            raise RuntimeError("Missing NVIDIA API key. Add it in Vekto Settings.")

        user_content: object = user_prompt
        if image_b64:
            user_content = [
                {"type": "text", "text": user_prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ]

        endpoint = f"{cfg.nvidia_base_url.rstrip('/')}/chat/completions"
        resp = httpx.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": cfg.nvidia_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
                "temperature": 0.1,
                "max_tokens": 1024,
            },
            timeout=45.0,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    api_key = cfg.gemini_api_key or os.getenv("GEMINI_API_KEY", "")
    if not api_key:
        raise RuntimeError("Missing Gemini API key. Add it in Vekto Settings.")

    client = genai.Client(api_key=api_key)
    contents: list = []
    if image_b64:
        contents.append(types.Part.from_bytes(data=base64.b64decode(image_b64), mime_type="image/jpeg"))
    contents.append(user_prompt)

    resp = client.models.generate_content(
        model=cfg.gemini_model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.1,
        ),
    )
    return resp.text or ""
