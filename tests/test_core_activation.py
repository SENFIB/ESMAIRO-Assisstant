from __future__ import annotations

import pytest

from esmairo_core import OWNER_ACKNOWLEDGEMENT, WAKE_PHRASE
from esmairo_core.anti_spoof import AntiSpoofingEngine
from esmairo_core.core import AssistantCore
from esmairo_core.nlu import Intent
from esmairo_core.speaker import SpeakerVerifier
from esmairo_core.task import TaskExecutor
from esmairo_core.wake_word import KeywordMatch, KeywordSpotter, WakeWordEngine


class AlwaysWakeEngine:
    """Test double used only to isolate the speaker/liveness gate."""
    allowed_phrase = WAKE_PHRASE
    def detect(self, clip):
        return KeywordMatch(WAKE_PHRASE, 0.0, clip.duration, 0.0, 1.0)


def test_real_keyword_spotter_and_owner_activation(owner_clip, other_clip, calibrated_verifier):
    verifier, profile = calibrated_verifier
    spotter = KeywordSpotter()
    spotter.enroll_reference(WAKE_PHRASE, [owner_clip], negative_clips=[other_clip])
    wake = WakeWordEngine(spotter)
    assert wake.detect(owner_clip) is not None
    assert wake.detect(other_clip) is None
    core = AssistantCore(wake, verifier, AntiSpoofingEngine(), profile=profile)
    result = core.activate(owner_clip)
    assert result.activated
    assert result.response == OWNER_ACKNOWLEDGEMENT
    assert result.session_id


def test_other_speaker_is_rejected_even_if_wake_matches(owner_clip, other_clip, calibrated_verifier):
    verifier, profile = calibrated_verifier
    core = AssistantCore(AlwaysWakeEngine(), verifier, AntiSpoofingEngine(), profile=profile)
    result = core.activate(other_clip)
    assert not result.activated
    assert result.stage == "speaker_verification"
    assert result.response is None


def test_replay_is_rejected_after_speaker_check(owner_clip, calibrated_verifier):
    verifier, profile = calibrated_verifier
    core = AssistantCore(AlwaysWakeEngine(), verifier,
                         AntiSpoofingEngine(reference_clips=[owner_clip]), profile=profile)
    result = core.activate(owner_clip)
    assert not result.activated
    assert result.stage == "anti_spoofing"
    assert result.response is None


def test_uncalibrated_profile_cannot_activate(owner_clip, other_clip):
    verifier = SpeakerVerifier()
    profile = verifier.enroll("owner", [owner_clip])
    core = AssistantCore(AlwaysWakeEngine(), verifier, AntiSpoofingEngine(), profile=profile)
    result = core.activate(owner_clip)
    assert not result.activated
    assert result.reason == "profile_not_calibrated"
    assert result.response is None


def test_commands_require_verified_session(owner_clip, calibrated_verifier):
    verifier, profile = calibrated_verifier
    executor = TaskExecutor()
    calls = []
    executor.register_handler(Intent.OPEN_APP, lambda command, context: calls.append(command.entities["app"]))
    core = AssistantCore(AlwaysWakeEngine(), verifier, AntiSpoofingEngine(), profile=profile,
                         task_executor=executor)
    with pytest.raises(PermissionError):
        core.execute_text("تلگرام رو باز کن", "not-a-session")
    activation = core.activate(owner_clip)
    run = core.execute_text("تلگرام رو باز کن", activation.session_id)
    assert run.status.value == "completed"
    assert calls == ["telegram"]


def test_wake_phrase_cannot_be_reconfigured(owner_clip, calibrated_verifier):
    verifier, profile = calibrated_verifier
    class WrongPhrase(AlwaysWakeEngine):
        allowed_phrase = "hello"
    with pytest.raises(ValueError):
        AssistantCore(WrongPhrase(), verifier, AntiSpoofingEngine(), profile=profile)


def test_failed_activation_has_no_spoken_response(owner_clip, other_clip, calibrated_verifier):
    verifier, profile = calibrated_verifier
    core = AssistantCore(AlwaysWakeEngine(), verifier, AntiSpoofingEngine(), profile=profile)
    result = core.handle_audio(other_clip, transcript="تلگرام رو باز کن")
    assert not result.activated
    assert result.response is None
    assert result.run is None
