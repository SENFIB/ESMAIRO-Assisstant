"""Independent app plugins with official-API and confirmation boundaries."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Callable, Protocol
from urllib import request as urllib_request

from .automation import ApplicationAutomationEngine
from .confirmation import bind_action
from .task import ConfirmationManager


class PluginError(RuntimeError):
    pass


@dataclass(frozen=True)
class PluginManifest:
    id: str
    app: str
    display_name: str
    official_api: bool = True
    endpoints: dict[str, str] = field(default_factory=dict)
    permissions: tuple[str, ...] = ()


class AppPlugin(Protocol):
    manifest: PluginManifest
    def compose_message(self, payload: dict) -> dict: ...
    def publish(self, payload: dict) -> dict: ...
    def send_message(self, payload: dict) -> dict: ...
    def follow(self, payload: dict) -> dict: ...


class OfficialApiPlugin:
    """A small JSON HTTP plugin for an official app API.

    Endpoint paths are supplied by the app integration, not inferred from a
    voice command. Access tokens are provided by the owner’s token provider and
    are never written to logs or plugin manifests.
    """

    def __init__(self, manifest: PluginManifest, base_url: str,
                 token_provider: Callable[[], str], opener=None):
        if not manifest.official_api:
            raise PluginError("only official API plugins can use this transport")
        self.manifest = manifest
        self.base_url = base_url.rstrip("/")
        self.token_provider = token_provider
        self.opener = opener or urllib_request.urlopen

    def _request(self, action: str, payload: dict) -> dict:
        path = self.manifest.endpoints.get(action)
        if not path:
            raise PluginError(f"official API endpoint for {action} is not configured")
        token = self.token_provider()
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib_request.Request(self.base_url + path, data=body, method="POST", headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        try:
            with self.opener(req, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise PluginError(f"official API request failed: {type(exc).__name__}") from exc

    def compose_message(self, payload: dict) -> dict:
        return self._request("compose", payload)

    def publish(self, payload: dict) -> dict:
        return self._request("publish", payload)

    def send_message(self, payload: dict) -> dict:
        return self._request("send", payload)

    def follow(self, payload: dict) -> dict:
        return self._request("follow", payload)


class PluginSystem:
    def __init__(self, automation: ApplicationAutomationEngine | None = None,
                 confirmations: ConfirmationManager | None = None):
        self.automation = automation
        self.confirmations = confirmations or ConfirmationManager()
        self.plugins: dict[str, AppPlugin] = {}

    def register(self, plugin: AppPlugin) -> None:
        self.plugins[plugin.manifest.id] = plugin

    def open(self, app_id: str, permissions: set[str] | None = None) -> dict:
        if self.automation is None:
            raise PluginError("application automation is not configured")
        return self.automation.open(app_id, permissions)

    def compose(self, plugin_id: str, payload: dict) -> dict:
        plugin = self.plugins.get(plugin_id)
        if plugin is None:
            raise PluginError("unknown plugin")
        # Composition creates a draft/preparation only; it does not publish.
        return plugin.compose_message(payload)

    def issue_confirmation(self, action_id: str, owner_authenticated: bool = False,
                           payload: dict | None = None) -> str:
        bound_action = bind_action(action_id, payload)
        return self.confirmations.issue("plugin:" + bound_action, bound_action, owner_authenticated)

    def _authorize(self, action_id: str, token: str | None) -> None:
        if not token or not self.confirmations.consume(token, "plugin:" + action_id, action_id):
            raise PermissionError("valid owner confirmation required")

    def publish(self, plugin_id: str, payload: dict, confirmation_token: str | None = None) -> dict:
        plugin = self.plugins.get(plugin_id)
        if plugin is None:
            raise PluginError("unknown plugin")
        action_id = bind_action(f"{plugin_id}:publish", payload)
        self._authorize(action_id, confirmation_token)
        return plugin.publish(payload)

    def send_message(self, plugin_id: str, payload: dict, confirmation_token: str | None = None) -> dict:
        plugin = self.plugins.get(plugin_id)
        if plugin is None:
            raise PluginError("unknown plugin")
        action_id = bind_action(f"{plugin_id}:send", payload)
        self._authorize(action_id, confirmation_token)
        return plugin.send_message(payload)

    def follow(self, plugin_id: str, payload: dict, confirmation_token: str | None = None) -> dict:
        plugin = self.plugins.get(plugin_id)
        if plugin is None:
            raise PluginError("unknown plugin")
        action_id = bind_action(f"{plugin_id}:follow", payload)
        self._authorize(action_id, confirmation_token)
        return plugin.follow(payload)
