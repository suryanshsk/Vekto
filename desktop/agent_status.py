import threading
import time

_lock = threading.Lock()
_status = "idle"
_state_updated_at = time.time()
_last_transcript = ""
_last_transcript_at = 0.0
_last_transcript_monotonic = 0.0
_last_action = ""
_last_action_at = 0.0


def set_agent_status(value: str) -> None:
    global _status, _state_updated_at
    if value not in {"idle", "listening", "thinking", "acting", "error"}:
        raise ValueError(f"Unsupported Vekto state: {value}")
    with _lock:
        if _status != value:
            _status = value
            _state_updated_at = time.time()


def set_last_transcript(value: str) -> None:
    global _last_transcript, _last_transcript_at, _last_transcript_monotonic
    with _lock:
        _last_transcript = value.strip()
        _last_transcript_at = time.time()
        _last_transcript_monotonic = time.monotonic()


def set_last_action(value: str) -> None:
    global _last_action, _last_action_at
    with _lock:
        _last_action = value.strip()[:200]
        _last_action_at = time.time()


def get_agent_status() -> dict:
    with _lock:
        transcript = _last_transcript
        if time.monotonic() - _last_transcript_monotonic > 4:
            transcript = ""
        return {
            "state": _status,
            "state_updated_at": _state_updated_at,
            "last_transcript": transcript,
            "last_transcript_at": _last_transcript_at,
            "last_action": _last_action,
            "last_action_at": _last_action_at,
            "updated_at": _state_updated_at,
        }
