"""Push-to-talk recording and on-device speech recognition.

Recognition runs locally with faster-whisper: no audio leaves the machine, and
there is no network round trip between releasing the key and getting text.
Push-to-talk also removes the pause a voice-activity detector would need to
decide that you have finished speaking.
"""

from __future__ import annotations

import threading

SAMPLE_RATE = 16000


class Recorder:
    def __init__(self) -> None:
        self._stream = None
        self._chunks: list = []
        self._lock = threading.Lock()

    def start(self) -> None:
        import sounddevice as sd

        with self._lock:
            if self._stream is not None:
                return
            self._chunks = []

            def callback(indata, frames, time, status) -> None:
                self._chunks.append(indata.copy())

            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback
            )
            self._stream.start()

    def stop(self):
        """Stop recording and return mono float32 audio at 16 kHz."""
        import numpy as np

        with self._lock:
            stream, self._stream = self._stream, None
            if stream is None:
                return np.zeros(0, dtype="float32")
            stream.stop()
            stream.close()
            if not self._chunks:
                return np.zeros(0, dtype="float32")
            return np.concatenate(self._chunks).reshape(-1)


class Transcriber:
    def __init__(self, model: str = "small", language: str = "auto") -> None:
        self.model_name = model
        self.language = None if language in ("", "auto") else language
        self._model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        """Load the model (downloads it on first use). Safe to call from any thread."""
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(self.model_name, device="auto", compute_type="int8")

    def transcribe(self, audio) -> str:
        if len(audio) < SAMPLE_RATE * 0.25:
            return ""
        self.load()
        assert self._model is not None
        segments, _ = self._model.transcribe(
            audio,
            language=self.language,
            beam_size=1,
            condition_on_previous_text=False,
            without_timestamps=True,
            # Nudges Chinese output towards simplified characters; harmless for other languages.
            initial_prompt="以下是普通话的句子。" if self.language in (None, "zh") else None,
        )
        return "".join(s.text for s in segments).strip()
