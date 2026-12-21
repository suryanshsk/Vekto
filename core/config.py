import json
import logging
import os
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from core.security import ensure_vekto_dir, mask_secret

logger = logging.getLogger(__name__)
CONFIG_PATH = Path.home() / ".vekto" / "config.json"
_config_warning_logged = False

ProviderName = Literal[
    "gemini",
    "nvidia",
    "openai",
    "anthropic",
    "openrouter",
    "ollama",
    "lmstudio",
    "openai-compatible",
]
ExecutionMode = Literal["drive", "dry_run"]


class VektoConfig(BaseModel):
    provider: ProviderName = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = Field(default_factory=lambda: os.getenv("VEKTO_GEMINI_MODEL", "gemini-3.5-flash-lite"))
    nvidia_api_key: str = ""
    nvidia_model: str = Field(default_factory=lambda: os.getenv("VEKTO_NVIDIA_MODEL", "meta/llama-3.3-70b-instruct"))
    nvidia_base_url: str = Field(default_factory=lambda: os.getenv("VEKTO_NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"))
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-3-5-haiku-latest"
    openrouter_api_key: str = ""
    openrouter_model: str = "openai/gpt-4.1-mini"
    ollama_model: str = "qwen2.5:7b"
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    lmstudio_model: str = "local-model"
    lmstudio_base_url: str = "http://127.0.0.1:1234/v1"
    openai_compatible_api_key: str = ""
    openai_compatible_model: str = "local-model"
    openai_compatible_base_url: str = "http://127.0.0.1:8000/v1"
    wake_word: str = Field(default="hey vekto", min_length=2, max_length=40)
    server_host: str = Field(default_factory=lambda: os.getenv("VEKTO_HOST", "127.0.0.1"))
    server_port: int = Field(default_factory=lambda: int(os.getenv("VEKTO_PORT", "8000")), ge=1024, le=65535)
    rate_limit_per_min: int = Field(default=60, ge=5, le=600)
    whisper_model: str = Field(default_factory=lambda: os.getenv("VEKTO_WHISPER_MODEL", "base"))
    whisper_language: str = "en"
    vad_silence_threshold: float = Field(default=0.015, gt=0.0, lt=1.0)
    vad_silence_duration: float = Field(default=0.9, gt=0.2, lt=10.0)
    always_listen: bool = True
    require_wake_word: bool = True
    browser_start_url: str = "https://www.google.com"
    browser_max_steps: int = Field(default=12, ge=1, le=40)
    browser_persistent_context: bool = True
    execution_mode: ExecutionMode = "drive"


class ConfigUpdate(BaseModel):
    provider: Optional[ProviderName] = None
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    nvidia_api_key: Optional[str] = None
    nvidia_model: Optional[str] = None
    nvidia_base_url: Optional[str] = None
    openai_api_key: Optional[str] = None
    openai_model: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    anthropic_model: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    openrouter_model: Optional[str] = None
    ollama_model: Optional[str] = None
    ollama_base_url: Optional[str] = None
    lmstudio_model: Optional[str] = None
    lmstudio_base_url: Optional[str] = None
    openai_compatible_api_key: Optional[str] = None
    openai_compatible_model: Optional[str] = None
    openai_compatible_base_url: Optional[str] = None
    wake_word: Optional[str] = Field(default=None, min_length=2, max_length=40)
    server_port: Optional[int] = Field(default=None, ge=1024, le=65535)
    whisper_model: Optional[str] = None
    whisper_language: Optional[str] = None
    always_listen: Optional[bool] = None
    require_wake_word: Optional[bool] = None
    browser_start_url: Optional[str] = None
    browser_max_steps: Optional[int] = Field(default=None, ge=1, le=40)
    browser_persistent_context: Optional[bool] = None
    execution_mode: Optional[ExecutionMode] = None


def _read_config_file() -> VektoConfig:
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
    return VektoConfig(**data)


def load_config() -> VektoConfig:
    global _config_warning_logged
    if not CONFIG_PATH.exists():
        _config_warning_logged = False
        return VektoConfig()
    try:
        config = _read_config_file()
        _config_warning_logged = False
        return config
    except Exception as exc:
        if not _config_warning_logged:
            logger.warning("Unable to parse Vekto config at %s: %s", CONFIG_PATH, exc)
            _config_warning_logged = True
        return VektoConfig()


def save_config(update: ConfigUpdate) -> VektoConfig:
    ensure_vekto_dir()
    if CONFIG_PATH.exists():
        try:
            current = _read_config_file().model_dump()
        except Exception as exc:
            raise RuntimeError(
                f"Refusing to overwrite invalid Vekto config at {CONFIG_PATH}; fix the file first."
            ) from exc
    else:
        current = VektoConfig().model_dump()
    patch = update.model_dump(exclude_none=True)

    for key_field in (
        "gemini_api_key",
        "nvidia_api_key",
        "openai_api_key",
        "anthropic_api_key",
        "openrouter_api_key",
        "openai_compatible_api_key",
    ):
        if key_field in patch and not patch[key_field].strip():
            patch.pop(key_field)

    if "wake_word" in patch:
        patch["wake_word"] = patch["wake_word"].strip().lower()

    current.update(patch)
    cfg = VektoConfig(**current)
    CONFIG_PATH.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass
    return cfg


def get_public_config() -> dict:
    cfg = load_config()
    return {
        "provider": cfg.provider,
        "gemini_api_key_masked": mask_secret(cfg.gemini_api_key),
        "gemini_model": cfg.gemini_model,
        "nvidia_api_key_masked": mask_secret(cfg.nvidia_api_key),
        "nvidia_model": cfg.nvidia_model,
        "nvidia_base_url": cfg.nvidia_base_url,
        "openai_api_key_masked": mask_secret(cfg.openai_api_key),
        "openai_model": cfg.openai_model,
        "anthropic_api_key_masked": mask_secret(cfg.anthropic_api_key),
        "anthropic_model": cfg.anthropic_model,
        "openrouter_api_key_masked": mask_secret(cfg.openrouter_api_key),
        "openrouter_model": cfg.openrouter_model,
        "ollama_model": cfg.ollama_model,
        "ollama_base_url": cfg.ollama_base_url,
        "lmstudio_model": cfg.lmstudio_model,
        "lmstudio_base_url": cfg.lmstudio_base_url,
        "openai_compatible_api_key_masked": mask_secret(cfg.openai_compatible_api_key),
        "openai_compatible_model": cfg.openai_compatible_model,
        "openai_compatible_base_url": cfg.openai_compatible_base_url,
        "wake_word": cfg.wake_word,
        "server_port": cfg.server_port,
        "whisper_model": cfg.whisper_model,
        "whisper_language": cfg.whisper_language,
        "always_listen": cfg.always_listen,
        "require_wake_word": cfg.require_wake_word,
        "browser_start_url": cfg.browser_start_url,
        "browser_max_steps": cfg.browser_max_steps,
        "browser_persistent_context": cfg.browser_persistent_context,
        "execution_mode": cfg.execution_mode,
    }
