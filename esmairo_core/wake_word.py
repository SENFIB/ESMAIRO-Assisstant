"""Offline keyword spotting using enrolled MFCC reference templates.

A production wake-word model can replace this backend behind the same
``detect`` interface.  The template backend is useful for a self-contained
core and for tests, but it must be evaluated on real microphones and Persian
speech before deployment.  It never grants activation by itself.
"""
from __future__ import annotations

from dataclasses import dataclass
import time

import numpy as np

from .audio import AudioClip, speech_segments
from .features import FeatureConfig, extract_mfcc, dtw_distance


@dataclass
class KeywordMatch:
    phrase: str
    start: float
    end: float
    distance: float
    confidence: float


@dataclass
class _Reference:
    phrase: str
    features: np.ndarray
    duration: float


class KeywordSpotter:
    """Match the configured wake phrase against enrolled reference clips.

    If ``threshold`` is omitted, enrollment can calibrate it using both positive
    and negative clips.  An uncalibrated spotter returns no match, which is the
    safe behavior for the assistant core.
    """

    def __init__(self, feature_config: FeatureConfig | None = None,
                 threshold: float | None = None):
        self.feature_config = feature_config or FeatureConfig()
        self.threshold = threshold
        self._references: dict[str, list[_Reference]] = {}
        self.calibrated = threshold is not None

    def enroll_reference(self, phrase: str, clips: list[AudioClip],
                         negative_clips: list[AudioClip] | None = None) -> None:
        if not phrase or not clips:
            raise ValueError("phrase and reference clips are required")
        references = []
        for clip in clips:
            if clip.sample_rate != self.feature_config.sample_rate:
                raise ValueError("reference sample rate mismatch")
            features = extract_mfcc(clip, self.feature_config)
            if len(features) < 3:
                raise ValueError("reference clip is too short")
            references.append(_Reference(phrase, features, clip.duration))
        self._references.setdefault(phrase, []).extend(references)
        if negative_clips is not None and self.threshold is None:
            self._calibrate(phrase, clips, negative_clips)
        elif self.threshold is not None:
            self.calibrated = True

    def _calibrate(self, phrase: str, positives: list[AudioClip],
                   negatives: list[AudioClip]) -> None:
        positive_distances = []
        negative_distances = []
        refs = self._references[phrase]
        for clip in positives:
            features = extract_mfcc(clip, self.feature_config)
            positive_distances.append(min(dtw_distance(features, ref.features) for ref in refs))
        for clip in negatives:
            features = extract_mfcc(clip, self.feature_config)
            negative_distances.append(min(dtw_distance(features, ref.features) for ref in refs))
        if not positive_distances or not negative_distances:
            return
        positive_max = max(positive_distances)
        negative_min = min(negative_distances)
        if positive_max >= negative_min:
            # Do not silently accept an ambiguous keyword model.
            self.threshold = None
            self.calibrated = False
            return
        self.threshold = positive_max + 0.5 * (negative_min - positive_max)
        self.calibrated = True

    def detect(self, clip: AudioClip) -> KeywordMatch | None:
        if not self.calibrated or self.threshold is None or not self._references:
            return None
        if clip.sample_rate != self.feature_config.sample_rate or not len(clip.samples):
            return None
        # Search speech regions first.  If VAD finds nothing, the whole clip is
        # still searched so a low-energy but valid enrollment is not bypassed.
        segments = speech_segments(clip)
        if not segments:
            segments = [(0.0, clip.duration)]
        best: tuple[float, str, float, float] | None = None
        for phrase, refs in self._references.items():
            typical_duration = float(np.median([ref.duration for ref in refs]))
            for seg_start, seg_end in segments:
                segment_duration = max(0.01, seg_end - seg_start)
                # Include windows around the reference duration to tolerate a
                # phrase embedded in a longer command.
                min_len = max(0.15, typical_duration * 0.55)
                max_len = min(segment_duration, typical_duration * 1.65 + 0.15)
                if max_len < min_len:
                    min_len, max_len = segment_duration, segment_duration
                lengths = np.linspace(min_len, max_len, max(2, min(12, int((max_len-min_len)/0.08)+2)))
                hop = max(0.04, min(0.12, typical_duration / 5))
                starts = np.arange(seg_start, max(seg_start + 0.001, seg_end - min_len + 0.001), hop)
                if not len(starts):
                    starts = np.asarray([seg_start])
                for start in starts:
                    for length in lengths:
                        end = min(seg_end, float(start + length))
                        if end - start < 0.12:
                            continue
                        sample_start = int(start * clip.sample_rate)
                        sample_end = min(len(clip.samples), int(end * clip.sample_rate))
                        candidate = AudioClip(clip.samples[sample_start:sample_end], clip.sample_rate)
                        features = extract_mfcc(candidate, self.feature_config)
                        if len(features) < 2:
                            continue
                        distance = min(dtw_distance(features, ref.features) for ref in refs)
                        if best is None or distance < best[0]:
                            best = (distance, phrase, float(start), float(end))
        if best is None or best[0] > self.threshold:
            return None
        distance, phrase, start, end = best
        confidence = max(0.0, min(1.0, 1.0 - distance / max(self.threshold, 1e-6)))
        return KeywordMatch(phrase, start, end, distance, confidence)

    def clear(self) -> None:
        self._references.clear()
        self.calibrated = self.threshold is not None

    def to_dict(self) -> dict:
        """Serialize numerical MFCC references, never source audio."""
        return {
            "threshold": self.threshold,
            "calibrated": self.calibrated,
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
            "references": {
                phrase: [{"duration": ref.duration, "features": ref.features.tolist()}
                         for ref in refs]
                for phrase, refs in self._references.items()
            },
        }

    @classmethod
    def from_dict(cls, value: dict) -> "KeywordSpotter":
        spotter = cls(feature_config=FeatureConfig(**value["feature_config"]),
                      threshold=value.get("threshold"))
        for phrase, references in value.get("references", {}).items():
            spotter._references[phrase] = [
                _Reference(phrase, np.asarray(item["features"], dtype=np.float32),
                           float(item["duration"]))
                for item in references
            ]
        spotter.calibrated = bool(value.get("calibrated", spotter.threshold is not None))
        return spotter


class WakeWordEngine:
    """Small façade with the phrase allow-list used by the assistant core."""

    def __init__(self, spotter: KeywordSpotter, allowed_phrase: str = "اسمایرو"):
        self.spotter = spotter
        self.allowed_phrase = allowed_phrase

    def detect(self, clip: AudioClip) -> KeywordMatch | None:
        match = self.spotter.detect(clip)
        if match is None or match.phrase != self.allowed_phrase:
            return None
        return match
