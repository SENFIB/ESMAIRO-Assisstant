from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time
from urllib import parse

import numpy as np
import pytest

from esmairo_core.anti_spoof import AntiSpoofingEngine, ChallengeResponseService
from esmairo_core.audio import AudioClip
from esmairo_core.automation import AutomationError, WindowsAutomationAdapter
from esmairo_core.gmail import GmailError, OAuthClient


def test_silence_and_challenge_reuse_expiry():
    silent = AntiSpoofingEngine().analyze(AudioClip(np.zeros(16000, dtype=np.float32)))
    assert not silent.alive
    service = ChallengeResponseService(digits=4, ttl_seconds=10)
    challenge_id, value = service.issue()
    assert service.consume(challenge_id, value)
    assert not service.consume(challenge_id, value)
    expired_id, expired_value = service.issue()
    assert not service.consume(expired_id, expired_value, now=time.monotonic() + 100)


class FakeResponse:
    def __init__(self, value):
        self.value = value
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(self.value).encode()


def test_oauth_state_and_token_exchange():
    requests = []
    def opener(req, timeout):
        requests.append(req)
        return FakeResponse({"access_token": "access", "refresh_token": "refresh", "expires_in": 3600})
    oauth = OAuthClient("client", "secret", "https://client.example/callback", opener=opener)
    url, state = oauth.authorization_url()
    assert parse.parse_qs(parse.urlparse(url).query)["state"] == [state]
    with pytest.raises(GmailError):
        oauth.exchange_code("code", "wrong-state")
    tokens = oauth.exchange_code("code", state)
    assert tokens["refresh_token"] == "refresh"
    assert requests[-1].data


class WindowsRunner:
    DEVNULL = subprocess.DEVNULL
    def __init__(self): self.calls = []
    def Popen(self, command, **kwargs):
        self.calls.append(("Popen", command, kwargs))
        return object()
    def run(self, command, **kwargs):
        self.calls.append(("run", command, kwargs))
        return subprocess.CompletedProcess(command, 0, "", "")


def test_windows_allowlist_volume_and_lock():
    runner = WindowsRunner()
    executable = sys.executable
    adapter = WindowsAutomationAdapter({Path(executable).name}, runner=runner)
    adapter.open_app(executable)
    adapter.set_volume(0.5)
    adapter.lock_device()
    assert runner.calls[0][0] == "Popen"
    assert "powershell.exe" in runner.calls[1][1]
    assert "LockWorkStation" in runner.calls[2][1][1]
    with pytest.raises(AutomationError):
        adapter.open_app("untrusted-executable")
