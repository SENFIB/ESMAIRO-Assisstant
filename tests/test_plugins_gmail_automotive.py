from __future__ import annotations

import pytest

from esmairo_core.automotive import AutomotiveError, AutomotiveIntegration
from esmairo_core.gmail import GmailManager
from esmairo_core.plugins import PluginManifest, PluginSystem
from esmairo_core.storage import LocalStore


class FakePlugin:
    def __init__(self):
        self.manifest = PluginManifest("telegram", "telegram", "Telegram")
        self.calls = []
    def compose_message(self, payload):
        self.calls.append(("compose", payload))
        return {"draft": True}
    def publish(self, payload):
        self.calls.append(("publish", payload))
        return {"id": "post"}
    def send_message(self, payload):
        self.calls.append(("send", payload))
        return {"id": "message"}


def test_plugin_public_actions_require_confirmation():
    system = PluginSystem()
    plugin = FakePlugin()
    system.register(plugin)
    assert system.compose("telegram", {"text": "hello"})["draft"]
    with pytest.raises(PermissionError):
        system.publish("telegram", {"text": "hello"})
    payload = {"text": "hello"}
    token = system.issue_confirmation("telegram:publish", owner_authenticated=True, payload=payload)
    assert system.publish("telegram", payload, token)["id"] == "post"
    other_token = system.issue_confirmation("telegram:publish", owner_authenticated=True, payload=payload)
    with pytest.raises(PermissionError):
        system.publish("telegram", {"text": "different"}, other_token)
    with pytest.raises(PermissionError):
        system.publish("telegram", payload, token)


class FakeOAuth:
    def exchange_code(self, code, state):
        return {"access_token": "access", "refresh_token": "refresh-secret", "expires_in": 3600}
    def userinfo_email(self, token):
        return "owner@example.com"
    def refresh(self, token):
        assert token == "refresh-secret"
        return {"access_token": "access", "expires_in": 3600}


class FakeTransport:
    def __init__(self):
        self.calls = []
    def request(self, method, path, token, query=None, body=None):
        self.calls.append((method, path, query, body))
        if method == "GET" and path == "messages":
            return {"messages": [{"id": "m1"}]}
        if method == "GET" and path == "messages/m1":
            return {"id": "m1", "snippet": "hello", "payload": {"headers": [
                {"name": "Subject", "value": "Subject"}, {"name": "From", "value": "a@example.com"}
            ], "body": {}}}
        if method == "POST" and path == "messages/send":
            return {"id": "sent"}
        return {"id": "ok"}


def test_gmail_accounts_roundrobin_and_sensitive_send(tmp_path):
    store = LocalStore(tmp_path / "gmail-state")
    transport = FakeTransport()
    manager = GmailManager(store, oauth=FakeOAuth(), transport=transport)
    account = manager.connect_account("personal", "code", "state")
    assert account.email == "owner@example.com"
    manager.connect_account("work", "code2", "state2")
    # FakeOAuth returns the same email; IDs still exercise account switching.
    assert len(manager.list_accounts()) == 2
    assert manager.switch_account("next", "personal").id == "work"
    assert manager.switch_account("next", "work").id == "personal"  # wraparound
    messages = manager.list_messages("personal")
    assert messages[0]["subject"] == "Subject"
    with pytest.raises(PermissionError):
        manager.send_message("a@example.com", "s", "body", account_id="personal")
    payload = {"to": "a@example.com", "subject": "s", "body": "body"}
    token = manager.issue_confirmation("send:personal", owner_authenticated=True, payload=payload)
    assert manager.send_message("a@example.com", "s", "body", token, "personal")["id"] == "sent"
    other_token = manager.issue_confirmation("send:personal", owner_authenticated=True, payload=payload)
    with pytest.raises(PermissionError):
        manager.send_message("different@example.com", "s", "body", other_token, "personal")
    assert "refresh-secret" not in (tmp_path / "gmail-state" / "gmail_accounts.json").read_text()


class FakeVehicle:
    def __init__(self, safe=True):
        self.safe = safe
        self.started = 0
    def is_connected(self): return True
    def safety_status(self): return {"safe_to_start": self.safe, "parked": True}
    def start_engine(self): self.started += 1; return {"started": True}
    def set_audio(self, volume): return {"volume": volume}
    def navigate(self, destination): return {"destination": destination}
    def status(self): return {"fuel": "ok"}


def test_vehicle_requires_code_safety_and_single_use_token():
    vehicle = FakeVehicle()
    automotive = AutomotiveIntegration(vehicle)
    automotive.set_confirmation_code("123456")
    with pytest.raises(PermissionError):
        automotive.authorize("123456", owner_authenticated=False)
    token = automotive.authorize("123456", owner_authenticated=True)
    assert automotive.start_engine(token)["started"]
    assert vehicle.started == 1
    with pytest.raises(AutomotiveError):
        automotive.start_engine(token)
    unsafe = AutomotiveIntegration(FakeVehicle(safe=False))
    unsafe.set_confirmation_code("123456")
    unsafe_token = unsafe.authorize("123456", owner_authenticated=True)
    with pytest.raises(AutomotiveError):
        unsafe.start_engine(unsafe_token)
    with pytest.raises(AutomotiveError):
        automotive.set_audio(0.5)
    wrong_operation_token = automotive.authorize("123456", owner_authenticated=True,
                                                  operation="audio", payload={"volume": 0.5})
    with pytest.raises(AutomotiveError):
        automotive.start_engine(wrong_operation_token)
    audio_token = automotive.authorize("123456", owner_authenticated=True,
                                       operation="audio", payload={"volume": 0.5})
    assert automotive.set_audio(0.5, audio_token)["volume"] == 0.5
