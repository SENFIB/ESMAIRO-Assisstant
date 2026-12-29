"""MFCC feature extraction shared by wake-word and speaker engines."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ._scipy_compat import dct
from .audio import AudioClip, frame_signal


@dataclass(frozen=True)
class FeatureConfig:
    sample_rate: int = 16000
    frame_length_ms: float = 25.0
    frame_shift_ms: float = 10.0
    n_fft: int = 512
    n_mels: int = 26
    n_mfcc: int = 13
    fmin: float = 20.0
    fmax: float | None = None
    preemphasis: float = 0.97

    def __post_init__(self) -> None:
        if self.n_mfcc < 2 or self.n_mels < self.n_mfcc:
            raise ValueError("n_mels must be >= n_mfcc >= 2")
        if self.frame_length_ms <= 0 or self.frame_shift_ms <= 0:
            raise ValueError("frame durations must be positive")

    @property
    def frame_length(self) -> int:
        return max(1, round(self.sample_rate * self.frame_length_ms / 1000))

    @property
    def frame_shift(self) -> int:
        return max(1, round(self.sample_rate * self.frame_shift_ms / 1000))

    @property
    def effective_fmax(self) -> float:
        return self.fmax if self.fmax is not None else self.sample_rate / 2


def hz_to_mel(hz):
    return 2595.0 * np.log10(1.0 + np.asarray(hz, dtype=np.float64) / 700.0)


def mel_to_hz(mel):
    return 700.0 * (10.0 ** (np.asarray(mel, dtype=np.float64) / 2595.0) - 1.0)


def mel_filterbank(config: FeatureConfig) -> np.ndarray:
    """Create a triangular mel filterbank with shape (n_mels, n_fft/2+1)."""
    n_bins = config.n_fft // 2 + 1
    frequencies = np.linspace(0, config.sample_rate / 2, n_bins)
    mel_points = np.linspace(hz_to_mel(config.fmin), hz_to_mel(config.effective_fmax), config.n_mels + 2)
    hz_points = mel_to_hz(mel_points)
    filters = np.zeros((config.n_mels, n_bins), dtype=np.float64)
    for m in range(1, config.n_mels + 1):
        left, center, right = hz_points[m - 1:m + 2]
        if center <= left or right <= center:
            continue
        rising = (frequencies - left) / (center - left)
        falling = (right - frequencies) / (right - center)
        filters[m - 1] = np.maximum(0.0, np.minimum(rising, falling))
    # Area normalization makes filterbanks less sensitive to FFT resolution.
    widths = np.diff(hz_points)
    filters *= (2.0 / np.maximum(widths[:-1] + widths[1:], 1e-9))[:, None]
    return filters


def extract_mfcc(clip: AudioClip, config: FeatureConfig | None = None) -> np.ndarray:
    """Extract one MFCC vector per analysis frame.

    The implementation is self-contained and deterministic.  It intentionally
    does not apply utterance-level cepstral mean normalization: speaker
    verification needs the absolute spectral information.
    """
    config = config or FeatureConfig(sample_rate=clip.sample_rate)
    if config.sample_rate != clip.sample_rate:
        raise ValueError("FeatureConfig sample_rate must match the clip")
    samples = np.asarray(clip.samples, dtype=np.float64)
    if len(samples) == 0:
        return np.empty((0, config.n_mfcc), dtype=np.float32)
    if config.preemphasis:
        samples = np.append(samples[0], samples[1:] - config.preemphasis * samples[:-1])
    frames = frame_signal(samples, config.frame_length, config.frame_shift)
    frames = frames * np.hamming(config.frame_length)[None, :]
    spectrum = np.fft.rfft(frames, n=config.n_fft, axis=1)
    power = (np.abs(spectrum) ** 2) / config.n_fft
    filters = mel_filterbank(config)
    energies = np.maximum(power @ filters.T, 1e-10)
    log_energies = np.log(energies)
    coefficients = dct(log_energies, type=2, axis=1, norm="ortho")[:, :config.n_mfcc]
    return coefficients.astype(np.float32)


def delta_features(features: np.ndarray, width: int = 2) -> np.ndarray:
    """Append regression delta coefficients to an MFCC matrix."""
    if width <= 0:
        return features.copy()
    if len(features) == 0:
        return features.copy()
    padded = np.pad(features, ((width, width), (0, 0)), mode="edge")
    deltas = np.zeros_like(features, dtype=np.float64)
    denominator = 2.0 * sum(i * i for i in range(1, width + 1))
    for i in range(len(features)):
        window = padded[i:i + 2 * width + 1]
        offsets = np.arange(-width, width + 1, dtype=np.float64)
        deltas[i] = np.sum(window * offsets[:, None], axis=0) / denominator
    return np.concatenate([features, deltas.astype(np.float32)], axis=1)


def dtw_distance(a: np.ndarray, b: np.ndarray, max_frames: int = 240) -> float:
    """Normalized DTW distance between two feature sequences.

    Sequences are uniformly resampled in the time dimension before the dynamic
    program, keeping enrollment and verification inexpensive on a phone/PC.
    The returned value is distance per path step, so different utterance
    durations can be compared without a raw-length bias.
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if a.ndim != 2 or b.ndim != 2 or a.shape[1] != b.shape[1]:
        raise ValueError("DTW inputs must be 2-D with equal feature dimensions")
    if len(a) == 0 or len(b) == 0:
        return float("inf")
    if len(a) > max_frames:
        a = a[np.linspace(0, len(a) - 1, max_frames).astype(int)]
    if len(b) > max_frames:
        b = b[np.linspace(0, len(b) - 1, max_frames).astype(int)]
    # Scale dimensions so no single coefficient dominates the path distance.
    scale = np.std(np.concatenate([a, b], axis=0), axis=0)
    scale = np.maximum(scale, 1e-3)
    a = a / scale
    b = b / scale
    # Squared Euclidean local costs, computed without a large 3-D tensor.
    aa = np.sum(a * a, axis=1)[:, None]
    bb = np.sum(b * b, axis=1)[None, :]
    costs = np.maximum(aa + bb - 2.0 * (a @ b.T), 0.0)
    n, m = costs.shape
    dp = np.full((n + 1, m + 1), np.inf, dtype=np.float64)
    lengths = np.zeros((n + 1, m + 1), dtype=np.int32)
    dp[0, 0] = 0.0
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            candidates = ((dp[i - 1, j - 1], lengths[i - 1, j - 1]),
                          (dp[i - 1, j], lengths[i - 1, j]),
                          (dp[i, j - 1], lengths[i, j - 1]))
            # Standard DTW minimizes cumulative local cost. Path length is
            # retained only to normalize the final score across durations.
            best_cost, best_len = min(candidates, key=lambda item: item[0])
            dp[i, j] = best_cost + costs[i - 1, j - 1]
            lengths[i, j] = best_len + 1
    return float(dp[n, m] / max(lengths[n, m], 1))
