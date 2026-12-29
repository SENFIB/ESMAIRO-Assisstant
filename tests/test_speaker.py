from __future__ import annotations

import numpy as np
import pytest

from esmairo_core.speaker import EnrollmentError, SpeakerVerifier, VoiceProfile

from conftest import synthetic_speaker


def test_owner_accepted_and_other_speaker_rejected(calibrated_verifier, owner_clip, other_clip):
    verifier, profile = calibrated_verifier
    owner = verifier.verify(owner_clip, profile)
    other = verifier.verify(other_clip, profile)
    assert owner.accepted
    assert owner.owner_id == "owner"
    assert not other.accepted
    assert other.reason == "speaker_mismatch"
    assert other.confidence < 0.5


def test_uncalibrated_profile_fails_closed(owner_clip, other_clip):
    # No background or negative material means no safe threshold can exist.
    verifier = SpeakerVerifier()
    profile = verifier.enroll("owner", [owner_clip])
    assert not profile.calibrated
    result = verifier.verify(owner_clip, profile)
    assert not result.accepted
    assert result.reason == "profile_not_calibrated"


def test_overlapping_calibration_is_rejected(owner_clip):
    verifier = SpeakerVerifier()
    with pytest.raises(EnrollmentError):
        verifier.enroll("owner", [owner_clip, owner_clip], negative_clips=[owner_clip, owner_clip])


def test_profile_serialization_contains_no_raw_audio(calibrated_verifier):
    verifier, profile = calibrated_verifier
    restored = VoiceProfile.from_dict(profile.to_dict())
    assert restored.owner_id == profile.owner_id
    assert restored.calibrated
    assert verifier.verify(synthetic_speaker(130), restored).accepted
    serialized = str(profile.to_dict())
    assert "samples" not in serialized
    assert "audio" not in serialized.lower()


def test_profile_cannot_be_used_with_a_different_background_model(calibrated_verifier, owner_clip, other_clip):
    verifier, profile = calibrated_verifier
    other_verifier = SpeakerVerifier(background_clips=[synthetic_speaker(390, 0.8)])
    result = other_verifier.verify(owner_clip, profile)
    assert not result.accepted
    assert result.reason == "profile_model_mismatch"


def test_background_can_calibrate_when_it_is_separate_speech(owner_clip, other_clip):
    verifier = SpeakerVerifier(background_clips=[other_clip])
    profile = verifier.enroll("owner", [owner_clip, owner_clip])
    assert profile.calibrated
    assert verifier.verify(owner_clip, profile).accepted


def test_short_or_silent_clip_is_rejected(calibrated_verifier):
    verifier, profile = calibrated_verifier
    from esmairo_core.audio import AudioClip
    result = verifier.verify(AudioClip(np.zeros(160, dtype=np.float32)), profile)
    assert not result.accepted
    assert result.reason.startswith("audio_quality")
