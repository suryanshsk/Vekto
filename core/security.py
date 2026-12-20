import hmac
import os
import secrets
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from fastapi import Header, HTTPException, status

VEKTO_DIR = Path.home() / ".vekto"
TOKEN_PATH = VEKTO_DIR / "session.token"

ALLOWED_KEYS = {
    "enter", "tab", "escape", "backspace", "space",
    "up", "down", "left", "right", "delete",
}
ALLOWED_BROWSER_SHORTCUTS = frozenset({"next_tab", "previous_tab", "new_tab"})


def ensure_vekto_dir() -> Path:
    VEKTO_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(VEKTO_DIR, 0o700)
    except OSError:
        pass
    return VEKTO_DIR


def get_or_create_session_token() -> str:
    ensure_vekto_dir()
    if TOKEN_PATH.exists():
        token = TOKEN_PATH.read_text(encoding="utf-8").strip()
        if len(token) >= 32:
            return token

    token = secrets.token_urlsafe(32)
    TOKEN_PATH.write_text(token, encoding="utf-8")
    try:
        os.chmod(TOKEN_PATH, 0o600)
    except OSError:
        pass
    return token


def verify_session_token(x_vekto_token: Optional[str] = Header(default=None)) -> None:
    expected = get_or_create_session_token()
    if not x_vekto_token or not hmac.compare_digest(x_vekto_token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Vekto-Token",
        )


def validate_safe_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Blocked unsafe URL scheme or missing host: {url}")
    return url.strip()


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}...{value[-4:]}"
