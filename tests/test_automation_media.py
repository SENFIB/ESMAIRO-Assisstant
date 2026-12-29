from __future__ import annotations

import subprocess
import sys

import pytest

from esmairo_core.automation import (
    AndroidAutomationAdapter, ApplicationAutomationEngine, AppDescriptor,
    AutomationError, WindowsAutomationAdapter,
)
from esmairo_core.media import MediaEngine


class FakeMedia:
    def __init__(self):
        self.value = {"active": True, "playing": True, "position_seconds": 10.0,
                      "volume": 0.5, "title": "test"}
    def play(self): self.value["playing"] = True
    def pause(self): self.value["playing"] = False
    def next(self): self.value["position_seconds"] = 0.0
    def previous(self): self.value["position_seconds"] = 0.0
    def seek(self, seconds): self.value["position_seconds"] = seconds
    def set_volume(self, volume): self.value["volume"] = volume
    def get_state(self): return dict(self.value)


def test_media_engine_real_state_transitions():
    backend = FakeMedia()
    media = MediaEngine(backend)
    media.pause()
    assert not media.state().playing
    media.seek(30, "forward")
    assert backend.value["position_seconds"] == 40
    media.seek(100, "backward")
    assert backend.value["position_seconds"] == 0
    with pytest.raises(ValueError):
        media.set_volume(2)


def test_android_package_validation_and_adb_command():
    calls = []
    class Runner:
        @staticmethod
        def run(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")
    adapter = AndroidAutomationAdapter("device", runner=Runner, allowed_packages={"com.example.app"})
    adapter.open_app("com.example.app")
    assert calls[0][:3] == ["adb", "-s", "device"]
    with pytest.raises(AutomationError):
        adapter.open_app("not a package; rm -rf /")
    with pytest.raises(AutomationError):
        adapter.open_app("com.other.app")
    with pytest.raises(AutomationError):
        adapter.lock_device()


def test_application_engine_checks_permission():
    class Adapter:
        def open_app(self, target): self.target = target
        def set_volume(self, volume): pass
        def lock_device(self): pass
        def state(self): return {}
    adapter = Adapter()
    engine = ApplicationAutomationEngine(adapter)
    engine.register(AppDescriptor("telegram", "Telegram", "telegram", permission="app.telegram"))
    with pytest.raises(PermissionError):
        engine.open("telegram", set())
    assert engine.open("telegram", {"app.telegram"})["status"] == "opened"
