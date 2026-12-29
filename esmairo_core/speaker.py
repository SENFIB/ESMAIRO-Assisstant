"""Owner speaker verification with fail-closed enrollment and scoring.

This is a real, local Gaussian-mixture speaker-verification implementation, not
an identity claim based on a wake word.  It uses MFCC frames and a diagonal
Gaussian mixture for the owner plus a background (UBM) model.  Enrollment must
include negative/background speech to calibrate a threshold; otherwise the
profile is deliberately marked uncalibrated and the assistant will not open.

The model is intended as an application security control, not as a substitute
for OS biometrics or a certified biometric system.  See docs/SECURITY.md for
the limits of voice-only authentication.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Iterable, Sequence

import numpy as np

from ._scipy_compat import logsumexp
from .audio import AudioClip, rms_frames
from .features import FeatureConfig, extract_mfcc


class EnrollmentError(ValueError):
    """Raised when an owner profile cannot be safely calibrated."""


@dataclass
class VerificationResult:
    accepted: bool
    score: float
    confidence: float
    reason: str
    owner_id: str | None = None
    details: dict = field(default_factory=dict)

    @property
    def verified(self) -> bool:
        return self.accepted


@dataclass
class DiagonalGMM:
    """A small diagonal-covariance Gaussian mixture model.

    The model stores only numerical features.  Raw enrollment recordings are
    never embedded in a serialized profile.
    """

    weights: np.ndarray
    means: np.ndarray
    variances: np.ndarray

    def __post_init__(self) -> None:
        self.weights = np.asarray(self.weights, dtype=np.float64)
        self.means = np.asarray(self.means, dtype=np.float64)
        self.variances = np.asarray(self.variances, dtype=np.float64)
        if self.means.ndim != 2 or self.variances.shape != self.means.shape:
            raise ValueError("invalid GMM array shapes")
        if self.weights.shape != (self.means.shape[0],):
            raise ValueError("invalid GMM weights")
        if np.any(self.variances <= 0) or np.any(self.weights < 0):
            raise ValueError("GMM variances must be positive and weights non-negative")
        total = float(self.weights.sum())
        if total <= 0:
            raise ValueError("GMM weights must have a positive sum")
        # Avoid changing already-normalized values on every deserialize;
        # repeated normalization can alter the last bits and invalidate a
        # model fingerprint after an otherwise lossless JSON roundtrip.
        if abs(total - 1.0) > 1e-12:
            self.weights /= total

    @property
    def n_components(self) -> int:
        return self.weights.shape[0]

    @property
    def n_features(self) -> int:
        return self.means.shape[1]

    def component_log_probabilities(self, features: np.ndarray) -> np.ndarray:
        features = np.asarray(features, dtype=np.float64)
        if features.ndim != 2 or features.shape[1] != self.n_features:
            raise ValueError("feature dimension does not match GMM")
        if len(features) == 0:
            return np.empty((0, self.n_components), dtype=np.float64)
        diff = features[:, None, :] - self.means[None, :, :]
        log_det = np.sum(np.log(2.0 * np.pi * self.variances), axis=1)
        mahalanobis = np.sum((diff * diff) / self.variances[None, :, :], axis=2)
        return -0.5 * (log_det[None, :] + mahalanobis)

    def log_likelihood(self, features: np.ndarray) -> np.ndarray:
        component = self.component_log_probabilities(features)
        if not len(component):
            return np.empty(0, dtype=np.float64)
        return logsumexp(component + np.log(self.weights + 1e-300)[None, :], axis=1)

    def score(self, features: np.ndarray) -> float:
        values = self.log_likelihood(features)
        if not len(values):
            return float("-inf")
        return float(np.mean(values))

    @classmethod
    def fit(cls, frames: np.ndarray, n_components: int = 4, max_iter: int = 30,
            random_state: int = 7) -> "DiagonalGMM":
        frames = np.asarray(frames, dtype=np.float64)
        if frames.ndim != 2 or len(frames) < 2:
            raise EnrollmentError("not enough feature frames for enrollment")
        if not np.all(np.isfinite(frames)):
            raise EnrollmentError("non-finite audio features")
        k = max(1, min(int(n_components), len(frames)))
        rng = np.random.default_rng(random_state)
        # Deterministic k-means++-like initialization, followed by EM.  This
        # avoids a dependency on a particular sklearn version.
        means = [frames[rng.integers(len(frames))].copy()]
        for _ in range(1, k):
            distances = np.min(
                np.stack([np.sum((frames - mean) ** 2, axis=1) for mean in means]), axis=0
            )
            if float(distances.sum()) <= 1e-12:
                means.append(frames[rng.integers(len(frames))].copy())
            else:
                means.append(frames[rng.choice(len(frames), p=distances / distances.sum())].copy())
        means_array = np.stack(means)
        global_variance = np.maximum(np.var(frames, axis=0), 1e-3)
        variances = np.tile(global_variance[None, :], (k, 1))
        weights = np.full(k, 1.0 / k, dtype=np.float64)
        model = cls(weights, means_array, variances)
        previous = -float("inf")
        for _ in range(max_iter):
            component = model.component_log_probabilities(frames)
            log_resp = component + np.log(model.weights + 1e-300)[None, :]
            log_norm = logsumexp(log_resp, axis=1, keepdims=True)
            responsibilities = np.exp(log_resp - log_norm)
            totals = responsibilities.sum(axis=0) + 1e-12
            new_weights = totals / len(frames)
            new_means = (responsibilities.T @ frames) / totals[:, None]
            diff = frames[:, None, :] - new_means[None, :, :]
            new_variances = np.sum(responsibilities[:, :, None] * diff * diff, axis=0) / totals[:, None]
            new_variances = np.maximum(new_variances, 1e-3)
            model = cls(new_weights, new_means, new_variances)
            current = float(np.mean(log_norm))
            if abs(current - previous) < 1e-5:
                break
            previous = current
        return model

    def to_dict(self) -> dict:
        return {
            "weights": self.weights.tolist(),
            "means": self.means.tolist(),
            "variances": self.variances.tolist(),
        }

    @classmethod
    def from_dict(cls, value: dict) -> "DiagonalGMM":
        return cls(np.asarray(value["weights"]), np.asarray(value["means"]),
                   np.asarray(value["variances"]))


@dataclass
class VoiceProfile:
    owner_id: str
    model: DiagonalGMM
    feature_config: FeatureConfig
    threshold: float | None = None
    score_scale: float = 1.0
    calibrated: bool = False
    background_fingerprint: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    enrollment_quality: float = 0.0
    version: int = 1

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "owner_id": self.owner_id,
            "model": self.model.to_dict(),
            "feature_config": {
                "sample_rate": self.feature_config.sample_rate,
                "frame_length_ms": self.feature_config.frame_length_ms,
                "frame_shift_ms": self.feature_config.frame_shift_ms,
                "n_fft": self.feature_config.n_fft,
                "n_mels": self.feature_config.n_mels,
                "n_mfcc": self.feature_config.n_mfcc,
                "fmin": self.feature_config.fmin,
                "fmax": self.feature_config.fmax,
                "preemphasis": self.feature_config.preemphasis,
            },
            "threshold": self.threshold,
            "score_scale": self.score_scale,
            "calibrated": self.calibrated,
            "background_fingerprint": self.background_fingerprint,
            "created_at": self.created_at,
            "enrollment_quality": self.enrollment_quality,
        }

    @classmethod
    def from_dict(cls, value: dict) -> "VoiceProfile":
        config = FeatureConfig(**value["feature_config"])
        return cls(
            owner_id=str(value["owner_id"]),
            model=DiagonalGMM.from_dict(value["model"]),
            feature_config=config,
            threshold=value.get("threshold"),
            score_scale=float(value.get("score_scale", 1.0)),
            calibrated=bool(value.get("calibrated", False)),
            background_fingerprint=value.get("background_fingerprint"),
            created_at=value.get("created_at", ""),
            enrollment_quality=float(value.get("enrollment_quality", 0.0)),
            version=int(value.get("version", 1)),
        )


def _combined_features(clips: Sequence[AudioClip], config: FeatureConfig) -> np.ndarray:
    matrices = []
    for clip in clips:
        if clip.sample_rate != config.sample_rate:
            raise EnrollmentError("all enrollment clips must use the configured sample rate")
        features = extract_mfcc(clip, config)
        if len(features):
            matrices.append(features)
    if not matrices:
        return np.empty((0, config.n_mfcc), dtype=np.float32)
    return np.concatenate(matrices, axis=0)


def audio_quality(clip: AudioClip) -> tuple[float, list[str]]:
    """Return a simple enrollment/verification quality score and issues."""
    issues: list[str] = []
    if clip.duration < 0.25:
        issues.append("too_short")
    if not len(clip.samples):
        issues.append("empty")
        return 0.0, issues
    rms = float(np.sqrt(np.mean(clip.samples.astype(np.float64) ** 2)))
    peak = float(np.max(np.abs(clip.samples)))
    if rms < 0.002:
        issues.append("too_quiet")
    if peak > 0.995:
        issues.append("clipping")
    if len(rms_frames(clip.samples)) < 3:
        issues.append("insufficient_frames")
    # A bounded quality estimate; it is not a biometric confidence score.
    quality = max(0.0, min(1.0, (clip.duration / 2.0) * 0.35 + min(rms / 0.08, 1.0) * 0.65))
    if issues:
        quality *= 0.5
    return quality, issues


class SpeakerVerifier:
    """Enroll and verify an owner against a local background model."""

    def __init__(self, feature_config: FeatureConfig | None = None,
                 background_clips: Sequence[AudioClip] | None = None,
                 n_components: int = 4):
        self.feature_config = feature_config or FeatureConfig()
        self.n_components = int(n_components)
        self.background_clips = list(background_clips or [])
        self.ubm: DiagonalGMM | None = None
        if self.background_clips:
            frames = _combined_features(self.background_clips, self.feature_config)
            if len(frames) >= 2:
                self.ubm = DiagonalGMM.fit(frames, n_components=max(2, self.n_components))

    def _fingerprint(self) -> str | None:
        if self.ubm is None:
            return None
        config = self.feature_config
        payload = {
            "feature_config": {
                "sample_rate": config.sample_rate, "frame_length_ms": config.frame_length_ms,
                "frame_shift_ms": config.frame_shift_ms, "n_fft": config.n_fft,
                "n_mels": config.n_mels, "n_mfcc": config.n_mfcc, "fmin": config.fmin,
                "fmax": config.fmax, "preemphasis": config.preemphasis,
            },
            "ubm": self.ubm.to_dict(),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _ensure_ubm(self, negative_clips: Sequence[AudioClip]) -> None:
        if self.ubm is not None:
            return
        clips = list(negative_clips) + self.background_clips
        if not clips:
            return
        frames = _combined_features(clips, self.feature_config)
        if len(frames) >= 2:
            self.ubm = DiagonalGMM.fit(frames, n_components=max(2, self.n_components))

    def enroll(self, owner_id: str, owner_clips: Sequence[AudioClip],
               negative_clips: Sequence[AudioClip] | None = None) -> VoiceProfile:
        """Create a profile from owner speech and optional negative speech.

        Negative clips are used both for the background model (when needed) and
        to calibrate the decision threshold.  If they are omitted, the returned
        profile is explicitly uncalibrated and cannot activate ESMAIRO.
        """
        if not owner_id or not owner_id.strip():
            raise EnrollmentError("owner_id is required")
        if not owner_clips:
            raise EnrollmentError("at least one owner recording is required")
        critical_issues = {"empty", "too_short", "too_quiet", "clipping"}
        for clip in list(owner_clips) + list(negative_clips or []) + list(self.background_clips):
            _, issues = audio_quality(clip)
            if critical_issues.intersection(issues):
                raise EnrollmentError("recording quality is insufficient: " + ",".join(issues))
        qualities = [audio_quality(clip)[0] for clip in owner_clips]
        quality = float(np.mean(qualities))
        owner_frames = _combined_features(owner_clips, self.feature_config)
        if len(owner_frames) < 5:
            raise EnrollmentError("owner recordings contain too few speech frames")
        self._ensure_ubm(list(negative_clips or []))
        model = DiagonalGMM.fit(owner_frames, n_components=self.n_components)
        profile = VoiceProfile(owner_id=owner_id.strip(), model=model,
                               feature_config=self.feature_config,
                               enrollment_quality=quality,
                               background_fingerprint=self._fingerprint())
        # Background clips are negative speech too. Explicit negative clips
        # take precedence; otherwise a separate background set can calibrate.
        negatives = list(negative_clips) if negative_clips is not None else list(self.background_clips)
        if self.ubm is not None and negatives:
            self._calibrate(profile, owner_clips, negatives)
        # With no negative material there is deliberately no safe threshold.
        return profile

    def _scores(self, clips: Sequence[AudioClip], profile: VoiceProfile) -> np.ndarray:
        if self.ubm is None:
            raise EnrollmentError("background model is required for calibration")
        scores = []
        for clip in clips:
            features = extract_mfcc(clip, self.feature_config)
            if len(features) < 3:
                continue
            scores.append(profile.model.score(features) - self.ubm.score(features))
        return np.asarray(scores, dtype=np.float64)

    def _calibrate(self, profile: VoiceProfile, owner_clips: Sequence[AudioClip],
                   negative_clips: Sequence[AudioClip]) -> None:
        positive = self._scores(owner_clips, profile)
        negative = self._scores(negative_clips, profile)
        positive = positive[np.isfinite(positive)]
        negative = negative[np.isfinite(negative)]
        if len(positive) == 0 or len(negative) == 0:
            raise EnrollmentError("not enough usable calibration recordings")
        positive_min = float(np.min(positive))
        negative_max = float(np.max(negative))
        if positive_min <= negative_max:
            raise EnrollmentError(
                "owner and negative scores overlap; add varied owner/negative samples "
                "or improve the recording conditions"
            )
        # Midpoint gives both classes a margin.  A very small gap is allowed,
        # but confidence is correspondingly conservative through score_scale.
        profile.threshold = negative_max + 0.5 * (positive_min - negative_max)
        profile.score_scale = max(
            1e-3,
            float(np.std(positive)), float(np.std(negative)),
            (positive_min - negative_max) * 0.25,
        )
        profile.calibrated = True

    def verify(self, clip: AudioClip, profile: VoiceProfile) -> VerificationResult:
        """Verify one clip against an explicit owner profile.

        There is intentionally no default profile and no anonymous fallback.
        """
        if not profile.calibrated or profile.threshold is None or self.ubm is None:
            return VerificationResult(False, float("-inf"), 0.0,
                                      "profile_not_calibrated", profile.owner_id)
        if (not profile.background_fingerprint
                or profile.background_fingerprint != self._fingerprint()):
            return VerificationResult(False, float("-inf"), 0.0,
                                      "profile_model_mismatch", profile.owner_id)
        if clip.sample_rate != profile.feature_config.sample_rate:
            return VerificationResult(False, float("-inf"), 0.0,
                                      "sample_rate_mismatch", profile.owner_id)
        quality, issues = audio_quality(clip)
        if issues and any(issue in issues for issue in ("empty", "too_short", "too_quiet", "clipping")):
            return VerificationResult(False, float("-inf"), 0.0,
                                      "audio_quality:" + ",".join(issues), profile.owner_id)
        features = extract_mfcc(clip, profile.feature_config)
        if len(features) < 3 or features.shape[1] != profile.model.n_features:
            return VerificationResult(False, float("-inf"), 0.0,
                                      "insufficient_features", profile.owner_id,
                                      {"quality": quality})
        try:
            owner_score = profile.model.score(features)
            background_score = self.ubm.score(features)
        except (ValueError, FloatingPointError):
            return VerificationResult(False, float("-inf"), 0.0,
                                      "model_feature_mismatch", profile.owner_id)
        score = owner_score - background_score
        if not math.isfinite(score):
            return VerificationResult(False, float("-inf"), 0.0,
                                      "invalid_score", profile.owner_id)
        delta = score - float(profile.threshold)
        confidence = float(1.0 / (1.0 + math.exp(-delta / max(profile.score_scale, 1e-3))))
        accepted = bool(delta >= 0.0)
        return VerificationResult(
            accepted=accepted,
            score=score,
            confidence=confidence if accepted else min(confidence, 0.49),
            reason="accepted" if accepted else "speaker_mismatch",
            owner_id=profile.owner_id,
            details={"owner_score": owner_score, "background_score": background_score,
                     "threshold": profile.threshold, "quality": quality},
        )

    def profile_from_dict(self, value: dict) -> VoiceProfile:
        return VoiceProfile.from_dict(value)

    def to_dict(self) -> dict:
        """Serialize the numerical verifier, including its background UBM."""
        config = self.feature_config
        return {
            "feature_config": {
                "sample_rate": config.sample_rate,
                "frame_length_ms": config.frame_length_ms,
                "frame_shift_ms": config.frame_shift_ms,
                "n_fft": config.n_fft,
                "n_mels": config.n_mels,
                "n_mfcc": config.n_mfcc,
                "fmin": config.fmin,
                "fmax": config.fmax,
                "preemphasis": config.preemphasis,
            },
            "n_components": self.n_components,
            "ubm": self.ubm.to_dict() if self.ubm is not None else None,
        }

    @classmethod
    def from_dict(cls, value: dict) -> "SpeakerVerifier":
        verifier = cls(feature_config=FeatureConfig(**value["feature_config"]),
                       n_components=int(value.get("n_components", 4)))
        if value.get("ubm") is not None:
            verifier.ubm = DiagonalGMM.from_dict(value["ubm"])
        return verifier
