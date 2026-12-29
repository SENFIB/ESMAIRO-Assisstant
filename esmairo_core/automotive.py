"""Automotive integration with explicit official-adapter and safety checks.

This module does not contain or attempt to bypass immobilizers, anti-theft
systems, or vehicle safety locks. A vehicle can only be controlled through an
official compatible adapter after owner re-authentication and a one-time code
authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import secrets
import time
from typing import Protocol

from .confirmation import payload_digest


class VehicleAdapter(Protocol):
    def is_connected(self) -> bool: ...
    def safety_status(self) -> dict: ...
    def start_engine(self) -> dict: ...
    def set_audio(self, volume: float) -> dict: ...
    def navigate(self, destination: str) -> dict: ...
    def status(self) -> dict: ...


class AutomotiveError(RuntimeError):
    pass


@dataclass
class _VehicleCode:
    salt: bytes
    hash: bytes


class AutomotiveIntegration:
    def __init__(self, adapter: VehicleAdapter | None = None, max_attempts: int = 3,
                 lockout_seconds: float = 60.0, authorization_ttl: float = 30.0):
        self.adapter = adapter
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self.authorization_ttl = authorization_ttl
        self._code: _VehicleCode | None = None
        self._attempts = 0
        self._locked_until = 0.0
        self._authorizations: dict[str, tuple[float, str, str]] = {}

    @staticmethod
    def _hash_code(code: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), salt, 120_000)

    def set_confirmation_code(self, code: str, owner_authenticated: bool = True) -> None:
        if not owner_authenticated:
            raise PermissionError("owner authentication is required")
        if not code.isdigit() or not 6 <= len(code) <= 12:
            raise ValueError("vehicle code must contain 6 to 12 digits")
        salt = secrets.token_bytes(16)
        self._code = _VehicleCode(salt, self._hash_code(code, salt))
        self._attempts = 0
        self._locked_until = 0.0

    def authorize(self, code: str, owner_authenticated: bool = False,
                  operation: str = "start", payload=None) -> str:
        """Exchange a code + secure owner auth for a one-time operation token."""
        if operation not in {"start", "audio", "navigate"}:
            raise ValueError("unsupported vehicle operation")
        if not owner_authenticated:
            raise PermissionError("secure owner re-authentication is required")
        if time.monotonic() < self._locked_until:
            raise AutomotiveError("vehicle authorization is temporarily locked")
        if self._code is None:
            raise AutomotiveError("vehicle confirmation code is not configured")
        candidate = self._hash_code(code, self._code.salt)
        if not hmac.compare_digest(candidate, self._code.hash):
            self._attempts += 1
            if self._attempts >= self.max_attempts:
                self._locked_until = time.monotonic() + self.lockout_seconds
                self._attempts = 0
            raise AutomotiveError("invalid vehicle confirmation code")
        self._attempts = 0
        token = secrets.token_urlsafe(32)
        self._authorizations[token] = (
            time.monotonic() + self.authorization_ttl, operation, payload_digest(payload)
        )
        return token

    def _consume_authorization(self, token: str, operation: str, payload=None) -> None:
        item = self._authorizations.pop(token, None)
        if item is None:
            raise AutomotiveError("invalid, expired, or reused vehicle authorization")
        expiry, expected_operation, expected_payload = item
        if (time.monotonic() > expiry or expected_operation != operation
                or expected_payload != payload_digest(payload)):
            raise AutomotiveError("vehicle authorization does not match this operation")

    def _safety(self) -> dict:
        if self.adapter is None:
            raise AutomotiveError("no official vehicle adapter is configured")
        if not self.adapter.is_connected():
            raise AutomotiveError("vehicle is not connected")
        status = self.adapter.safety_status()
        # Fail closed: all safety fields must be explicitly supplied by the
        # official adapter. No inferred or default-safe value is accepted.
        if status.get("safe_to_start") is not True:
            raise AutomotiveError("vehicle safety conditions are not satisfied")
        if status.get("parked") is not True:
            raise AutomotiveError("vehicle must be parked for this operation")
        return status

    def start_engine(self, authorization_token: str) -> dict:
        self._consume_authorization(authorization_token, "start")
        self._safety()
        try:
            return self.adapter.start_engine()
        except Exception as exc:
            raise AutomotiveError(f"official vehicle start failed: {type(exc).__name__}") from exc

    def set_audio(self, volume: float, authorization_token: str | None = None) -> dict:
        if not 0.0 <= volume <= 1.0:
            raise ValueError("volume must be between 0 and 1")
        if authorization_token is None:
            raise AutomotiveError("vehicle audio requires operation authorization")
        if self.adapter is None or not self.adapter.is_connected():
            raise AutomotiveError("vehicle is not connected")
        self._consume_authorization(authorization_token, "audio", {"volume": volume})
        return self.adapter.set_audio(volume)

    def navigate(self, destination: str, authorization_token: str | None = None) -> dict:
        if not destination.strip():
            raise ValueError("destination is required")
        if authorization_token is None:
            raise AutomotiveError("vehicle navigation requires operation authorization")
        if self.adapter is None or not self.adapter.is_connected():
            raise AutomotiveError("vehicle is not connected")
        self._consume_authorization(authorization_token, "navigate", {"destination": destination})
        return self.adapter.navigate(destination)

    def status(self) -> dict:
        if self.adapter is None:
            return {"connected": False, "supported": False}
        try:
            return {"connected": self.adapter.is_connected(), "supported": True,
                    "vehicle": self.adapter.status()}
        except Exception:
            return {"connected": False, "supported": True, "error": "status_unavailable"}
