"""First-run owner enrollment orchestration.

The service requests varied owner samples and negative/background samples,
checks basic recording quality, calibrates both speaker and wake-word models,
and persists only numerical features/models in the encrypted local store.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from . import WAKE_PHRASE
from .audio import AudioClip
from .features import FeatureConfig
from .speaker import EnrollmentError, SpeakerVerifier, VoiceProfile, audio_quality
from .storage import (LocalStore, ProfileRepository, SpeakerModelRepository,
                      WakeReferenceRepository)
from .wake_word import KeywordSpotter


@dataclass
class EnrollmentResult:
    profile: VoiceProfile
    verifier: SpeakerVerifier
    spotter: KeywordSpotter
    quality: float


class EnrollmentService:
    def __init__(self, store: LocalStore, feature_config: FeatureConfig | None = None):
        self.store = store
        self.feature_config = feature_config or FeatureConfig()
        self.profiles = ProfileRepository(store)
        self.models = SpeakerModelRepository(store)
        self.references = WakeReferenceRepository(store)

    def enroll(self, owner_id: str, owner_clips: Sequence[AudioClip],
               negative_clips: Sequence[AudioClip],
               background_clips: Sequence[AudioClip] | None = None) -> EnrollmentResult:
        if len(owner_clips) < 2:
            raise EnrollmentError("record at least two varied owner phrases")
        if sum(clip.duration for clip in owner_clips) < 2.0:
            raise EnrollmentError("record at least two seconds of varied owner speech")
        if not negative_clips:
            raise EnrollmentError("negative/background speech is required for safe calibration")
        for clip in list(owner_clips) + list(negative_clips) + list(background_clips or []):
            quality, issues = audio_quality(clip)
            if quality < 0.2 or any(issue in issues for issue in ("empty", "too_short", "too_quiet", "clipping")):
                raise EnrollmentError("recording quality is insufficient: " + ",".join(issues))
        verifier = SpeakerVerifier(self.feature_config, background_clips=list(background_clips or []))
        profile = verifier.enroll(owner_id, list(owner_clips), list(negative_clips))
        if not profile.calibrated or verifier.ubm is None:
            raise EnrollmentError("speaker profile could not be safely calibrated")
        spotter = KeywordSpotter(self.feature_config)
        spotter.enroll_reference(WAKE_PHRASE, list(owner_clips), list(negative_clips))
        if not spotter.calibrated:
            raise EnrollmentError("wake-word references could not be separated from negative speech")
        # Save only after every calibration step has succeeded.
        self.profiles.save(profile)
        self.models.save(verifier)
        self.references.save(spotter)
        return EnrollmentResult(profile, verifier, spotter,
                                float(sum(audio_quality(clip)[0] for clip in owner_clips) / len(owner_clips)))

    def load(self) -> tuple[SpeakerVerifier, VoiceProfile, KeywordSpotter] | None:
        verifier = self.models.load()
        references = self.references.load()
        if verifier is None or references is None:
            return None
        # The owner ID is stored alongside the profile; the configured owner is
        # explicit in the caller, never inferred from an anonymous audio stream.
        data = self.store.read("voice_profiles", {"profiles": {}})
        profiles = data.get("profiles", {})
        if len(profiles) != 1:
            return None
        owner_id = next(iter(profiles))
        profile = self.profiles.get(owner_id)
        if profile is None:
            return None
        return verifier, profile, references
