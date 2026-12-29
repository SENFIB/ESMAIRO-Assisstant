"""Security Center: OS authentication, permissions and audit events.

Voice verification is an input signal for the assistant, never a replacement
for Android/Windows PIN, biometric, or other official authentication.  PINs are
stored only as salted PBKDF2 hashes and verification is rate-limited.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
import secrets
import time
from typing import Callable, Protocol


class DeviceLockAdapter(Protocol):
    def lock(self) -> None: ...


class BiometricAdapter(Protocol):
    def authenticate(self) -> bool: ...


@dataclass
class AuditEvent:
    timestamp: str
    action: str
    outcome: str
    details: dict = field(default_factory=dict)


class SecurityCenter:
    def __init__(self, lock_adapter: DeviceLockAdapter | None = None,
                 biometric_adapter: BiometricAdapter | None = None,
                 max_attempts: int = 5, lockout_seconds: float = 30.0, store=None):
        self.lock_adapter = lock_adapter
        self.biometric_adapter = biometric_adapter
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self.store = store
        self._pin_salt: bytes | None = None
        self._pin_hash: bytes | None = None
        if store is not None:
            saved = store.read("security", {})
            if saved.get("pin_salt") and saved.get("pin_hash"):
                self._pin_salt = bytes.fromhex(saved["pin_salt"])
                self._pin_hash = bytes.fromhex(saved["pin_hash"])
        self._attempts = 0
        self._locked_until = 0.0
        self.permissions: dict[str, bool] = {}
        self.audit_log: list[AuditEvent] = []

    @staticmethod
    def _hash_pin(pin: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, 240_000)

    def set_pin(self, pin: str, owner_authenticated: bool = True) -> None:
        if not owner_authenticated:
            raise PermissionError("owner authentication is required to set a PIN")
        if not pin.isdigit() or not 4 <= len(pin) <= 12:
            raise ValueError("PIN must contain 4 to 12 digits")
        self._pin_salt = secrets.token_bytes(16)
        self._pin_hash = self._hash_pin(pin, self._pin_salt)
        if self.store is not None:
            self.store.write("security", {"pin_salt": self._pin_salt.hex(),
                                           "pin_hash": self._pin_hash.hex()})
        self._attempts = 0
        self._locked_until = 0.0
        self.record("set_pin", "success")

    def verify_pin(self, pin: str) -> bool:
        if time.monotonic() < self._locked_until:
            self.record("verify_pin", "rate_limited")
            return False
        if self._pin_salt is None or self._pin_hash is None:
            self.record("verify_pin", "not_configured")
            return False
        candidate = self._hash_pin(pin, self._pin_salt)
        valid = hmac.compare_digest(candidate, self._pin_hash)
        if valid:
            self._attempts = 0
            self.record("verify_pin", "success")
            return True
        self._attempts += 1
        if self._attempts >= self.max_attempts:
            self._locked_until = time.monotonic() + self.lockout_seconds
            self._attempts = 0
            self.record("verify_pin", "locked")
        else:
            self.record("verify_pin", "failed")
        return False

    def authenticate_biometric(self) -> bool:
        if self.biometric_adapter is None:
            self.record("biometric", "unsupported")
            return False
        try:
            valid = bool(self.biometric_adapter.authenticate())
        except Exception:
            valid = False
        self.record("biometric", "success" if valid else "failed")
        return valid

    def authenticate_owner(self, pin: str | None = None, use_biometric: bool = False) -> bool:
        # Deliberately no voice-only branch here.
        if use_biometric:
            return self.authenticate_biometric()
        if pin is not None:
            return self.verify_pin(pin)
        return False

    def grant_permission(self, name: str, owner_authenticated: bool = True) -> None:
        if not owner_authenticated:
            raise PermissionError("owner authentication is required")
        self.permissions[name] = True
        self.record("grant_permission", "success", {"permission": name})

    def revoke_permission(self, name: str) -> None:
        self.permissions[name] = False
        self.record("revoke_permission", "success", {"permission": name})

    def has_permission(self, name: str) -> bool:
        return bool(self.permissions.get(name, False))

    def lock_device(self) -> bool:
        if self.lock_adapter is None:
            self.record("lock_device", "unsupported")
            return False
        try:
            self.lock_adapter.lock()
        except Exception as exc:
            self.record("lock_device", "failed", {"error": type(exc).__name__})
            return False
        self.record("lock_device", "success")
        return True

    def record(self, action: str, outcome: str, details: dict | None = None) -> None:
        # Allow only non-sensitive diagnostic fields. In particular, never
        # persist PINs, audio, message bodies, tokens, or confirmation codes.
        allowed = {"permission", "error", "reason", "attempts"}
        safe_details = {key: value for key, value in (details or {}).items() if key in allowed}
        self.audit_log.append(AuditEvent(datetime.now(timezone.utc).isoformat(), action, outcome,
                                         safe_details))
