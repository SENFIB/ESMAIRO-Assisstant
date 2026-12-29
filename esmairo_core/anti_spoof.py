"""Conservative replay/liveness heuristics and challenge-response support.

No passive audio heuristic can prove that a human is speaking.  ESMAIRO treats
these checks as an additional barrier, never as a replacement for owner
verification or OS authentication.  For sensitive operations, use the
challenge-response API and re-authenticate with the device's secure method.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import secrets
import string

import numpy as np

from .audio import AudioClip, frame_signal, rms_frames
from .features import FeatureConfig, extract_mfcc, dtw_distance


@dataclass
class LivenessResult:
    alive: bool
    score: float
    reasons: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    method: str = "passive_heuristics"

    @property
    def passed(self) -> bool:
        return self.alive


class AntiSpoofingEngine:
    """Detect silence, clipping, stationary replay-like signals and exact copies.

    ``reference_clips`` are optional known recordings.  An exact/near-exact
    match to one is rejected.  This does not detect every modified recording;
    the documentation explicitly calls for challenge-response on high-risk
    actions.
    """

    def __init__(self, reference_clips: list[AudioClip] | None = None,
                 feature_config: FeatureConfig | None = None):
        self.reference_clips = list(reference_clips or [])
        self.feature_config = feature_config or FeatureConfig()

    def analyze(self, clip: AudioClip, reference_clips: list[AudioClip] | None = None) -> LivenessResult:
        reasons: list[str] = []
        metrics: dict = {}
        if not len(clip.samples) or clip.duration < 0.20:
            reasons.append("too_short_or_empty")
        rms = rms_frames(clip.samples) if len(clip.samples) else np.asarray([0.0])
        rms_db = 20 * np.log10(rms + 1e-12)
        peak = float(np.max(np.abs(clip.samples))) if len(clip.samples) else 0.0
        clipping_ratio = float(np.mean(np.abs(clip.samples) >= 0.995)) if len(clip.samples) else 1.0
        metrics.update({"duration": clip.duration, "peak": peak,
                        "clipping_ratio": clipping_ratio,
                        "mean_rms_db": float(np.mean(rms_db))})
        if float(np.mean(rms_db)) < -55:
            reasons.append("silence_or_too_quiet")
        if clipping_ratio > 0.08:
            reasons.append("clipping")

        # Frame energy variation and spectral flux are useful replay cues, but
        # are deliberately not used as a standalone proof of liveness.
        if len(rms_db) > 2:
            energy_variation = float(np.std(rms_db) / (np.mean(np.abs(rms_db)) + 1e-6))
            metrics["energy_variation"] = energy_variation
        else:
            energy_variation = 0.0
        features = extract_mfcc(clip, self.feature_config) if clip.sample_rate == self.feature_config.sample_rate else None
        if features is not None and len(features) > 2:
            delta = np.diff(features.astype(np.float64), axis=0)
            flux = float(np.mean(np.linalg.norm(delta, axis=1)))
            metrics["spectral_flux"] = flux
            # A nearly constant, strongly periodic signal is suspicious.  The
            # thresholds are intentionally high to avoid rejecting normal speech.
            if energy_variation < 0.035 and flux < 0.35:
                reasons.append("stationary_replay_suspect")
        else:
            metrics["spectral_flux"] = None

        references = self.reference_clips if reference_clips is None else reference_clips
        if references and features is not None:
            for reference in references:
                if reference.sample_rate != clip.sample_rate:
                    continue
                ref_features = extract_mfcc(reference, self.feature_config)
                if not len(ref_features):
                    continue
                distance = dtw_distance(features, ref_features)
                metrics["reference_dtw"] = min(metrics.get("reference_dtw", float("inf")), distance)
                # A very small normalized distance is an exact-copy indicator.
                if distance < 0.015:
                    reasons.append("possible_exact_replay")
                    break
        # Remove duplicate reasons while preserving order.
        reasons = list(dict.fromkeys(reasons))
        alive = not reasons
        score = max(0.0, min(1.0, 1.0 - 0.25 * len(reasons)))
        if alive:
            score = max(0.5, min(1.0, float(np.mean(rms_db) / -20.0)))
        return LivenessResult(alive=alive, score=score, reasons=reasons, metrics=metrics)


class ChallengeResponseService:
    """Generate one-time spoken challenges without storing them in plaintext.

    The expected challenge is kept only in memory for the verification call.
    Callers should use a secure random source and expire challenges quickly.
    """

    alphabet = string.digits

    def __init__(self, digits: int = 4, ttl_seconds: float = 20.0):
        if not 2 <= digits <= 8:
            raise ValueError("digits must be between 2 and 8")
        self.digits = digits
        self.ttl_seconds = ttl_seconds
        self._challenges: dict[str, tuple[str, float]] = {}

    def issue(self) -> tuple[str, str]:
        challenge_id = secrets.token_urlsafe(18)
        value = "".join(secrets.choice(self.alphabet) for _ in range(self.digits))
        import time
        self._challenges[challenge_id] = (value, time.monotonic() + self.ttl_seconds)
        return challenge_id, value

    def consume(self, challenge_id: str, transcript: str, now: float | None = None) -> bool:
        import time
        now = time.monotonic() if now is None else now
        item = self._challenges.pop(challenge_id, None)
        if item is None:
            return False
        expected, expiry = item
        if now > expiry:
            return False
        # Normalize whitespace; the caller still performs speaker verification
        # on the response audio before trusting this result.
        return "".join(transcript.split()) == expected
