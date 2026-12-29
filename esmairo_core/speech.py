"""Offline Persian speech-recognition backend interface.

No model is bundled with this repository.  ``VoskPersianRecognizer`` uses a
local Vosk model when the optional dependency and model files are supplied by
the owner.  This keeps the core offline and avoids silently calling a cloud
ASR service.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Protocol

import numpy as np

from .audio import AudioClip, load_wav, resample_clip


class SpeechRecognitionError(RuntimeError):
    pass


@dataclass
class Transcription:
    text: str
    language: str = "fa"
    confidence: float | None = None
    offline: bool = True


class SpeechRecognizer(Protocol):
    def recognize(self, clip: AudioClip) -> Transcription: ...


class VoskPersianRecognizer:
    def __init__(self, model_path: str | Path, sample_rate: int = 16000):
        self.model_path = Path(model_path)
        self.sample_rate = sample_rate
        self._recognizer = None
        if not self.model_path.exists():
            raise SpeechRecognitionError("local Vosk model path does not exist")
        try:
            from .persian_model import validate_model_directory
            validate_model_directory(self.model_path)
            from vosk import Model, KaldiRecognizer, SetLogLevel
            SetLogLevel(-1)
        except ImportError as exc:
            raise SpeechRecognitionError("install esmairo-core[asr] and provide a verified local model") from exc
        except Exception as exc:
            raise SpeechRecognitionError(f"invalid local Vosk model: {type(exc).__name__}") from exc
        try:
            model = Model(str(self.model_path))
            self._recognizer = KaldiRecognizer(model, sample_rate)
            self._recognizer.SetWords(True)
        except Exception as exc:
            raise SpeechRecognitionError(f"could not load local Vosk model: {type(exc).__name__}") from exc

    def recognize(self, clip: AudioClip) -> Transcription:
        if self._recognizer is None:
            raise SpeechRecognitionError("recognizer is not initialized")
        # Microphones and WAV fixtures commonly use 44.1/48 kHz. Vosk's
        # Persian model is trained for 16 kHz, so resample explicitly instead
        # of silently feeding it the wrong sample rate.
        if clip.sample_rate != self.sample_rate:
            clip = resample_clip(clip, self.sample_rate)
        pcm = (np.clip(clip.samples, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        chunk_bytes = 4000 * 2
        segments = []
        words = []
        for offset in range(0, len(pcm), chunk_bytes):
            if self._recognizer.AcceptWaveform(pcm[offset:offset + chunk_bytes]):
                segment = json.loads(self._recognizer.Result())
                if segment.get("text", "").strip():
                    segments.append(segment["text"].strip())
                    words.extend(segment.get("result", []))
        segment = json.loads(self._recognizer.FinalResult())
        if segment.get("text", "").strip():
            segments.append(segment["text"].strip())
            words.extend(segment.get("result", []))
        text = " ".join(segments)
        if not text:
            return Transcription("", confidence=None)
        confidence = (sum(float(word.get("conf", 0.0)) for word in words) / len(words)) if words else None
        return Transcription(text, "fa", confidence, offline=True)

    def recognize_file(self, path: str | Path) -> Transcription:
        return self.recognize(load_wav(path, target_sample_rate=self.sample_rate))
