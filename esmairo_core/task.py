"""Confirmation-aware, recoverable multi-step task execution."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import secrets
import time
from typing import Any, Callable, Iterable

from .nlu import Command, Intent


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    PAUSED = "paused"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


class RunStatus(str, Enum):
    RUNNING = "running"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    NEEDS_CLARIFICATION = "needs_clarification"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class TaskStep:
    id: str
    command: Command
    status: StepStatus = StepStatus.PENDING
    result: Any = None
    error: str | None = None
    permission: str | None = None
    sensitive: bool = False


@dataclass
class TaskRun:
    id: str
    steps: list[TaskStep]
    status: RunStatus = RunStatus.RUNNING
    current_index: int = 0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    message: str | None = None
    context: dict = field(default_factory=dict, repr=False)

    @property
    def finished(self) -> bool:
        return self.status in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "status": self.status.value,
            "current_index": self.current_index,
            "message": self.message,
            "steps": [{
                "id": step.id, "intent": step.command.intent.value,
                "status": step.status.value, "result": step.result,
                "error": step.error, "sensitive": step.sensitive,
            } for step in self.steps],
        }


@dataclass
class _Confirmation:
    run_id: str
    step_id: str
    expires: float


class ConfirmationManager:
    """Issue short-lived, single-use owner confirmation capabilities."""

    def __init__(self, ttl_seconds: float = 120.0):
        self.ttl_seconds = ttl_seconds
        self._items: dict[str, _Confirmation] = {}

    def issue(self, run_id: str, step_id: str, owner_authenticated: bool = False) -> str:
        if not owner_authenticated:
            raise PermissionError("owner authentication is required for confirmation")
        token = secrets.token_urlsafe(32)
        self._items[token] = _Confirmation(run_id, step_id, time.monotonic() + self.ttl_seconds)
        return token

    def consume(self, token: str, run_id: str, step_id: str) -> bool:
        item = self._items.pop(token, None)
        if item is None or time.monotonic() > item.expires:
            return False
        return item.run_id == run_id and item.step_id == step_id


StepHandler = Callable[[Command, dict], Any]


class TaskExecutor:
    """Execute planned commands with explicit permissions and confirmation.

    Handlers are registered by the platform/plugin layer.  The core does not
    contain fake implementations of Telegram, Gmail, media, or vehicle actions.
    A missing handler fails the run instead of reporting a false success.
    """

    def __init__(self, confirmation_manager: ConfirmationManager | None = None):
        self.confirmations = confirmation_manager or ConfirmationManager()
        self._handlers: dict[Intent, tuple[StepHandler, str | None, bool | None]] = {}
        self.runs: dict[str, TaskRun] = {}
        self._completed_steps: set[tuple[str, str]] = set()

    def register_handler(self, intent: Intent, handler: StepHandler,
                         permission: str | None = None, sensitive: bool | None = None) -> None:
        self._handlers[intent] = (handler, permission, sensitive)

    def start(self, commands: Iterable[Command], context: dict | None = None) -> TaskRun:
        commands = list(commands)
        run_id = secrets.token_hex(12)
        steps = [TaskStep(f"{run_id}:step:{index}", command,
                          sensitive=command.requires_confirmation)
                 for index, command in enumerate(commands)]
        # Never trust a caller-supplied owner_confirmed flag. It is added to
        # the handler context only by _advance after a valid confirmation.
        safe_context = dict(context or {})
        safe_context.pop("owner_confirmed", None)
        run = TaskRun(run_id, steps, context=safe_context)
        self.runs[run_id] = run
        self._advance(run, safe_context, tokens=None)
        return run

    def execute(self, commands: Iterable[Command], context: dict | None = None,
                confirmation_tokens: Iterable[str] | None = None) -> TaskRun:
        run = self.start(commands, context)
        for token in confirmation_tokens or []:
            if run.status == RunStatus.AWAITING_CONFIRMATION:
                self.resume(run.id, token)
        return run

    def confirm(self, run_id: str, step_id: str, owner_authenticated: bool = False) -> str:
        run = self._get_run(run_id)
        step = self._get_step(run, step_id)
        if (run.status != RunStatus.AWAITING_CONFIRMATION or step.status != StepStatus.PAUSED
                or run.message != "owner confirmation required"):
            raise RuntimeError("run is not awaiting this confirmation")
        return self.confirmations.issue(run_id, step_id, owner_authenticated)

    def resume(self, run_id: str, token: str) -> TaskRun:
        run = self._get_run(run_id)
        if run.current_index >= len(run.steps):
            # Consume/check the capability as well, so a reused token is
            # reported as an authorization failure rather than a false success.
            self.confirmations.consume(token, run_id, "")
            raise PermissionError("invalid, expired, or reused confirmation token")
        step = run.steps[run.current_index]
        if not self.confirmations.consume(token, run_id, step.id):
            raise PermissionError("invalid, expired, or reused confirmation token")
        if run.status != RunStatus.AWAITING_CONFIRMATION:
            raise RuntimeError("run is not awaiting confirmation")
        self._advance(run, run.context, tokens={step.id})
        return run

    def stop(self, run_id: str) -> TaskRun:
        run = self._get_run(run_id)
        if not run.finished:
            run.status = RunStatus.CANCELLED
            run.message = "operation stopped by owner"
            for step in run.steps[run.current_index:]:
                if step.status in (StepStatus.PENDING, StepStatus.RUNNING, StepStatus.PAUSED):
                    step.status = StepStatus.CANCELLED
        return run

    def retry_failed(self, run_id: str) -> TaskRun:
        run = self._get_run(run_id)
        if run.status != RunStatus.FAILED:
            raise RuntimeError("only failed runs can be retried")
        step = run.steps[run.current_index]
        if step.status != StepStatus.FAILED:
            raise RuntimeError("failed step not found")
        # A retry is a new attempt, never a duplicate of a completed step.
        step.status = StepStatus.PENDING
        step.error = None
        run.status = RunStatus.RUNNING
        self._advance(run, run.context, tokens=None)
        return run

    def supply_command(self, run_id: str, command: Command) -> TaskRun:
        """Replace an ambiguous step with a corrected owner command."""
        run = self._get_run(run_id)
        if run.status != RunStatus.NEEDS_CLARIFICATION or run.current_index >= len(run.steps):
            raise RuntimeError("run is not awaiting clarification")
        step = run.steps[run.current_index]
        if step.command.clarification is None:
            raise RuntimeError("current step does not need clarification")
        step.command = command
        step.status = StepStatus.PENDING
        step.error = None
        step.sensitive = command.requires_confirmation
        run.status = RunStatus.RUNNING
        run.message = None
        self._advance(run, run.context, tokens=None)
        return run

    def resume_after_permission(self, run_id: str) -> TaskRun:
        """Resume a permission pause only after the context grants permission."""
        run = self._get_run(run_id)
        if run.status != RunStatus.AWAITING_CONFIRMATION or run.current_index >= len(run.steps):
            raise RuntimeError("run is not awaiting a permission")
        step = run.steps[run.current_index]
        if not run.message or not run.message.startswith("permission required:"):
            raise RuntimeError("run is not awaiting a permission")
        if not step.permission or step.permission not in set(run.context.get("permissions") or set()):
            raise PermissionError("permission has not been granted")
        run.status = RunStatus.RUNNING
        run.message = None
        self._advance(run, run.context, tokens=None)
        return run

    def _get_run(self, run_id: str) -> TaskRun:
        try:
            return self.runs[run_id]
        except KeyError as exc:
            raise KeyError("unknown task run") from exc

    @staticmethod
    def _get_step(run: TaskRun, step_id: str) -> TaskStep:
        for step in run.steps:
            if step.id == step_id:
                return step
        raise KeyError("unknown task step")

    def _advance(self, run: TaskRun, context: dict, tokens: set[str] | None) -> None:
        tokens = tokens or set()
        while run.current_index < len(run.steps):
            step = run.steps[run.current_index]
            if (run.id, step.id) in self._completed_steps or step.status == StepStatus.COMPLETED:
                self._completed_steps.add((run.id, step.id))
                run.current_index += 1
                continue
            command = step.command
            if command.clarification:
                step.status = StepStatus.PAUSED
                run.status = RunStatus.NEEDS_CLARIFICATION
                run.message = command.clarification
                return
            registration = self._handlers.get(command.intent)
            if registration is None and command.intent == Intent.REOPEN_LAST_APP:
                # Reopening is the same authorized operation as opening the
                # resolved previous app, not a new privileged capability.
                registration = self._handlers.get(Intent.OPEN_APP)
            if registration is None:
                step.status = StepStatus.FAILED
                step.error = f"no platform handler registered for {command.intent.value}"
                run.status = RunStatus.FAILED
                run.message = step.error
                return
            handler, permission, sensitive_override = registration
            step.permission = permission
            step.sensitive = bool(command.requires_confirmation or (sensitive_override is True))
            if permission and permission not in set(context.get("permissions") or set()):
                step.status = StepStatus.PAUSED
                run.status = RunStatus.AWAITING_CONFIRMATION
                run.message = f"permission required: {permission}"
                return
            if step.sensitive and step.id not in tokens:
                step.status = StepStatus.PAUSED
                run.status = RunStatus.AWAITING_CONFIRMATION
                run.message = "owner confirmation required"
                return
            step.status = StepStatus.RUNNING
            handler_context = dict(context)
            if step.sensitive and step.id in tokens:
                # This is an internal capability for trusted runtime handlers:
                # the task gate has just validated a one-time owner confirmation.
                handler_context["owner_confirmed"] = True
            try:
                step.result = handler(command, handler_context)
            except Exception as exc:  # handler failures are visible to the caller
                step.status = StepStatus.FAILED
                step.error = f"{type(exc).__name__}: {exc}"
                run.status = RunStatus.FAILED
                run.message = step.error
                return
            step.status = StepStatus.COMPLETED
            self._completed_steps.add((run.id, step.id))
            run.current_index += 1
        run.status = RunStatus.COMPLETED
        run.message = "all steps completed"


class AutonomousTaskEngine:
    """High-level NLU + executor façade used by platform front ends."""

    def __init__(self, nlu, executor: TaskExecutor):
        self.nlu = nlu
        self.executor = executor

    def submit(self, text: str, context: dict | None = None, now=None) -> TaskRun:
        commands = self.nlu.parse_many(text, now=now, context=context)
        return self.executor.start(commands, context)

    def clarify(self, run_id: str, text: str, now=None) -> TaskRun:
        run = self.executor._get_run(run_id)
        current = run.steps[run.current_index].command
        command = self.nlu.parse(text, now=now, context=run.context)
        # A free-form answer to a content prompt is content, not a new unknown
        # command. Structured email fields still require an explicit Command or
        # a complete follow-up command; the engine never guesses them.
        if command.intent == Intent.UNKNOWN and current.intent in {
                Intent.COMPOSE_MESSAGE, Intent.PUBLISH_POST, Intent.FOLLOW_PAGE}:
            entities = dict(current.entities)
            key = "url" if current.intent == Intent.FOLLOW_PAGE and (
                text.startswith(("http://", "https://", "www.")) or "@" in text) else "text"
            entities[key] = text
            command = Command(current.intent, text, entities, current.confidence,
                              current.requires_confirmation)
        return self.executor.supply_command(run_id, command)

    def confirm(self, run_id: str, step_id: str, owner_authenticated: bool = False) -> str:
        return self.executor.confirm(run_id, step_id, owner_authenticated)

    def resume(self, run_id: str, token: str) -> TaskRun:
        return self.executor.resume(run_id, token)

    def stop(self, run_id: str) -> TaskRun:
        return self.executor.stop(run_id)
