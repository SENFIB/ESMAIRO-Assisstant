"""Android/Chaquopy platform boundary for the shared ESMAIRO core.

This module is imported only by the Android front end.  Desktop tests can inject
fake Java bridges, while production uses Chaquopy's ``java.jclass`` API.  No
ADB, shell command, cloud speech service, or anonymous activation path is used.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .anti_spoof import AntiSpoofingEngine
from .audio import AudioClip, load_wav, resample_clip
from .automation import ApplicationAutomationEngine, AppDescriptor
from .calendar_engine import CalendarEngine
from .core import AssistantCore
from .enrollment import EnrollmentService
from .platform_common import activation_dict, command_dict, pcm_to_clip
from .security import SecurityCenter
from .speech import Transcription
from .storage import LocalStore
from .wake_word import WakeWordEngine


MODEL_ID = "vosk-model-small-fa-0.42"


class AndroidPlatformError(RuntimeError):
    pass


def java_bridge():
    """Resolve the Java bridge lazily so importing the core remains desktop-safe."""
    try:
        from java import jclass
        return jclass("com.esmairo.assistant.AndroidBridge")
    except ImportError as exc:
        raise AndroidPlatformError("Chaquopy Java API is unavailable") from exc


class NativeAndroidAdapter:
    """Allow-listed native app, volume, and device-admin lock operations."""

    def __init__(self, context, bridge=None):
        self.context = context
        self.bridge = bridge or java_bridge()

    def open_app(self, target: str) -> None:
        self.bridge.openApp(self.context, str(target))

    def set_volume(self, volume: float) -> None:
        value = max(0, min(15, round(float(volume) * 15)))
        self.bridge.setVolume(self.context, value)

    def lock_device(self) -> None:
        # AndroidBridge checks DevicePolicyManager.isAdminActive before calling
        # lockNow().  A normal app without device-admin privilege gets an error.
        self.bridge.lockDevice(self.context)

    def state(self) -> dict:
        return {"platform": "android", "automation": "native_intent_and_audio_manager"}


class AndroidLockAdapter:
    def __init__(self, native: NativeAndroidAdapter):
        self.native = native

    def lock(self) -> None:
        self.native.lock_device()


class AndroidSpeechRecognizer:
    """Adapt the official Android Vosk AAR to the core recognizer protocol."""

    def __init__(self, context, model_path: str | Path | None = None, bridge=None):
        self.context = context
        self.bridge = bridge or java_bridge()
        self.model_path = str(model_path or self.bridge.modelPath(context))
        # Validate the unpacked model before giving it to native code.  This is
        # the same manifest used by desktop ASR and managed installation.
        from .persian_model import validate_model_directory
        validate_model_directory(self.model_path)

    def recognize(self, clip: AudioClip) -> Transcription:
        if clip.sample_rate != 16000:
            clip = resample_clip(clip, 16000)
        pcm = (np.clip(clip.samples, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        raw = self.bridge.recognize(self.model_path, pcm, 16000.0)
        try:
            payload = json.loads(str(raw))
        except (TypeError, ValueError) as exc:
            raise AndroidPlatformError("Android ASR returned invalid JSON") from exc
        if payload.get("error"):
            raise AndroidPlatformError(str(payload["error"]))
        confidence = payload.get("confidence")
        return Transcription(str(payload.get("text", "")).strip(), "fa",
                             float(confidence) if confidence is not None else None, offline=True)

    def recognize_file(self, path: str | Path) -> Transcription:
        return self.recognize(load_wav(path))


# Package names are fixed by the front end, not derived from voice text.  The
# Java bridge repeats this allow-list at the native boundary.
ANDROID_APPS = (
    AppDescriptor("telegram", "Telegram", "org.telegram.messenger"),
    AppDescriptor("instagram", "Instagram", "com.instagram.android"),
    AppDescriptor("youtube", "YouTube", "com.google.android.youtube"),
    AppDescriptor("whatsapp", "WhatsApp", "com.whatsapp"),
    AppDescriptor("gmail", "Gmail", "com.google.android.gmail"),
    AppDescriptor("linkedin", "LinkedIn", "com.linkedin.android"),
)


class AndroidAssistant:
    """Owns the verified session and the shared core inside the Android app."""

    def __init__(self, context, store_dir: str | Path, model_path: str | Path | None = None,
                 bridge=None):
        self.context = context
        self.store = LocalStore(str(store_dir))
        self.session_id: str | None = None
        self.bridge = bridge or java_bridge()
        self.native = NativeAndroidAdapter(context, self.bridge)
        loaded = EnrollmentService(self.store).load()
        if loaded is None:
            raise AndroidPlatformError("owner enrollment is required; no guest activation is available")
        verifier, profile, spotter = loaded
        self.recognizer = AndroidSpeechRecognizer(context, model_path, self.bridge)
        automation = ApplicationAutomationEngine(self.native)
        for descriptor in ANDROID_APPS:
            automation.register(descriptor)
        security = SecurityCenter(lock_adapter=AndroidLockAdapter(self.native), store=self.store)
        # Media control is intentionally not registered without an Android
        # media-session backend with the required platform permission.
        from .runtime import EsmairoRuntime
        runtime = EsmairoRuntime(automation=automation, calendar=CalendarEngine(), security=security)
        self.core = AssistantCore(
            WakeWordEngine(spotter), verifier, AntiSpoofingEngine(), profile=profile,
            profile_repository=self.store, owner_id=profile.owner_id,
            speech_recognizer=self.recognizer, task_executor=runtime.executor,
        )
        self.runtime = runtime

    @classmethod
    def create(cls, context, store_dir: str | Path, model_path: str | Path | None = None,
               bridge=None):
        try:
            return cls(context, store_dir, model_path, bridge)
        except Exception as exc:
            # Return a fail-closed status to Java rather than crashing the UI.
            raise AndroidPlatformError(f"ESMAIRO could not initialize: {type(exc).__name__}: {exc}") from exc

    def status(self) -> dict:
        return {
            "product": "ESMAIRO",
            "owner_enrolled": True,
            "offline_core": True,
            "native_apps": [item.id for item in ANDROID_APPS],
            "media_control": "unavailable_without_platform_media_permission",
            "secure_lock": "requires_enabled_device_admin",
        }

    def _revoke_previous_session(self) -> None:
        if self.session_id is not None:
            self.core.end_session(self.session_id)
            self.session_id = None

    def process_audio(self, pcm, sample_rate: int) -> dict:
        """Verify owner + liveness, transcribe locally, then execute the command."""
        try:
            clip = pcm_to_clip(pcm, sample_rate)
            # Verify owner + liveness before spending ASR work on another
            # speaker's audio.  A denied activation never gets a transcript or
            # command session.
            result = self.core.activate(clip)
            if not result.activated:
                self._revoke_previous_session()
                return activation_dict(result)
            self._revoke_previous_session()
            self.session_id = result.session_id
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
            # The session ID is mandatory; there is no text-only bypass.
            run = self.core.execute_text(str(text), str(session_id))
            return command_dict(run, session_id)
        except Exception as exc:
            return {"activated": False, "stage": "command", "reason": type(exc).__name__,
                    "message": None, "session_id": session_id, "error": str(exc), "steps": []}

    def enroll_files(self, owner_id: str, owner_paths: list[str], negative_paths: list[str],
                     background_paths: list[str] | None = None) -> dict:
        """Enroll varied local WAVs; this never weakens the activation gate."""
        service = EnrollmentService(self.store)
        result = service.enroll(
            owner_id,
            [load_wav(path) for path in owner_paths],
            [load_wav(path) for path in negative_paths],
            [load_wav(path) for path in (background_paths or [])],
        )
        return {"owner_id": result.profile.owner_id, "calibrated": result.profile.calibrated,
                "quality": result.quality}


def enroll_files(store_dir: str | Path, owner_id: str, owner_paths, negative_paths,
                 background_paths=()) -> str:
    """Enroll temporary local WAVs without creating an anonymous fallback."""
    try:
        result = EnrollmentService(LocalStore(str(store_dir))).enroll(
            str(owner_id), [load_wav(path) for path in owner_paths],
            [load_wav(path) for path in negative_paths],
            [load_wav(path) for path in background_paths],
        )
        return json.dumps({"owner_id": result.profile.owner_id,
                           "calibrated": result.profile.calibrated,
                           "quality": result.quality}, ensure_ascii=False, default=str)
    except Exception as exc:
        return json.dumps({"error": f"{type(exc).__name__}: {exc}", "calibrated": False},
                          ensure_ascii=False)


_ASSISTANT: AndroidAssistant | None = None


def initialize(context, store_dir: str | Path, model_path: str | Path | None = None,
               bridge=None) -> str:
    """Chaquopy entry point; always returns JSON, never a guest session."""
    global _ASSISTANT
    try:
        _ASSISTANT = AndroidAssistant.create(context, store_dir, model_path, bridge)
        return json.dumps(_ASSISTANT.status(), ensure_ascii=False)
    except Exception as exc:
        _ASSISTANT = None
        return json.dumps({"product": "ESMAIRO", "owner_enrolled": False,
                           "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)


def process_audio(pcm, sample_rate: int) -> str:
    if _ASSISTANT is None:
        return json.dumps({"activated": False, "stage": "initialization",
                           "reason": "owner_enrollment_or_model_unavailable",
                           "error": "initialize ESMAIRO with an enrolled owner first"}, ensure_ascii=False)
    return json.dumps(_ASSISTANT.process_audio(pcm, sample_rate), ensure_ascii=False)


def execute_text(text: str, session_id: str) -> str:
    if _ASSISTANT is None:
        return json.dumps({"activated": False, "stage": "initialization",
                           "reason": "owner_enrollment_or_model_unavailable",
                           "error": "initialize ESMAIRO with an enrolled owner first"}, ensure_ascii=False)
    return json.dumps(_ASSISTANT.execute_text(text, session_id), ensure_ascii=False)
