"""Audio I/O and deterministic signal processing helpers.

Only standard WAV PCM input is accepted by the default loader.  All audio is
converted to mono float32 before it reaches an engine.  No audio is uploaded by
this module.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import wave

import numpy as np

from ._scipy_compat import resample_poly

try:
    from scipy.io import wavfile
except ImportError:  # Minimal Android build uses the stdlib PCM reader below.
    wavfile = None


@dataclass(frozen=True)
class AudioClip:
    samples: np.ndarray
    sample_rate: int = 16000

    def __post_init__(self) -> None:
        samples = np.asarray(self.samples, dtype=np.float32)
        if samples.ndim != 1:
            raise ValueError("AudioClip samples must be mono")
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        object.__setattr__(self, "samples", samples)

    @property
    def duration(self) -> float:
        return len(self.samples) / float(self.sample_rate)


def as_clip(samples, sample_rate: int = 16000) -> AudioClip:
    """Convert array-like input to a finite mono float clip."""
    array = np.asarray(samples, dtype=np.float32)
    if array.ndim == 2:
        array = array.mean(axis=1)
    if array.ndim != 1:
        raise ValueError("expected mono or stereo audio")
    array = np.nan_to_num(array, nan=0.0, posinf=0.0, neginf=0.0)
    return AudioClip(array, int(sample_rate))


def _read_wav_stdlib(source) -> tuple[int, np.ndarray]:
    """Read uncompressed PCM WAV without SciPy, returning normalized floats."""
    with wave.open(source, "rb") as handle:
        if handle.getcomptype() != "NONE":
            raise ValueError("only uncompressed PCM WAV is supported")
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    if width == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 3:
        octets = np.frombuffer(raw, dtype=np.uint8)
        if len(octets) % 3:
            raise ValueError("invalid 24-bit PCM data")
        octets = octets.reshape(-1, 3).astype(np.int32)
        values = octets[:, 0] | (octets[:, 1] << 8) | (octets[:, 2] << 16)
        values = (values ^ 0x800000) - 0x800000
        data = values.astype(np.float32) / 8388608.0
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"unsupported PCM sample width: {width}")
    if channels > 1:
        if len(data) % channels:
            raise ValueError("invalid PCM channel data")
        data = data.reshape(-1, channels)
    return rate, data


def _read_wav(source):
    if wavfile is not None:
        return wavfile.read(source)
    return _read_wav_stdlib(source)


def load_wav(path: str | Path, target_sample_rate: int = 16000) -> AudioClip:
    """Read a WAV file and resample it to ``target_sample_rate``.

    scipy's WAV reader handles the common integer PCM and float formats.  The
    conversion deliberately avoids assuming that integer full scale is float
    full scale.
    """
    rate, data = _read_wav(str(path))
    if np.issubdtype(data.dtype, np.integer):
        info = np.iinfo(data.dtype)
        # Signed PCM is centred at zero.  Unsigned PCM is centred at midpoint.
        if info.min == 0:
            midpoint = (info.max + 1) / 2.0
            data = (data.astype(np.float32) - midpoint) / midpoint
        else:
            scale = float(max(abs(info.min), info.max))
            data = data.astype(np.float32) / scale
    else:
        data = data.astype(np.float32)
    if data.ndim == 2:
        data = data.mean(axis=1)
    clip = as_clip(data, rate)
    if rate != target_sample_rate:
        clip = resample_clip(clip, target_sample_rate)
    return clip


def save_wav(path: str | Path, clip: AudioClip) -> None:
    """Write a mono 16-bit PCM WAV file (primarily for enrollment tooling)."""
    samples = np.clip(clip.samples, -1.0, 1.0)
    pcm = np.round(samples * 32767.0).astype(np.int16)
    if wavfile is not None:
        wavfile.write(str(path), clip.sample_rate, pcm)
    else:
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(clip.sample_rate)
            handle.writeframes(pcm.astype("<i2").tobytes())


def resample_clip(clip: AudioClip, target_sample_rate: int) -> AudioClip:
    if target_sample_rate <= 0:
        raise ValueError("target_sample_rate must be positive")
    if clip.sample_rate == target_sample_rate:
        return clip
    # resample_poly expects a floating point array and preserves duration.
    gcd = np.gcd(clip.sample_rate, target_sample_rate)
    up = int(target_sample_rate // gcd)
    down = int(clip.sample_rate // gcd)
    converted = resample_poly(clip.samples, up, down).astype(np.float32)
    return AudioClip(converted, target_sample_rate)


def normalize(clip: AudioClip, peak: float = 0.95) -> AudioClip:
    if peak <= 0 or peak > 1:
        raise ValueError("peak must be in (0, 1]")
    maximum = float(np.max(np.abs(clip.samples))) if len(clip.samples) else 0.0
    if maximum == 0:
        return clip
    return AudioClip((clip.samples * (peak / maximum)).astype(np.float32), clip.sample_rate)


def frame_signal(samples: np.ndarray, frame_length: int, frame_shift: int) -> np.ndarray:
    """Return framed samples without requiring a large audio dependency."""
    if frame_length <= 0 or frame_shift <= 0:
        raise ValueError("frame dimensions must be positive")
    if len(samples) < frame_length:
        samples = np.pad(samples, (0, frame_length - len(samples)))
    count = 1 + (len(samples) - frame_length) // frame_shift
    indices = np.arange(frame_length)[None, :] + frame_shift * np.arange(count)[:, None]
    return samples[indices]


def rms_frames(samples: np.ndarray, frame_length: int = 400, frame_shift: int = 160) -> np.ndarray:
    frames = frame_signal(samples, frame_length, frame_shift)
    return np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1) + 1e-12)


def speech_segments(clip: AudioClip, threshold_db: float = -42.0, min_duration: float = 0.12) -> list[tuple[float, float]]:
    """Find broad speech regions using an energy gate.

    This is intentionally a VAD helper, not a claim of accurate speech
    detection in noisy environments.  Engines still perform their own checks.
    """
    if not len(clip.samples):
        return []
    frame_length = max(1, int(clip.sample_rate * 0.025))
    frame_shift = max(1, int(clip.sample_rate * 0.010))
    rms = rms_frames(clip.samples, frame_length, frame_shift)
    db = 20 * np.log10(rms + 1e-12)
    active = db >= threshold_db
    # Fill very short holes so a word is not split at a low-energy consonant.
    for i in range(1, len(active) - 1):
        if not active[i] and active[i - 1] and active[i + 1]:
            active[i] = True
    segments: list[tuple[float, float]] = []
    start: int | None = None
    for i, value in enumerate(active):
        if value and start is None:
            start = i
        elif not value and start is not None:
            if (i - start) * frame_shift / clip.sample_rate >= min_duration:
                segments.append((start * frame_shift / clip.sample_rate,
                                 min(clip.duration, i * frame_shift / clip.sample_rate)))
            start = None
    if start is not None and (len(active) - start) * frame_shift / clip.sample_rate >= min_duration:
        segments.append((start * frame_shift / clip.sample_rate, clip.duration))
    return segments


def clip_from_wav_bytes(data: bytes, target_sample_rate: int = 16000) -> AudioClip:
    """Read WAV bytes without writing a temporary file."""
    import io
    rate, array = _read_wav(io.BytesIO(data))
    if np.issubdtype(array.dtype, np.integer):
        info = np.iinfo(array.dtype)
        if info.min == 0:
            midpoint = (info.max + 1) / 2.0
            array = (array.astype(np.float32) - midpoint) / midpoint
        else:
            array = array.astype(np.float32) / float(max(abs(info.min), info.max))
    else:
        array = array.astype(np.float32)
    clip = as_clip(array, rate)
    return resample_clip(clip, target_sample_rate) if rate != target_sample_rate else clip
