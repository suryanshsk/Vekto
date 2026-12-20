import math
import threading
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Optional

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

from core.config import VektoConfig, load_config

_listener: "LocalWhisperListener | None" = None
_listener_lock = threading.Lock()
_model_inference_lock = threading.Lock()
_early_transcription_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vekto-whisper-early")


class LocalWhisperListener:
    def __init__(self, sample_rate: int = 16000, device: str = "auto", config: Optional[VektoConfig] = None):
        cfg = config or load_config()
        self.cfg = cfg
        self.sample_rate = sample_rate
        compute_type = "float16" if device == "cuda" else "int8"
        self.model = WhisperModel(cfg.whisper_model, device=device, compute_type=compute_type)
        self._early_lock = threading.Lock()
        self._early_future: Optional[Future[str]] = None
        self._early_snapshot_size = 0
        self._early_valid = False

    def _clear_early_transcription(self) -> None:
        with self._early_lock:
            future = self._early_future
            self._early_future = None
            self._early_snapshot_size = 0
            self._early_valid = False
        if future and not future.done():
            future.cancel()

    def _start_early_transcription(self, frames: list[np.ndarray]) -> None:
        snapshot = np.concatenate(frames, axis=0).flatten()
        with self._early_lock:
            if self._early_future is not None:
                return
            self._early_snapshot_size = snapshot.size
            self._early_valid = True
            self._early_future = _early_transcription_pool.submit(self._transcribe_full, snapshot)
        print("[Vekto Whisper] Early transcription started during the end-of-speech pause.", flush=True)

    def _invalidate_early_transcription(self) -> None:
        with self._early_lock:
            future = self._early_future
            if future is None or not self._early_valid:
                return
            self._early_valid = False
        if not future.running():
            future.cancel()

    def record_until_silence(
        self,
        max_seconds: int = 10,
        min_voiced_chunks: int = 2,
        pre_roll_seconds: float = 0.3,
    ) -> np.ndarray:
        self._clear_early_transcription()
        silence_threshold = self.cfg.vad_silence_threshold
        silence_duration = self.cfg.vad_silence_duration
        frames = []
        pre_roll = deque(maxlen=max(0, round(pre_roll_seconds / 0.1)))
        speech_started = False
        silent_chunks = 0
        voiced_chunks = 0
        chunk_size = int(self.sample_rate * 0.1)
        max_chunks = int(max_seconds / 0.1)
        needed_silent_chunks = int(silence_duration / 0.1)
        early_silent_chunks = max(1, math.ceil(0.3 / 0.1))

        with sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="float32") as stream:
            print(f"[Vekto Whisper:{self.cfg.whisper_model}] Listening...")
            for _ in range(max_chunks):
                chunk, _ = stream.read(chunk_size)
                energy = float(np.sqrt(np.mean(chunk ** 2)))
                if not speech_started:
                    if energy < silence_threshold:
                        pre_roll.append(chunk)
                        continue
                    frames.extend(pre_roll)
                    frames.append(chunk)
                    speech_started = True
                    voiced_chunks += 1
                    silent_chunks = 0
                    continue

                frames.append(chunk)
                early_pending = self._has_early_transcription()
                if early_pending and energy >= silence_threshold * 0.5:
                    self._invalidate_early_transcription()
                if energy < silence_threshold:
                    silent_chunks += 1
                    if (
                        silent_chunks >= early_silent_chunks
                        and voiced_chunks >= min_voiced_chunks
                        and not early_pending
                    ):
                        self._start_early_transcription(frames)
                    if silent_chunks >= needed_silent_chunks:
                        break
                else:
                    voiced_chunks += 1
                    silent_chunks = 0

        if voiced_chunks < min_voiced_chunks:
            return np.empty(0, dtype=np.float32)
        return np.concatenate(frames, axis=0).flatten()

    def transcribe(self, audio: np.ndarray) -> str:
        if audio.size == 0:
            self._clear_early_transcription()
            return ""
        with self._early_lock:
            early_future = self._early_future
            early_valid = self._early_valid and self._early_snapshot_size <= audio.size
            self._early_future = None
            self._early_snapshot_size = 0
            self._early_valid = False
        if early_future is not None:
            try:
                early_text = early_future.result()
            except Exception as exc:
                print(f"[Vekto Whisper] Early transcription failed; retrying full audio: {exc!r}", flush=True)
            else:
                if early_valid:
                    if early_text:
                        return early_text
                    print("[Vekto Whisper] Early transcription was empty; retrying full audio.", flush=True)
                else:
                    print("[Vekto Whisper] Speech continued after the early snapshot; transcribing full audio.", flush=True)
        return self._transcribe_full(audio)

    def _has_early_transcription(self) -> bool:
        with self._early_lock:
            return self._early_future is not None

    def _transcribe_full(self, audio: np.ndarray) -> str:
        if audio.size == 0:
            return ""
        with _model_inference_lock:
            segments, _ = self.model.transcribe(
                audio,
                beam_size=5,
                language=self.cfg.whisper_language or "en",
                initial_prompt="Hey Vekto, open Chrome, open YouTube, open WhatsApp, search, book a ticket",
                no_speech_threshold=0.6,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500},
            )
            return " ".join(seg.text.strip() for seg in segments).strip()


def get_voice_listener() -> LocalWhisperListener:
    global _listener
    with _listener_lock:
        cfg = load_config()
        if _listener is None or _listener.cfg.whisper_model != cfg.whisper_model:
            _listener = LocalWhisperListener(device="auto", config=cfg)
        else:
            _listener.cfg = cfg
        return _listener
