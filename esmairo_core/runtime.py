"""Default intent-to-adapter runtime wiring.

This module connects the real engines to platform services. It does not ship
fake Telegram/Gmail/media/vehicle implementations. Optional services are
registered only when supplied; a missing service therefore fails the task.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .automation import ApplicationAutomationEngine, AutomationError
from .calendar_engine import CalendarEngine
from .gmail import GmailManager, GmailError
from .media import MediaEngine
from .nlu import Intent
from .plugins import PluginError, PluginSystem
from .security import SecurityCenter
from .task import TaskExecutor
from .automotive import AutomotiveIntegration, AutomotiveError


class EsmairoRuntime:
    def __init__(self, task_executor: TaskExecutor | None = None,
                 automation: ApplicationAutomationEngine | None = None,
                 media: MediaEngine | None = None, calendar: CalendarEngine | None = None,
                 security: SecurityCenter | None = None, gmail: GmailManager | None = None,
                 plugins: PluginSystem | None = None, automotive: AutomotiveIntegration | None = None,
                 vpn_controller=None, register_defaults: bool = True):
        self.executor = task_executor or TaskExecutor()
        self.automation = automation
        self.media = media
        self.calendar = calendar
        self.security = security
        self.gmail = gmail
        self.plugins = plugins
        self.automotive = automotive
        self.vpn_controller = vpn_controller
        if register_defaults:
            self.register_defaults()

    @property
    def task_executor(self) -> TaskExecutor:
        return self.executor

    def register_defaults(self) -> None:
        if self.automation is not None:
            self.executor.register_handler(Intent.OPEN_APP, self._open_app)
            self.executor.register_handler(Intent.REOPEN_LAST_APP, self._open_app)
        if self.media is not None:
            for intent in (Intent.MEDIA_PLAY, Intent.MEDIA_PAUSE, Intent.MEDIA_NEXT,
                           Intent.MEDIA_PREVIOUS, Intent.MEDIA_SEEK,
                           Intent.VOLUME_UP, Intent.VOLUME_DOWN):
                self.executor.register_handler(intent, self._media)
        if self.calendar is not None:
            self.executor.register_handler(Intent.SET_ALARM, self._schedule)
            self.executor.register_handler(Intent.REMINDER, self._schedule)
            self.executor.register_handler(Intent.SHOW_DATE, self._show_date)
        if self.security is not None:
            self.executor.register_handler(Intent.LOCK_DEVICE, self._lock_device)
        if self.gmail is not None:
            for intent in (Intent.SHOW_EMAIL, Intent.SEARCH_EMAIL, Intent.READ_EMAIL,
                           Intent.DELETE_EMAIL, Intent.DRAFT_EMAIL, Intent.SEND_EMAIL,
                           Intent.SWITCH_ACCOUNT):
                self.executor.register_handler(intent, self._gmail)
        if self.plugins is not None:
            for intent in (Intent.COMPOSE_MESSAGE, Intent.PUBLISH_POST, Intent.FOLLOW_PAGE):
                self.executor.register_handler(intent, self._plugin)
        if self.automotive is not None:
            self.executor.register_handler(Intent.START_VEHICLE, self._vehicle)
        if self.calendar is not None or self.media is not None or self.automation is not None:
            self.executor.register_handler(Intent.SHOW_STATUS, self._status)

    @staticmethod
    def _permissions(context: dict) -> set[str]:
        return set(context.get("permissions") or set())

    def _open_app(self, command, context: dict) -> dict:
        if self.automation is None:
            raise AutomationError("application automation is not configured")
        app_id = command.entities.get("app")
        if not app_id:
            raise AutomationError("application ID is required")
        if command.entities.get("operation") == "turn_on":
            if not context.get("owner_confirmed"):
                raise PermissionError("owner confirmation is required to change VPN state")
            if self.vpn_controller is None:
                raise AutomationError("VPN state control requires an official VPN controller")
            return self.vpn_controller.set_enabled(app_id, True)
        section = command.entities.get("section")
        if section:
            adapter = getattr(self.automation, "adapter", None)
            if not hasattr(adapter, "open_section"):
                raise AutomationError("section navigation requires a platform section adapter")
            adapter.open_section(app_id, section)
            return {"app": app_id, "section": section, "status": "opened"}
        return self.automation.open(app_id, self._permissions(context))

    def _media(self, command, context: dict) -> Any:
        if self.media is None:
            raise RuntimeError("media engine is not configured")
        intent = command.intent
        if intent == Intent.MEDIA_PLAY:
            return self.media.play()
        if intent == Intent.MEDIA_PAUSE:
            return self.media.pause()
        if intent == Intent.MEDIA_NEXT:
            return self.media.next()
        if intent == Intent.MEDIA_PREVIOUS:
            return self.media.previous()
        if intent == Intent.MEDIA_SEEK:
            seconds = command.entities.get("seconds")
            if seconds is None:
                raise ValueError("seek duration is required")
            return self.media.seek(seconds, command.entities.get("direction", "forward"))
        state = self.media.state()
        delta = 0.1 if intent == Intent.VOLUME_UP else -0.1
        return self.media.set_volume(max(0.0, min(1.0, state.volume + delta)))

    def _schedule(self, command, context: dict) -> dict:
        if self.calendar is None:
            raise RuntimeError("calendar engine is not configured")
        when = command.entities.get("when")
        if when is None:
            raise ValueError("a confirmed date/time is required")
        if command.requires_confirmation and not context.get("owner_confirmed"):
            raise PermissionError("owner confirmation is required for this schedule")
        kind = "reminder" if command.intent == Intent.REMINDER else "alarm"
        item = self.calendar.add_item(kind, command.text, when,
                                      recurrence=command.entities.get("recurrence"),
                                      require_confirmation=False)
        return {"id": item.id, "kind": item.kind, "when": item.when,
                "recurrence": item.recurrence, "status": "scheduled"}

    def _show_date(self, command, context: dict) -> dict:
        if self.calendar is None:
            raise RuntimeError("calendar engine is not configured")
        current = context.get("now") or datetime.now().astimezone()
        return {name: self.calendar.format_calendar_date(current.date(), name)
                for name in ("jalali", "gregorian", "hijri")}

    def _status(self, command, context: dict) -> dict:
        current = context.get("now") or datetime.now().astimezone()
        result = {"time": current.isoformat()}
        if self.media is not None:
            result["media"] = self.media.state().__dict__
        if self.automation is not None:
            result["automation"] = self.automation.adapter.state()
        return result

    def _lock_device(self, command, context: dict) -> dict:
        if self.security is None:
            raise RuntimeError("security center is not configured")
        if not context.get("owner_confirmed"):
            raise PermissionError("owner confirmation is required to lock the device")
        if not self.security.lock_device():
            raise RuntimeError("secure device lock is unavailable on this platform")
        return {"locked": True}

    @staticmethod
    def _confirmed_token(manager, action_id: str, payload: dict, command, context: dict) -> str:
        if not command.requires_confirmation or not context.get("owner_confirmed"):
            raise PermissionError("owner confirmation is required for this action")
        # The task gate has already validated the owner. Delegate a separate
        # payload-bound, single-use capability to the service manager.
        return manager.issue_confirmation(action_id, owner_authenticated=True, payload=payload)

    def _gmail(self, command, context: dict) -> Any:
        if self.gmail is None:
            raise GmailError("Gmail manager is not configured")
        manager = self.gmail
        account = command.entities.get("account") or context.get("gmail_account")
        intent = command.intent
        if intent == Intent.SWITCH_ACCOUNT:
            return manager.switch_account(command.entities.get("direction", "next"), account)
        if intent == Intent.SHOW_EMAIL:
            return manager.list_messages(account, query=command.entities.get("query", ""))
        if intent == Intent.SEARCH_EMAIL:
            query = command.entities.get("query")
            if not query:
                raise ValueError("search text is required")
            return manager.search(query, account)
        if intent == Intent.READ_EMAIL:
            message_id = command.entities.get("message_id")
            if not message_id:
                raise ValueError("message ID is required; select an email first")
            return manager.get_message(message_id, account)
        if intent == Intent.DRAFT_EMAIL:
            payload = self._email_payload(command)
            return manager.create_draft(payload["to"], payload["subject"], payload["body"], account)
        if intent == Intent.SEND_EMAIL:
            payload = self._email_payload(command)
            # Resolve the default account before constructing the action ID.
            resolved_account, _ = manager.resolve_account(account)
            token = self._confirmed_token(manager, f"send:{resolved_account}", payload, command, context)
            return manager.send_message(payload["to"], payload["subject"], payload["body"], token, resolved_account)
        if intent == Intent.DELETE_EMAIL:
            message_id = command.entities.get("message_id")
            message_ids = command.entities.get("message_ids") or []
            if message_id:
                message_ids = [message_id]
            if not isinstance(message_ids, list) or not message_ids:
                raise ValueError("message ID is required; select an email before trashing")
            resolved_account, _ = manager.resolve_account(account)
            results = []
            for selected_id in message_ids:
                manager._validate_message_id(selected_id)
                payload = {"message_id": selected_id}
                token = self._confirmed_token(manager, f"trash:{resolved_account}", payload, command, context)
                results.append(manager.move_to_trash(selected_id, token, resolved_account))
            return results[0] if len(results) == 1 else {"results": results, "count": len(results)}
        raise GmailError("unsupported Gmail intent")

    @staticmethod
    def _email_payload(command) -> dict:
        payload = command.entities.get("payload")
        if payload is not None:
            if not all(payload.get(key) for key in ("to", "subject", "body")):
                raise ValueError("recipient, subject, and body are required")
            return payload
        required = ("to", "subject", "body")
        if not all(command.entities.get(key) for key in required):
            raise ValueError("recipient, subject, and body are required")
        return {key: command.entities[key] for key in required}

    def _plugin(self, command, context: dict) -> dict:
        if self.plugins is None:
            raise PluginError("plugin system is not configured")
        plugin_id = command.entities.get("app") or context.get("app")
        if not plugin_id:
            raise PluginError("a social app/plugin must be selected")
        payload = command.entities.get("payload")
        if payload is None:
            payload = {"text": command.entities.get("text", "")}
        if command.intent == Intent.COMPOSE_MESSAGE:
            if not payload.get("text") and not payload.get("media"):
                raise ValueError("message/story content is required")
            return self.plugins.compose(plugin_id, payload)
        if not payload or not any(payload.values()):
            raise ValueError("a non-empty confirmed plugin payload is required")
        if command.intent == Intent.PUBLISH_POST:
            token = self._confirmed_token(self.plugins, f"{plugin_id}:publish", payload, command, context)
            return self.plugins.publish(plugin_id, payload, token)
        if command.intent == Intent.FOLLOW_PAGE:
            token = self._confirmed_token(self.plugins, f"{plugin_id}:follow", payload, command, context)
            return self.plugins.follow(plugin_id, payload, token)
        raise PluginError("unsupported plugin intent")

    def _vehicle(self, command, context: dict) -> dict:
        if self.automotive is None:
            raise AutomotiveError("vehicle integration is not configured")
        if not context.get("owner_confirmed"):
            raise PermissionError("owner re-authentication is required for vehicle start")
        token = context.get("vehicle_authorization_token")
        if not token:
            raise AutomotiveError("a fresh vehicle authorization token is required")
        return self.automotive.start_engine(token)
