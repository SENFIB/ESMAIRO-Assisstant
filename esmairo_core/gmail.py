"""Multi-account Gmail manager using Google's official OAuth/API endpoints.

Passwords are never requested or stored. Refresh tokens are kept only inside
the encrypted LocalStore; short-lived access tokens remain in memory. Sending,
trashing and permanently emptying Trash require a single-use owner confirmation.
"""
from __future__ import annotations

from base64 import urlsafe_b64encode
from dataclasses import dataclass
from email.message import EmailMessage
import json
import re
import secrets
import time
from typing import Protocol
from urllib import parse, request as urllib_request

from .confirmation import bind_action
from .storage import LocalStore
from .task import ConfirmationManager


class GmailError(RuntimeError):
    pass


@dataclass
class GmailAccount:
    id: str
    email: str
    default: bool = False


GMAIL_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
)


class OAuthClient:
    """Authorization-code OAuth flow with CSRF state and token refresh."""

    def __init__(self, client_id: str, client_secret: str, redirect_uri: str, opener=None):
        if not client_id or not client_secret or not redirect_uri:
            raise GmailError("OAuth client ID, secret and redirect URI are required")
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.opener = opener or urllib_request.urlopen
        self._states: dict[str, float] = {}

    def authorization_url(self) -> tuple[str, str]:
        state = secrets.token_urlsafe(24)
        self._states[state] = time.monotonic() + 600
        query = parse.urlencode({
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(GMAIL_SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "include_granted_scopes": "true",
        })
        return "https://accounts.google.com/o/oauth2/v2/auth?" + query, state

    def _post_token(self, values: dict) -> dict:
        body = parse.urlencode(values).encode("ascii")
        req = urllib_request.Request("https://oauth2.googleapis.com/token", data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with self.opener(req, timeout=30) as response:
                result = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise GmailError(f"OAuth token request failed: {type(exc).__name__}") from exc
        if "access_token" not in result:
            raise GmailError("OAuth response did not contain an access token")
        return result

    def exchange_code(self, code: str, state: str) -> dict:
        if state not in self._states or time.monotonic() > self._states[state]:
            raise GmailError("invalid or expired OAuth state")
        del self._states[state]
        result = self._post_token({
            "code": code, "client_id": self.client_id, "client_secret": self.client_secret,
            "redirect_uri": self.redirect_uri, "grant_type": "authorization_code",
        })
        if not result.get("refresh_token"):
            raise GmailError("Google did not return a refresh token; repeat consent with prompt=consent")
        return result

    def refresh(self, refresh_token: str) -> dict:
        return self._post_token({
            "refresh_token": refresh_token, "client_id": self.client_id,
            "client_secret": self.client_secret, "grant_type": "refresh_token",
        })

    def userinfo_email(self, access_token: str) -> str:
        req = urllib_request.Request("https://openidconnect.googleapis.com/v1/userinfo",
                                     headers={"Authorization": "Bearer " + access_token})
        try:
            with self.opener(req, timeout=30) as response:
                result = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise GmailError(f"could not verify Google account: {type(exc).__name__}") from exc
        email = result.get("email")
        if not email or not result.get("email_verified", False):
            raise GmailError("Google account email was not verified")
        return email


class GmailTransport(Protocol):
    def request(self, method: str, path: str, access_token: str,
                query: dict | None = None, body: dict | None = None) -> dict: ...


class UrllibGmailTransport:
    def __init__(self, opener=None):
        self.opener = opener or urllib_request.urlopen

    def request(self, method: str, path: str, access_token: str,
                query: dict | None = None, body: dict | None = None) -> dict:
        url = "https://gmail.googleapis.com/gmail/v1/users/me/" + path.lstrip("/")
        if query:
            url += "?" + parse.urlencode(query, doseq=True)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib_request.Request(url, data=data, method=method, headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json",
        })
        try:
            with self.opener(req, timeout=30) as response:
                raw = response.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception as exc:
            raise GmailError(f"Gmail API request failed: {type(exc).__name__}") from exc


class GmailManager:
    def __init__(self, store: LocalStore, oauth: OAuthClient | None = None,
                 transport: GmailTransport | None = None,
                 confirmations: ConfirmationManager | None = None):
        self.store = store
        self.oauth = oauth
        self.transport = transport or UrllibGmailTransport()
        self.confirmations = confirmations or ConfirmationManager()
        self._access_tokens: dict[str, tuple[str, float]] = {}

    def _data(self) -> dict:
        return self.store.read("gmail_accounts", {"accounts": {}})

    def _write(self, data: dict) -> None:
        self.store.write("gmail_accounts", data)

    def connect_account(self, account_id: str, code: str, state: str) -> GmailAccount:
        if self.oauth is None:
            raise GmailError("OAuth client is not configured")
        if not account_id or not account_id.replace("_", "").replace("-", "").isalnum():
            raise GmailError("invalid account ID")
        tokens = self.oauth.exchange_code(code, state)
        email = self.oauth.userinfo_email(tokens["access_token"])
        data = self._data()
        accounts = data.setdefault("accounts", {})
        accounts[account_id] = {"email": email, "refresh_token": tokens["refresh_token"],
                                "default": not accounts}
        self._write(data)
        self._access_tokens.pop(account_id, None)
        return GmailAccount(account_id, email, bool(accounts[account_id]["default"]))

    def list_accounts(self) -> list[GmailAccount]:
        return [GmailAccount(account_id, value["email"], bool(value.get("default")))
                for account_id, value in self._data().get("accounts", {}).items()]

    def set_default(self, account_id: str) -> None:
        data = self._data()
        accounts = data.get("accounts", {})
        if account_id not in accounts:
            raise GmailError("unknown Gmail account")
        for value in accounts.values():
            value["default"] = False
        accounts[account_id]["default"] = True
        self._write(data)

    def _account_record(self, account_id: str | None = None) -> tuple[str, dict]:
        data = self._data()
        accounts = data.get("accounts", {})
        if not accounts:
            raise GmailError("no Gmail account connected")
        if account_id is None:
            account_id = next((key for key, value in accounts.items() if value.get("default")),
                              next(iter(accounts)))
        if account_id not in accounts:
            raise GmailError("unknown Gmail account")
        return account_id, accounts[account_id]

    def switch_account(self, direction: str = "next", current_id: str | None = None) -> GmailAccount:
        accounts = self.list_accounts()
        if not accounts:
            raise GmailError("no Gmail account connected")
        current = current_id or next((a.id for a in accounts if a.default), accounts[0].id)
        ids = [account.id for account in accounts]
        if current not in ids:
            current = ids[0]
        index = ids.index(current)
        step = 1 if direction == "next" else -1
        selected = ids[(index + step) % len(ids)]
        self.set_default(selected)
        return next(account for account in accounts if account.id == selected)

    def resolve_account(self, account_id: str | None = None) -> tuple[str, dict]:
        """Resolve the default/explicit account without exposing its tokens."""
        account_id, record = self._account_record(account_id)
        return account_id, {"email": record["email"], "default": bool(record.get("default"))}

    def _access_token(self, account_id: str) -> str:
        cached = self._access_tokens.get(account_id)
        if cached and time.monotonic() < cached[1] - 60:
            return cached[0]
        if self.oauth is None:
            raise GmailError("OAuth client is not configured")
        _, record = self._account_record(account_id)
        tokens = self.oauth.refresh(record["refresh_token"])
        token = tokens["access_token"]
        expires = time.monotonic() + int(tokens.get("expires_in", 3600))
        self._access_tokens[account_id] = (token, expires)
        return token

    def _request(self, account_id: str | None, method: str, path: str,
                 query: dict | None = None, body: dict | None = None) -> dict:
        account_id, _ = self._account_record(account_id)
        return self.transport.request(method, path, self._access_token(account_id), query, body)

    @staticmethod
    def _decode_body(part: dict) -> str:
        data = part.get("body", {}).get("data")
        if not data:
            return ""
        try:
            import base64
            return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
        except Exception:
            return ""

    @classmethod
    def _message_view(cls, message: dict) -> dict:
        headers = {item.get("name", "").lower(): item.get("value", "")
                   for item in message.get("payload", {}).get("headers", [])}
        payload = message.get("payload", {})
        body = cls._decode_body(payload)
        if not body:
            for part in payload.get("parts", []):
                if part.get("mimeType") == "text/plain":
                    body = cls._decode_body(part)
                    break
        return {"id": message.get("id"), "threadId": message.get("threadId"),
                "subject": headers.get("subject", ""), "from": headers.get("from", ""),
                "date": headers.get("date", ""), "snippet": message.get("snippet", ""),
                "body": body[:20000]}

    def list_messages(self, account_id: str | None = None, query: str = "",
                      max_results: int = 10, label: str = "INBOX") -> list[dict]:
        max_results = max(1, min(50, int(max_results)))
        params = {"q": query, "maxResults": max_results}
        if label:
            params["labelIds"] = label
        result = self._request(account_id, "GET", "messages", params)
        messages = []
        for item in result.get("messages", [])[:max_results]:
            detail = self._request(account_id, "GET", "messages/" + item["id"], {"format": "metadata"})
            messages.append(self._message_view(detail))
        return messages

    @staticmethod
    def _validate_message_id(message_id: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", message_id or ""):
            raise GmailError("invalid message ID")

    def get_message(self, message_id: str, account_id: str | None = None) -> dict:
        self._validate_message_id(message_id)
        result = self._request(account_id, "GET", "messages/" + message_id, {"format": "full"})
        return self._message_view(result)

    def search(self, query: str, account_id: str | None = None, max_results: int = 10) -> list[dict]:
        return self.list_messages(account_id, query=query, max_results=max_results, label="")

    @staticmethod
    def _raw_message(to: str, subject: str, body: str) -> str:
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        return urlsafe_b64encode(message.as_bytes()).decode("ascii").rstrip("=")

    def create_draft(self, to: str, subject: str, body: str,
                     account_id: str | None = None) -> dict:
        if not to or not subject:
            raise GmailError("recipient and subject are required")
        raw = self._raw_message(to, subject, body)
        return self._request(account_id, "POST", "drafts", body={"message": {"raw": raw}})

    def issue_confirmation(self, action_id: str, owner_authenticated: bool = False,
                           payload: dict | None = None) -> str:
        bound_action = bind_action(action_id, payload)
        return self.confirmations.issue("gmail:" + bound_action, bound_action, owner_authenticated)

    def _authorize(self, action_id: str, token: str | None) -> None:
        if not token or not self.confirmations.consume(token, "gmail:" + action_id, action_id):
            raise PermissionError("valid owner confirmation required")

    def send_message(self, to: str, subject: str, body: str,
                     confirmation_token: str | None = None,
                     account_id: str | None = None) -> dict:
        account_id, _ = self._account_record(account_id)
        raw = self._raw_message(to, subject, body)
        action_id = bind_action(f"send:{account_id}", {"to": to, "subject": subject, "body": body})
        self._authorize(action_id, confirmation_token)
        return self._request(account_id, "POST", "messages/send", body={"raw": raw})

    def move_to_trash(self, message_id: str, confirmation_token: str | None = None,
                      account_id: str | None = None) -> dict:
        account_id, _ = self._account_record(account_id)
        self._validate_message_id(message_id)
        action_id = bind_action(f"trash:{account_id}", {"message_id": message_id})
        self._authorize(action_id, confirmation_token)
        return self._request(account_id, "POST", "messages/" + message_id + "/modify",
                             body={"addLabelIds": ["TRASH"], "removeLabelIds": ["INBOX"]})

    def restore_from_trash(self, message_id: str, confirmation_token: str | None = None,
                           account_id: str | None = None) -> dict:
        account_id, _ = self._account_record(account_id)
        self._validate_message_id(message_id)
        action_id = bind_action(f"restore:{account_id}", {"message_id": message_id})
        self._authorize(action_id, confirmation_token)
        return self._request(account_id, "POST", "messages/" + message_id + "/modify",
                             body={"addLabelIds": ["INBOX"], "removeLabelIds": ["TRASH"]})

    def list_trash(self, account_id: str | None = None, max_results: int = 50) -> list[dict]:
        return self.list_messages(account_id, max_results=max_results, label="TRASH")

    def empty_trash(self, confirmation_token: str | None = None,
                    account_id: str | None = None) -> dict:
        account_id, _ = self._account_record(account_id)
        self._authorize(f"empty-trash:{account_id}", confirmation_token)
        result = self._request(account_id, "GET", "messages", {"labelIds": "TRASH", "maxResults": 100})
        deleted = 0
        for item in result.get("messages", []):
            self._request(account_id, "DELETE", "messages/" + item["id"])
            deleted += 1
        return {"deleted": deleted}
