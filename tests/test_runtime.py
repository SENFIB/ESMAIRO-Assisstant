from __future__ import annotations

from datetime import datetime, timezone

import pytest

from esmairo_core.automation import ApplicationAutomationEngine, AppDescriptor
from esmairo_core.calendar_engine import CalendarEngine
from esmairo_core.gmail import GmailManager
from esmairo_core.media import MediaEngine
from esmairo_core.nlu import Command, Intent
from esmairo_core.plugins import PluginManifest, PluginSystem
from esmairo_core.runtime import EsmairoRuntime
from esmairo_core.security import SecurityCenter
from esmairo_core.storage import LocalStore
from esmairo_core.task import RunStatus


class Adapter:
    def __init__(self): self.opened = []; self.locked = False
    def open_app(self, target): self.opened.append(target)
    def set_volume(self, volume): pass
    def lock_device(self): self.locked = True
    def lock(self): self.locked = True
    def state(self): return {"platform": "test"}


class Media:
    def __init__(self): self.value = {"active": True, "playing": True, "position_seconds": 5.0,
                                      "volume": 0.5, "title": "test"}
    def play(self): self.value["playing"] = True
    def pause(self): self.value["playing"] = False
    def next(self): self.value["position_seconds"] = 0
    def previous(self): self.value["position_seconds"] = 0
    def seek(self, seconds): self.value["position_seconds"] = seconds
    def set_volume(self, volume): self.value["volume"] = volume
    def get_state(self): return dict(self.value)


def make_runtime():
    adapter = Adapter()
    automation = ApplicationAutomationEngine(adapter)
    automation.register(AppDescriptor("telegram", "Telegram", "telegram"))
    media = MediaEngine(Media())
    calendar = CalendarEngine()
    security = SecurityCenter(lock_adapter=adapter)
    runtime = EsmairoRuntime(automation=automation, media=media, calendar=calendar, security=security)
    return runtime, adapter, media, calendar


def test_runtime_executes_real_adapter_handlers():
    runtime, adapter, media, calendar = make_runtime()
    opened = runtime.executor.start([Command(Intent.OPEN_APP, "open", {"app": "telegram"})])
    assert opened.status == RunStatus.COMPLETED
    assert adapter.opened == ["telegram"]
    seek = runtime.executor.start([Command(Intent.MEDIA_SEEK, "seek", {"seconds": 20, "direction": "forward"})])
    assert seek.status == RunStatus.COMPLETED
    assert media.state().position_seconds == 25
    when = datetime(2026, 12, 29, 7, 0, tzinfo=timezone.utc)
    alarm = runtime.executor.start([Command(Intent.SET_ALARM, "alarm", {"when": when})])
    assert alarm.status == RunStatus.COMPLETED
    assert len(calendar.items) == 1


def test_runtime_lock_uses_task_confirmation_and_missing_service_fails():
    runtime, adapter, _, _ = make_runtime()
    lock = runtime.executor.start([Command(Intent.LOCK_DEVICE, "lock", requires_confirmation=True)])
    assert lock.status == RunStatus.AWAITING_CONFIRMATION
    token = runtime.executor.confirm(lock.id, lock.steps[0].id, owner_authenticated=True)
    runtime.executor.resume(lock.id, token)
    assert lock.status == RunStatus.COMPLETED
    assert adapter.locked
    missing = runtime.executor.start([Command(Intent.SHOW_EMAIL, "email")])
    assert missing.status == RunStatus.FAILED
    assert "no platform handler" in missing.steps[0].error


class RuntimeOAuth:
    def exchange_code(self, code, state):
        return {"access_token": "access", "refresh_token": "refresh", "expires_in": 3600}
    def userinfo_email(self, token):
        return "owner@example.com"
    def refresh(self, token):
        return {"access_token": "access", "expires_in": 3600}


class RuntimeTransport:
    def __init__(self): self.sent = []
    def request(self, method, path, token, query=None, body=None):
        if method == "POST" and path == "messages/send":
            self.sent.append(body)
            return {"id": "sent"}
        return {"id": "ok"}


def test_injected_owner_confirmation_flag_is_ignored():
    runtime, adapter, _, _ = make_runtime()
    run = runtime.executor.start(
        [Command(Intent.LOCK_DEVICE, "lock", requires_confirmation=False)],
        context={"owner_confirmed": True},
    )
    assert run.status == RunStatus.FAILED
    assert not adapter.locked


def test_runtime_gmail_send_delegates_confirmed_capability(tmp_path):
    transport = RuntimeTransport()
    gmail = GmailManager(LocalStore(tmp_path / "runtime-gmail"), oauth=RuntimeOAuth(), transport=transport)
    gmail.connect_account("personal", "code", "state")
    runtime = EsmairoRuntime(gmail=gmail)
    command = Command(Intent.SEND_EMAIL, "send", {
        "to": "a@example.com", "subject": "s", "body": "body"
    }, requires_confirmation=True)
    run = runtime.executor.start([command])
    assert run.status == RunStatus.AWAITING_CONFIRMATION
    assert transport.sent == []
    token = runtime.executor.confirm(run.id, run.steps[0].id, owner_authenticated=True)
    runtime.executor.resume(run.id, token)
    assert run.status == RunStatus.COMPLETED
    assert len(transport.sent) == 1


class RuntimePlugin:
    def __init__(self):
        self.manifest = PluginManifest("telegram", "telegram", "Telegram")
        self.published = []
    def compose_message(self, payload): return {"draft": payload}
    def publish(self, payload): self.published.append(payload); return {"id": "post"}
    def send_message(self, payload): return {"id": "message"}
    def follow(self, payload): return {"following": True}


def test_runtime_plugin_publish_delegates_confirmed_capability():
    plugins = PluginSystem()
    plugin = RuntimePlugin()
    plugins.register(plugin)
    runtime = EsmairoRuntime(plugins=plugins)
    command = Command(Intent.PUBLISH_POST, "publish", {
        "app": "telegram", "payload": {"text": "hello"}
    }, requires_confirmation=True)
    run = runtime.executor.start([command])
    assert run.status == RunStatus.AWAITING_CONFIRMATION
    token = runtime.executor.confirm(run.id, run.steps[0].id, owner_authenticated=True)
    runtime.executor.resume(run.id, token)
    assert run.status == RunStatus.COMPLETED
    assert plugin.published == [{"text": "hello"}]
