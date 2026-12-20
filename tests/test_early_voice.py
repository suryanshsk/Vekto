import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from core.config import VektoConfig
from desktop.voice_engine import LocalWhisperListener


class FakeModel:
    def __init__(self, fail_first=False):
        self.calls = []
        self._lock = threading.Lock()
        self.fail_first = fail_first

    def transcribe(self, audio, **_kwargs):
        with self._lock:
            self.calls.append((audio.size, time.perf_counter()))
            should_fail = self.fail_first and len(self.calls) == 1
        if should_fail:
            raise RuntimeError("simulated early transcription failure")
        time.sleep(0.01)
        return [SimpleNamespace(text="open chrome")], None


class FakeInputStream:
    def __init__(self, chunks):
        self.chunks = iter(chunks)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _chunk_size):
        time.sleep(0.005)
        return next(self.chunks), False


def audio_chunk(voiced=False):
    value = 0.1 if voiced else 0.0
    return np.full((1600, 1), value, dtype=np.float32)


class EarlyVoiceTests(unittest.TestCase):
    def _listener_and_stream(self, chunks, model):
        config = VektoConfig(vad_silence_duration=0.9)
        with patch("desktop.voice_engine.WhisperModel", return_value=model):
            listener = LocalWhisperListener(config=config)
        stream_patch = patch("desktop.voice_engine.sd.InputStream", return_value=FakeInputStream(chunks))
        return listener, stream_patch

    def test_early_result_is_reused_when_speech_stays_ended(self):
        model = FakeModel()
        chunks = [audio_chunk() for _ in range(3)]
        chunks += [audio_chunk(True) for _ in range(4)]
        chunks += [audio_chunk() for _ in range(9)]
        listener, stream_patch = self._listener_and_stream(chunks, model)
        with stream_patch:
            audio = listener.record_until_silence(max_seconds=5)
        with listener._early_lock:
            self.assertIsNotNone(listener._early_future)
            self.assertTrue(listener._early_future.done())
        self.assertEqual(listener.transcribe(audio), "open chrome")
        self.assertEqual(len(model.calls), 1)

    def test_speech_after_early_snapshot_forces_full_audio_transcription(self):
        model = FakeModel()
        chunks = [audio_chunk() for _ in range(3)]
        chunks += [audio_chunk(True) for _ in range(4)]
        chunks += [audio_chunk() for _ in range(3)]
        chunks += [audio_chunk(True) for _ in range(2)]
        chunks += [audio_chunk() for _ in range(9)]
        listener, stream_patch = self._listener_and_stream(chunks, model)
        with stream_patch:
            audio = listener.record_until_silence(max_seconds=5)
        self.assertEqual(listener.transcribe(audio), "open chrome")
        self.assertEqual(len(model.calls), 2)

    def test_early_transcription_error_falls_back_to_full_audio(self):
        model = FakeModel(fail_first=True)
        chunks = [audio_chunk() for _ in range(3)]
        chunks += [audio_chunk(True) for _ in range(4)]
        chunks += [audio_chunk() for _ in range(9)]
        listener, stream_patch = self._listener_and_stream(chunks, model)
        with stream_patch:
            audio = listener.record_until_silence(max_seconds=5)
        self.assertEqual(listener.transcribe(audio), "open chrome")
        self.assertEqual(len(model.calls), 2)


if __name__ == "__main__":
    unittest.main()
