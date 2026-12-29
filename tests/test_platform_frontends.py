"""Unit tests for platform boundaries; these are not device integration tests."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from esmairo_core import android_platform
from esmairo_core.core import ActivationResult
from esmairo_core.nlu import Command, Intent
from esmairo_core.platform_common import activation_dict, pcm_to_clip, safe_step
from esmairo_core.task import StepStatus, TaskRun, TaskStep
from esmairo_core.windows_platform import (
    WindowsDesktopAdapter,
    WindowsAssistant,
    WindowsPlatformError,
)
from esmairo_core.automation import AutomationError


def test_pcm_conversion_is_mono_pcm16():
    clip = pcm_to_clip(b"\x00\x00\xff\x7f\x00\x80", 48000)
    assert clip.sample_rate == 48000
    assert len(clip.samples) == 3
    assert clip.samples[1] > 0.99
    assert clip.samples[2] < -0.99


def test_pcm_conversion_rejects_partial_sample():
    with pytest.raises(ValueError):
        pcm_to_clip(b"\x00", 16000)


def test_safe_serialization_does_not_expose_raw_results():
    command = Command(Intent.SHOW_EMAIL, "ایمیل", requires_confirmation=True)
    step = TaskStep("step-1", command, status=StepStatus.COMPLETED,
                    result={"body": "private message", "token": "secret"})
    payload = safe_step(step)
    assert payload["intent"] == "show_email"
    assert "private message" not in json.dumps(payload)
    assert "secret" not in json.dumps(payload)


def test_activation_serialization_keeps_only_safe_steps():
    command = Command(Intent.OPEN_APP, "باز کن", requires_confirmation=False)
    step = TaskStep("step-1", command, status=StepStatus.COMPLETED,
                    result={"private": "value"})
    run = TaskRun("run-1", [step], message="opened")
    result = SimpleNamespace(run=run, activated=True, stage="activated",
                             reason="owner_verified", session_id="session", error=None)
    payload = activation_dict(result)
    assert payload["session_id"] == "session"
    assert "private" not in json.dumps(payload)


def test_windows_requires_owner_enrollment(tmp_path):
    with pytest.raises(WindowsPlatformError):
        WindowsAssistant.create(tmp_path)


def test_android_text_and_audio_have_no_preinitialization_bypass():
    android_platform._ASSISTANT = None
    audio = json.loads(android_platform.process_audio(b"\x00\x00", 16000))
    text = json.loads(android_platform.execute_text("باز کن", "not-a-session"))
    assert audio["activated"] is False
    assert text["activated"] is False
    assert audio["reason"] == "owner_enrollment_or_model_unavailable"


def test_denied_audio_revokes_previous_platform_session():
    class DenyingCore:
        def __init__(self):
            self.ended = []

        def activate(self, clip):
            return ActivationResult(False, "wake_word", "wake_phrase_not_detected")

        def end_session(self, session_id):
            self.ended.append(session_id)

    for cls in (android_platform.AndroidAssistant, WindowsAssistant):
        assistant = object.__new__(cls)
        assistant.core = DenyingCore()
        assistant.session_id = "previous-owner-session"
        assistant.recognizer = None
        result = assistant.process_audio(b"\x00\x00", 16000)
        assert result["activated"] is False
        assert assistant.core.ended == ["previous-owner-session"]
        assert assistant.session_id is None


def test_windows_official_urls_are_fixed_and_allow_listed():
    adapter = WindowsDesktopAdapter(allowed_executables=())
    with patch("esmairo_core.windows_platform.webbrowser.open", return_value=True) as opened:
        adapter.open_app("https://mail.google.com/")
        opened.assert_called_once_with("https://mail.google.com/", new=2)
    with pytest.raises(AutomationError):
        adapter.open_app("https://untrusted.example/")
