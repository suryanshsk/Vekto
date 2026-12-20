from __future__ import annotations

import threading
import traceback

import httpx

from core.config import load_config
from core.security import get_or_create_session_token
from desktop.agent_status import set_agent_status, set_last_action, set_last_transcript

def _wake_phrases(configured: str) -> set[tuple[str, ...]]:
    phrases = {
        tuple(configured.casefold().split()),
        ("vekto",),
        ("hey", "vekto"),
        ("vector",),
        ("hey", "vector"),
        ("hey", "vikto"),
        ("hey", "vectar"),
    }
    return {phrase for phrase in phrases if phrase}


def _extract_command(text: str, phrases: set[tuple[str, ...]]) -> tuple[bool, str]:
    words = text.split()
    normalized = [word.strip(".,!?;:").casefold() for word in words]
    for phrase in sorted(phrases, key=len, reverse=True):
        size = len(phrase)
        for start in range(len(normalized) - size + 1):
            if normalized[start:start + size] == list(phrase):
                command = words[:start] + words[start + size:]
                return True, " ".join(command).strip(" ,.!?;:")
    return False, ""


class WakeWordDaemon:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._active = False
        self._state_lock = threading.Lock()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        config = load_config()
        if not config.always_listen:
            print("[Wake Daemon] Not started - always_listen is disabled.", flush=True)
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="vekto-wake-daemon", daemon=True)
        print(f"[Wake Daemon] Started - listening for: {config.wake_word}", flush=True)
        self._thread.start()

    def is_running(self) -> bool:
        with self._state_lock:
            return bool(
                self._thread
                and self._thread.is_alive()
                and not self._stop.is_set()
                and self._active
            )

    def _set_active(self, active: bool) -> None:
        with self._state_lock:
            self._active = active

    def stop(self) -> None:
        self._stop.set()
        self._set_active(False)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=6)
        set_agent_status("idle")

    def _run(self) -> None:
        while not self._stop.is_set():
            config = load_config()
            if not config.always_listen:
                self._set_active(False)
                set_agent_status("idle")
                self._stop.wait(1)
                continue
            iteration_failed = False
            try:
                from desktop.voice_engine import get_voice_listener

                listener = get_voice_listener()
                self._set_active(True)
                set_agent_status("listening")
                audio = listener.record_until_silence(
                    max_seconds=5,
                    min_voiced_chunks=2,
                    pre_roll_seconds=0.3,
                )
                print(f"[Wake Daemon] Microphone capture: {audio.size} samples.", flush=True)
                if audio.size == 0:
                    print("[Wake Daemon] Transcript: <silence rejected by VAD>.", flush=True)
                    continue
                transcript = listener.transcribe(audio)
                print(f"[Wake Daemon] Transcript: {transcript or '<no speech detected>'}", flush=True)
                if not transcript:
                    continue
                set_last_transcript(transcript)

                triggered, command = _extract_command(transcript, _wake_phrases(config.wake_word))
                if not triggered and not config.require_wake_word:
                    triggered = True
                    command = transcript.strip()
                if not triggered:
                    continue

                print("[Wake Daemon] Wake phrase/direct command accepted.", flush=True)
                set_agent_status("thinking")
                base_url = f"http://{config.server_host}:{config.server_port}"
                token = get_or_create_session_token()
                headers = {"X-Vekto-Token": token}
                if len(command) >= 2:
                    set_last_action("Processing voice command...")
                    response = httpx.post(
                        f"{base_url}/command",
                        headers=headers,
                        json={"text": command, "device": "wake_word"},
                        timeout=90.0,
                    )
                else:
                    set_last_action("Listening for your command...")
                    response = httpx.post(f"{base_url}/wake", headers=headers, timeout=90.0)
                response.raise_for_status()
            except Exception as exc:
                iteration_failed = True
                self._set_active(False)
                set_agent_status("error")
                set_last_action("Voice listener error")
                print(f"[Wake Daemon] Exception: {exc!r}", flush=True)
                traceback.print_exc()
                self._stop.wait(3)
            finally:
                if not self._stop.is_set() and load_config().always_listen:
                    set_agent_status("error" if iteration_failed else "listening")
                else:
                    self._set_active(False)
                    set_agent_status("idle")


_daemon = WakeWordDaemon()


def start_wake_daemon() -> None:
    _daemon.start()


def stop_wake_daemon() -> None:
    _daemon.stop()


def wake_daemon_running() -> bool:
    return _daemon.is_running()


if __name__ == "__main__":
    import time

    start_wake_daemon()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop_wake_daemon()
