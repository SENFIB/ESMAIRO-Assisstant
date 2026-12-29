"""UI-neutral dashboard snapshot for Android/Windows front ends."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class DashboardSnapshot:
    microphone_active: bool = False
    speaker_verified: bool = False
    owner_session_active: bool = False
    internet_available: bool | None = None  # unknown is safer than assuming online
    running_operations: list[dict] = field(default_factory=list)
    offline_models: list[dict] = field(default_factory=list)
    security_events: list[dict] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "microphone_active": self.microphone_active,
            "speaker_verified": self.speaker_verified,
            "owner_session_active": self.owner_session_active,
            "internet_available": self.internet_available,
            "running_operations": self.running_operations,
            "offline_models": self.offline_models,
            "security_events": self.security_events,
            **self.extra,
        }


class DashboardModel:
    """Build status without starting a microphone or performing hidden actions."""

    def __init__(self, core=None, task_executor=None, model_manager=None, security_center=None):
        self.core = core
        self.task_executor = task_executor
        self.model_manager = model_manager
        self.security_center = security_center

    def snapshot(self) -> DashboardSnapshot:
        import time
        active_sessions = 0
        if self.core is not None:
            active_sessions = sum(time.monotonic() <= session.expires_at
                                  for session in self.core.sessions.values())
        operations = [run.to_dict() for run in self.task_executor.runs.values() if not run.finished] \
            if self.task_executor is not None else []
        events = [{"action": event.action, "outcome": event.outcome, "timestamp": event.timestamp}
                  for event in self.security_center.audit_log[-20:]] \
            if self.security_center is not None else []
        return DashboardSnapshot(
            speaker_verified=active_sessions > 0,
            owner_session_active=active_sessions > 0,
            running_operations=operations,
            offline_models=self.model_manager.status() if self.model_manager is not None else [],
            security_events=events,
            extra={"core": self.core.status() if self.core is not None else {}},
        )
