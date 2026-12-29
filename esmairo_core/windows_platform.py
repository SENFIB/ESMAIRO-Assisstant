"""Windows desktop boundary for the shared ESMAIRO core.

The front end is packaged with PyInstaller on Windows CI.  This module keeps
platform operations behind the same adapters and confirmation gates as the
other platforms; it never stores account passwords or permits guest activation.
"""
from __future__ import annotations

import webbrowser
from pathlib import Path

from .anti_spoof import AntiSpoofingEngine
from .audio import load_wav
from .automation import (
    ApplicationAutomationEngine,
    AppDescriptor,
    AutomationError,
    WindowsAutomationAdapter,
)
from .calendar_engine import CalendarEngine
from .core import AssistantCore
from .enrollment import EnrollmentService
from .platform_common import activation_dict, command_dict, pcm_to_clip
from .security import SecurityCenter
from .speech import VoskPersianRecognizer
from .storage import LocalStore
from .wake_word import WakeWordEngine


class WindowsPlatformError(RuntimeError):
    pass


class WindowsDesktopAdapter(WindowsAutomationAdapter):
    """Allow-listed executables and fixed official web destinations."""

    OFFICIAL_URLS = {
        "https://mail.google.com/": "gmail",
        "https://www.youtube.com/": "youtube",
    }

    def open_app(self, target: str) -> None:
        if target in self.OFFICIAL_URLS:
            if not webbrowser.open(target, new=2):
                raise AutomationError("Windows could not open the official web destination")
            return
        super().open_app(target)


class WindowsLockAdapter:
    def __init__(self, native: WindowsDesktopAdapter):
        self.native = native

    def lock(self) -> None:
        self.native.lock_device()


WINDOWS_APPS = (
    AppDescriptor("chrome", "Chrome", "chrome.exe"),
    AppDescriptor("files", "File Explorer", "explorer.exe"),
    AppDescriptor("gmail", "Gmail", "https://mail.google.com/"),
    AppDescriptor("youtube", "YouTube", "https://www.youtube.com/"),
)


class WindowsAssistant:
    def __init__(self, store_dir: str | Path, model_path: str | Path | None = None,
                 native: WindowsDesktopAdapter | None = None, recognizer=None):
        self.store = LocalStore(str(store_dir))
        self.session_id: str | None = None
        loaded = EnrollmentService(self.store).load()
        if loaded is None:
            raise WindowsPlatformError("owner enrollment is required; no guest activation is available")
        verifier, profile, spotter = loaded
        self.native = native or WindowsDesktopAdapter(
            allowed_executables=("msedge.exe", "chrome.exe", "explorer.exe", "notepad.exe", "calc.exe")
        )
        self.recognizer = recognizer
        if self.recognizer is None and model_path is not None:
            self.recognizer = VoskPersianRecognizer(model_path)
        automation = ApplicationAutomationEngine(self.native)
        for descriptor in WINDOWS_APPS:
            automation.register(descriptor)
        security = SecurityCenter(lock_adapter=WindowsLockAdapter(self.native), store=self.store)
        from .runtime import EsmairoRuntime
        runtime = EsmairoRuntime(automation=automation, calendar=CalendarEngine(), security=security)
        self.core = AssistantCore(
            WakeWordEngine(spotter), verifier, AntiSpoofingEngine(), profile=profile,
            profile_repository=self.store, owner_id=profile.owner_id,
            speech_recognizer=self.recognizer, task_executor=runtime.executor,
        )
        self.runtime = runtime

    @classmethod
    def create(cls, store_dir: str | Path, model_path: str | Path | None = None, **kwargs):
        try:
            return cls(store_dir, model_path, **kwargs)
        except Exception as exc:
            raise WindowsPlatformError(f"ESMAIRO could not initialize: {type(exc).__name__}: {exc}") from exc

    def status(self) -> dict:
        return {
            "product": "ESMAIRO",
            "owner_enrolled": True,
            "offline_core": True,
            "speech_recognition": "offline_vosk" if self.recognizer is not None else "unavailable_model",
            "media_control": "unavailable_without_windows_media_session_backend",
            "secure_lock": "windows_lock_workstation",
        }

    def _revoke_previous_session(self) -> None:
        if self.session_id is not None:
            self.core.end_session(self.session_id)
            self.session_id = None

    def process_audio(self, pcm, sample_rate: int) -> dict:
        try:
            clip = pcm_to_clip(pcm, sample_rate)
            # Activation is performed even when ASR is unavailable; no command
            # can execute without a transcript and a verified session.
            result = self.core.activate(clip)
            if not result.activated:
                self._revoke_previous_session()
                return activation_dict(result)
            self._revoke_previous_session()
            self.session_id = result.session_id
            if self.recognizer is None:
                return activation_dict(result)
            try:
                transcript = self.recognizer.recognize(clip).text
                run = self.core.execute_text(transcript, result.session_id)
                result.run = run
                result.commands = [step.command for step in run.steps]
            except Exception as exc:
                result.run = None
                result.error = f"{type(exc).__name__}: {exc}"
                result.reason = "command_execution_error:" + type(exc).__name__
                result.response = None
            return activation_dict(result)
        except Exception as exc:
            self._revoke_previous_session()
            return {"activated": False, "stage": "audio_processing", "reason": type(exc).__name__,
                    "message": None, "session_id": None, "error": str(exc), "steps": []}

    def execute_text(self, text: str, session_id: str) -> dict:
        try:
            run = self.core.execute_text(str(text), str(session_id))
            return command_dict(run, session_id)
        except Exception as exc:
            return {"activated": False, "stage": "command", "reason": type(exc).__name__,
                    "message": None, "session_id": session_id, "error": str(exc), "steps": []}

    @staticmethod
    def enroll_files(store_dir: str | Path, owner_id: str, owner_paths: list[str],
                     negative_paths: list[str], background_paths: list[str] | None = None) -> dict:
        result = EnrollmentService(LocalStore(str(store_dir))).enroll(
            owner_id,
            [load_wav(path) for path in owner_paths],
            [load_wav(path) for path in negative_paths],
            [load_wav(path) for path in (background_paths or [])],
        )
        return {"owner_id": result.profile.owner_id, "calibrated": result.profile.calibrated,
                "quality": result.quality}
