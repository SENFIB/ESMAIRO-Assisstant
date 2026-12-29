from __future__ import annotations

import json

import pytest

from esmairo_core.nlu import Command, Intent, PersianNLU
from esmairo_core.security import SecurityCenter
from esmairo_core.storage import LocalStore, PersonalContextEngine, ProfileRepository
from esmairo_core.task import AutonomousTaskEngine, ConfirmationManager, RunStatus, StepStatus, TaskExecutor


def command(intent=Intent.SEND_EMAIL, sensitive=True):
    return Command(intent, "test", requires_confirmation=sensitive)


def test_sensitive_step_requires_one_time_confirmation():
    executor = TaskExecutor()
    calls = []
    executor.register_handler(Intent.SEND_EMAIL, lambda c, ctx: calls.append("sent") or {"id": "1"}, sensitive=True)
    run = executor.start([command()])
    assert run.status == RunStatus.AWAITING_CONFIRMATION
    assert calls == []
    step = run.steps[0]
    token = executor.confirm(run.id, step.id, owner_authenticated=True)
    executor.resume(run.id, token)
    assert run.status == RunStatus.COMPLETED
    assert calls == ["sent"]
    with pytest.raises(PermissionError):
        executor.resume(run.id, token)


def test_confirmation_cannot_bypass_permission():
    executor = TaskExecutor()
    executor.register_handler(Intent.OPEN_APP, lambda c, ctx: None, permission="camera")
    run = executor.start([command(Intent.OPEN_APP, sensitive=False)], context={"permissions": set()})
    assert run.status == RunStatus.AWAITING_CONFIRMATION
    with pytest.raises(RuntimeError):
        executor.confirm(run.id, run.steps[0].id, owner_authenticated=True)


def test_missing_handler_fails_instead_of_faking_success():
    executor = TaskExecutor()
    run = executor.start([command(Intent.MEDIA_PLAY, sensitive=False)])
    assert run.status == RunStatus.FAILED
    assert "no platform handler" in run.steps[0].error


def test_clarification_replacement_retry_and_stop_recovery():
    executor = TaskExecutor()
    calls = []
    executor.register_handler(Intent.OPEN_APP, lambda c, ctx: calls.append(c.entities["app"]))
    ambiguous = Command(Intent.UNKNOWN, "برو", clarification="کدام برنامه؟")
    run = executor.start([ambiguous])
    assert run.status == RunStatus.NEEDS_CLARIFICATION
    executor.supply_command(run.id, Command(Intent.OPEN_APP, "تلگرام", {"app": "telegram"}))
    assert run.status == RunStatus.COMPLETED
    assert calls == ["telegram"]

    attempts = []
    def flaky(command, context):
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("temporary")
        return "ok"
    executor.register_handler(Intent.MEDIA_PLAY, flaky)
    failed = executor.start([command(Intent.MEDIA_PLAY, sensitive=False)])
    assert failed.status == RunStatus.FAILED
    executor.retry_failed(failed.id)
    assert failed.status == RunStatus.COMPLETED
    assert len(attempts) == 2

    stopped = executor.start([command(Intent.OPEN_APP, sensitive=True)])
    executor.stop(stopped.id)
    assert stopped.status == RunStatus.CANCELLED


def test_freeform_clarification_becomes_content_command():
    executor = TaskExecutor()
    seen = []
    executor.register_handler(Intent.COMPOSE_MESSAGE, lambda c, ctx: seen.append(c.entities.get("text")))
    engine = AutonomousTaskEngine(PersianNLU(), executor)
    run = engine.submit("یک پیام آماده کن", context={"app": "telegram"})
    assert run.status == RunStatus.NEEDS_CLARIFICATION
    engine.clarify(run.id, "سلام")
    assert run.status == RunStatus.COMPLETED
    assert seen == ["سلام"]


def test_pin_authentication_and_rate_limit():
    security = SecurityCenter(max_attempts=2, lockout_seconds=10)
    security.set_pin("1234")
    assert security.verify_pin("1234")
    assert not security.verify_pin("9999")
    assert not security.verify_pin("9999")
    assert not security.verify_pin("1234")  # locked after failed attempts
    assert security.authenticate_owner(pin=None) is False  # no voice fallback


def test_pin_persists_encrypted_and_audit_redacts_secrets(tmp_path):
    store = LocalStore(tmp_path / "security-state")
    security = SecurityCenter(store=store)
    security.set_pin("1234")
    security.record("test", "success", {"pin": "1234", "permission": "media.control"})
    assert security.audit_log[-1].details == {"permission": "media.control"}
    restored = SecurityCenter(store=LocalStore(tmp_path / "security-state"))
    assert restored.verify_pin("1234")
    assert "1234" not in (tmp_path / "security-state" / "security.json").read_text()


def test_encrypted_store_and_context_consent(tmp_path, calibrated_verifier):
    _, profile = calibrated_verifier
    store = LocalStore(tmp_path / "state")
    repository = ProfileRepository(store)
    repository.save(profile)
    raw = (tmp_path / "state" / "voice_profiles.json").read_text()
    assert profile.owner_id not in raw
    assert repository.get("owner").owner_id == "owner"
    context = PersonalContextEngine(store, owner_consent=False)
    with pytest.raises(PermissionError):
        context.set("owner_name", "Alice")
    context.owner_consent = True
    context.set("owner_name", "Alice")
    assert context.get("owner_name") == "Alice"
    assert "Alice" not in (tmp_path / "state" / "personal_context.json").read_text()
    assert context.export()["owner_name"] == "Alice"
    context.clear()
    assert context.all() == {}
