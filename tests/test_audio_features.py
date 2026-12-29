from __future__ import annotations

import numpy as np

from esmairo_core.audio import AudioClip, load_wav, resample_clip, save_wav, speech_segments
from esmairo_core.features import FeatureConfig, dtw_distance, extract_mfcc

from conftest import synthetic_speaker


def test_wav_roundtrip_and_resample(tmp_path):
    clip = synthetic_speaker(duration=0.4)
    path = tmp_path / "sample.wav"
    save_wav(path, clip)
    loaded = load_wav(path, target_sample_rate=8000)
    assert loaded.sample_rate == 8000
    assert loaded.duration == pytest.approx(clip.duration, abs=0.02)
    assert loaded.samples.ndim == 1


def test_mfcc_and_dtw_are_deterministic():
    clip = synthetic_speaker(duration=0.5)
    config = FeatureConfig(sample_rate=clip.sample_rate)
    first = extract_mfcc(clip, config)
    second = extract_mfcc(clip, config)
    assert first.shape[1] == config.n_mfcc
    assert np.array_equal(first, second)
    assert dtw_distance(first, first) < 1e-8
    other = extract_mfcc(synthetic_speaker(260, duration=0.5), config)
    assert dtw_distance(first, other) > dtw_distance(first, first)


def test_vad_finds_non_silent_region():
    clip = synthetic_speaker(duration=0.5)
    assert speech_segments(clip)
    assert speech_segments(AudioClip(np.zeros(16000, dtype=np.float32))) == []


import pytest
