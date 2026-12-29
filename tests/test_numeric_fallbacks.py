"""Equivalence tests for the minimal Android numerical/WAV fallbacks."""
from __future__ import annotations

import io
import wave

import numpy as np
from scipy.fft import dct as scipy_dct
from scipy.signal import resample as scipy_resample
from scipy.special import logsumexp as scipy_logsumexp

import esmairo_core._scipy_compat as compat
import esmairo_core.audio as audio


def test_dct_fallback_matches_scipy(monkeypatch):
    values = np.random.default_rng(4).normal(size=(7, 26))
    monkeypatch.setattr(compat, "_scipy_dct", None)
    actual = compat.dct(values, type=2, axis=1, norm="ortho")
    expected = scipy_dct(values, type=2, axis=1, norm="ortho")
    np.testing.assert_allclose(actual, expected, rtol=1e-10, atol=1e-10)


def test_logsumexp_fallback_matches_scipy(monkeypatch):
    values = np.random.default_rng(5).normal(size=(20, 4)) * 20
    monkeypatch.setattr(compat, "_scipy_logsumexp", None)
    np.testing.assert_allclose(compat.logsumexp(values, axis=1),
                               scipy_logsumexp(values, axis=1))
    np.testing.assert_allclose(compat.logsumexp(values, axis=1, keepdims=True),
                               scipy_logsumexp(values, axis=1, keepdims=True))


def test_fourier_resampling_fallback_matches_reference(monkeypatch):
    values = np.random.default_rng(6).normal(size=48000)
    monkeypatch.setattr(compat, "_scipy_resample_poly", None)
    for up, down in ((1, 3), (3, 1), (2, 3)):
        output_length = int(np.ceil(len(values) * up / down))
        np.testing.assert_allclose(compat.resample_poly(values, up, down),
                                   scipy_resample(values, output_length),
                                   rtol=1e-10, atol=1e-10)


def test_stdlib_pcm_wav_round_trip(monkeypatch, tmp_path):
    path = tmp_path / "sample.wav"
    pcm = np.array([-32768, -1, 0, 1, 32767], dtype=np.int16)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(48000)
        handle.writeframes(pcm.tobytes())
    monkeypatch.setattr(audio, "wavfile", None)
    clip = audio.load_wav(path, target_sample_rate=48000)
    np.testing.assert_allclose(clip.samples, pcm.astype(np.float32) / 32768.0)
    output = tmp_path / "roundtrip.wav"
    audio.save_wav(output, clip)
    with wave.open(str(output), "rb") as handle:
        assert handle.getframerate() == 48000
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
