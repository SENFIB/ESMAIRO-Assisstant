"""Central ESMAIRO assistant activation and owner-session gate.

The activation order is intentional and security-critical:

1. detect the configured wake phrase;
2. verify the speaker against an explicitly enrolled owner profile;
3. run passive replay/liveness checks;
4. only then create an owner session and acknowledge with "بله قربان؟".

There is no public mode, anonymous fallback, or voice-only bypass. Failed
activation returns no spoken response; the internal reason is available to the
UI/logging layer for diagnostics.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import secrets
import time
from typing import Any

from . import OWNER_ACKNOWLEDGEMENT, WAKE_PHRASE
from .anti_spoof import AntiSpoofingEngine, LivenessResult
from .audio import AudioClip
from .nlu import Command, Intent, PersianNLU
from .speaker import SpeakerVerifier, VerificationResult, VoiceProfile
from .speech import SpeechRecognizer, Transcription
from .storage import ProfileRepository
from .task import TaskExecutor, TaskRun
from .wake_word import KeywordMatch, WakeWordEngine


@dataclass
class VoiceSession:
    id: str
    owner_id: str
    created_at: float
    expires_at: float
    permissions: set[str] = field(default_factory=set)


@dataclass
class ActivationResult:
    activated: bool
    stage: str
    reason: str
    owner_id: str | None = None
    wake_match: KeywordMatch | None = None
    verification: VerificationResult | None = None
    liveness: LivenessResult | None = None
    session_id: str | None = None
    response: str | None = None
    commands: list[Command] = field(default_factory=list)
    run: TaskRun | None = None
    error: str | None = None

    @property
    def message(self) -> str | None:
        if self.run is not None and self.run.message:
            return self.run.message
        return self.response


class AssistantCore:
    def __init__(self, wake_engine: WakeWordEngine, speaker_verifier: SpeakerVerifier,
                 anti_spoof: AntiSpoofingEngine, profile: VoiceProfile | None = None,
                 profile_repository: ProfileRepository | None = None, owner_id: str | None = None,
                 nlu: PersianNLU | None = None, task_executor: TaskExecutor | None = None,
                 speech_recognizer: SpeechRecognizer | None = None,
                 session_ttl_seconds: float = 60.0):
        if getattr(wake_engine, "allowed_phrase", None) != WAKE_PHRASE:
            raise ValueError("ESMAIRO wake phrase must be exactly اسمایرو")
        self.wake_engine = wake_engine
        self.speaker_verifier = speaker_verifier
        self.anti_spoof = anti_spoof
        self.profile = profile
        self.profile_repository = profile_repository
        self.owner_id = owner_id
        self.nlu = nlu or PersianNLU()
        self.task_executor = task_executor
        self.speech_recognizer = speech_recognizer
        self.session_ttl_seconds = session_ttl_seconds
        self.sessions: dict[str, VoiceSession] = {}
        self.context_app: str | None = None
        self.context_email_ids: list[str] = []
        self.context_message_id: str | None = None
        self.context_owner_id: str | None = None

    def _profile(self) -> VoiceProfile | None:
        if self.profile is not None:
            return self.profile
        if self.profile_repository is not None and self.owner_id:
            return self.profile_repository.get(self.owner_id)
        return None

    @staticmethod
    def _denied(stage: str, reason: str, **kwargs) -> ActivationResult:
        # response remains None on every failed activation.
        return ActivationResult(False, stage, reason, response=None, **kwargs)

    def activate(self, clip: AudioClip) -> ActivationResult:
        wake_match = self.wake_engine.detect(clip)
        if wake_match is None:
            return self._denied("wake_word", "wake_phrase_not_detected")
        profile = self._profile()
        if profile is None:
            return self._denied("speaker_verification", "owner_profile_not_configured",
                                wake_match=wake_match)
        verification = self.speaker_verifier.verify(clip, profile)
        if not verification.accepted:
            return self._denied("speaker_verification", verification.reason,
                                wake_match=wake_match, verification=verification,
                                owner_id=profile.owner_id)
        liveness = self.anti_spoof.analyze(clip)
        if not liveness.alive:
            return self._denied("anti_spoofing", "liveness_check_failed",
                                wake_match=wake_match, verification=verification,
                                owner_id=profile.owner_id, liveness=liveness)
        if self.context_owner_id != profile.owner_id:
            # Do not carry app/email context across owner identities.
            self.context_app = None
            self.context_email_ids = []
            self.context_message_id = None
            self.context_owner_id = profile.owner_id
        session = VoiceSession(secrets.token_urlsafe(24), profile.owner_id,
                               time.monotonic(), time.monotonic() + self.session_ttl_seconds)
        self.sessions[session.id] = session
        return ActivationResult(True, "activated", "owner_verified", profile.owner_id,
                                wake_match, verification, liveness, session.id,
                                OWNER_ACKNOWLEDGEMENT)

    def _session(self, session_id: str | None) -> VoiceSession:
        if not session_id or session_id not in self.sessions:
            raise PermissionError("an activated owner session is required")
        session = self.sessions[session_id]
        if time.monotonic() > session.expires_at:
            del self.sessions[session_id]
            raise PermissionError("owner session expired")
        return session

    def execute_text(self, text: str, session_id: str, now=None) -> TaskRun:
        """Execute text only inside a verified, unexpired owner session."""
        session = self._session(session_id)
        if self.task_executor is None:
            raise RuntimeError("task execution engine is not configured")
        context = {"app": self.context_app, "last_app": self.context_app,
                   "permissions": session.permissions, "owner_id": session.owner_id,
                   "email_ids": list(self.context_email_ids), "message_id": self.context_message_id}
        commands = self.nlu.parse_many(text, now=now, context=context)
        # Carry the selected app into subsequent steps in a multi-step command.
        for command in commands:
            if command.intent in (Intent.OPEN_APP, Intent.REOPEN_LAST_APP) and command.entities.get("app"):
                context["app"] = command.entities["app"]
                context["last_app"] = command.entities["app"]
                self.context_app = context["app"]
            elif command.intent in (Intent.SHOW_EMAIL, Intent.SWITCH_ACCOUNT):
                context["app"] = "gmail"
                context["last_app"] = "gmail"
                self.context_app = "gmail"
        run = self.task_executor.start(commands, context)
        # Remember only IDs returned by a successful Gmail read/search. Message
        # bodies and account tokens are never added to assistant context.
        for step in run.steps:
            if step.status.value != "completed":
                continue
            if step.command.intent in (Intent.SHOW_EMAIL, Intent.SEARCH_EMAIL):
                result = step.result
                if isinstance(result, list):
                    ids = [item.get("id") for item in result
                           if isinstance(item, dict) and item.get("id")]
                    if ids:
                        self.context_email_ids = ids
                        self.context_message_id = None
                        run.context["email_ids"] = list(ids)
                        run.context["message_id"] = None
            elif step.command.intent == Intent.READ_EMAIL and isinstance(step.result, dict):
                if step.result.get("id"):
                    self.context_message_id = step.result["id"]
        return run

    def handle_audio(self, clip: AudioClip, transcript: str | None = None, now=None) -> ActivationResult:
        activation = self.activate(clip)
        if not activation.activated or transcript is None:
            return activation
        try:
            activation.run = self.execute_text(transcript, activation.session_id, now=now)
            activation.commands = [step.command for step in activation.run.steps]
        except Exception as exc:
            # Preserve the activation result while surfacing an execution error
            # to the caller; never turn it into a successful action report.
            activation.run = None
            activation.error = f"{type(exc).__name__}: {exc}"
            activation.reason = "command_execution_error:" + type(exc).__name__
            activation.response = None
        return activation

    def handle_command_audio(self, clip: AudioClip, session_id: str) -> ActivationResult:
        """Recognize a subsequent command inside an existing owner session."""
        self._session(session_id)
        if self.speech_recognizer is None:
            raise RuntimeError("offline speech recognizer is not configured")
        transcription: Transcription = self.speech_recognizer.recognize(clip)
        result = ActivationResult(True, "command", "owner_session_verified",
                                  self._session(session_id).owner_id, session_id=session_id,
                                  response=transcription.text)
        result.run = self.execute_text(transcription.text, session_id)
        result.commands = [step.command for step in result.run.steps]
        return result

    def end_session(self, session_id: str) -> None:
        self.sessions.pop(session_id, None)

    def status(self) -> dict:
        profile = self._profile()
        return {
            "product": "ESMAIRO",
            "wake_phrase_configured": self.wake_engine.allowed_phrase == WAKE_PHRASE,
            "owner_profile_calibrated": bool(profile and profile.calibrated),
            "active_sessions": sum(time.monotonic() <= session.expires_at
                                   for session in self.sessions.values()),
            "offline_core": True,
        }
