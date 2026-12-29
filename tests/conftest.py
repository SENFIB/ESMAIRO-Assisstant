from __future__ import annotations

import numpy as np
import pytest

from esmairo_core.audio import AudioClip
from esmairo_core.speaker import SpeakerVerifier


SAMPLE_RATE = 16000


def synthetic_speaker(frequency: float = 130.0, phase: float = 0.0,
                      duration: float = 1.2, sample_rate: int = SAMPLE_RATE) -> AudioClip:
    """Deterministic varying harmonic speech-like signal for algorithm tests.

    These are synthetic test signals, not recordings or a claim of real-world
    speaker-recognition accuracy.
    """
    t = np.arange(int(sample_rate * duration), dtype=np.float64) / sample_rate
    signal = sum(
        amplitude * np.sin(2 * np.pi * frequency * harmonic * t + phase + 0.1 * harmonic)
        for harmonic, amplitude in enumerate((1.0, 0.5, 0.25, 0.1), start=1)
    )
    envelope = 0.65 + 0.35 * np.sin(2 * np.pi * 3.0 * t + phase)
    # A small deterministic noise floor avoids a perfectly stationary signal.
    noise = 0.002 * np.sin(2 * np.pi * 997.0 * t + phase)
    samples = (0.12 * signal * envelope + noise).astype(np.float32)
    return AudioClip(samples, sample_rate)


@pytest.fixture
def owner_clip() -> AudioClip:
    return synthetic_speaker(130.0, 0.0)


@pytest.fixture
def other_clip() -> AudioClip:
    return synthetic_speaker(260.0, 0.4)


@pytest.fixture
def calibrated_verifier(owner_clip, other_clip):
    verifier = SpeakerVerifier(background_clips=[other_clip])
    profile = verifier.enroll("owner", [owner_clip, owner_clip], negative_clips=[other_clip, other_clip])
    return verifier, profile
