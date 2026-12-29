"""Encrypted local persistence for profiles and personal context.

Raw microphone recordings are not written by this module.  Sensitive JSON is
encrypted with AES-GCM; the key is a separate user-only file.  Deployments should
store that key in the OS keychain where available and protect backups.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import tempfile
from typing import Any

from Crypto.Cipher import AES

from .speaker import VoiceProfile


class LocalStore:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.directory.chmod(0o700)
        except OSError:
            pass
        self.key_path = self.directory / "local.key"
        self._key = self._load_or_create_key()

    def _load_or_create_key(self) -> bytes:
        if self.key_path.exists():
            key = self.key_path.read_bytes()
            if len(key) != 32:
                raise ValueError("invalid local key length")
            try:
                self.key_path.chmod(0o600)
            except OSError:
                pass
            return key
        key = secrets.token_bytes(32)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        descriptor = os.open(self.key_path, flags, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key)
        try:
            self.key_path.chmod(0o600)
        except OSError:
            pass
        return key

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            try:
                path.chmod(0o600)
            except OSError:
                pass
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _encrypt(self, value: dict) -> bytes:
        plaintext = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        nonce = secrets.token_bytes(12)
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce)
        cipher.update(b"esmairo-local-v1")
        ciphertext, tag = cipher.encrypt_and_digest(plaintext)
        envelope = {"version": 1, "nonce": nonce.hex(), "tag": tag.hex(),
                    "ciphertext": ciphertext.hex()}
        return json.dumps(envelope).encode("ascii")

    def _decrypt(self, envelope: dict) -> dict:
        if envelope.get("version") != 1:
            raise ValueError("unsupported local store version")
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=bytes.fromhex(envelope["nonce"]))
        cipher.update(b"esmairo-local-v1")
        plaintext = cipher.decrypt_and_verify(bytes.fromhex(envelope["ciphertext"]),
                                               bytes.fromhex(envelope["tag"]))
        return json.loads(plaintext.decode("utf-8"))

    def read(self, name: str, default: dict | None = None) -> dict:
        path = self.directory / f"{name}.json"
        if not path.exists():
            return dict(default or {})
        return self._decrypt(json.loads(path.read_text(encoding="utf-8")))

    def write(self, name: str, value: dict) -> None:
        self._atomic_write(self.directory / f"{name}.json", self._encrypt(value))


class ProfileRepository:
    """Store numerical voice profiles, never raw enrollment audio."""

    def __init__(self, store: LocalStore):
        self.store = store

    def _data(self) -> dict:
        return self.store.read("voice_profiles", {"profiles": {}})

    def save(self, profile: VoiceProfile) -> None:
        data = self._data()
        data.setdefault("profiles", {})[profile.owner_id] = profile.to_dict()
        self.store.write("voice_profiles", data)

    def get(self, owner_id: str) -> VoiceProfile | None:
        value = self._data().get("profiles", {}).get(owner_id)
        return VoiceProfile.from_dict(value) if value else None

    def list(self) -> list[VoiceProfile]:
        return [VoiceProfile.from_dict(value)
                for value in self._data().get("profiles", {}).values()]

    def delete(self, owner_id: str) -> bool:
        data = self._data()
        profiles = data.get("profiles", {})
        if owner_id not in profiles:
            return False
        del profiles[owner_id]
        self.store.write("voice_profiles", data)
        return True


class SpeakerModelRepository:
    def __init__(self, store: LocalStore):
        self.store = store

    def save(self, verifier) -> None:
        self.store.write("speaker_model", verifier.to_dict())

    def load(self):
        from .speaker import SpeakerVerifier
        value = self.store.read("speaker_model", None)
        if not value:
            return None
        return SpeakerVerifier.from_dict(value)


class WakeReferenceRepository:
    def __init__(self, store: LocalStore):
        self.store = store

    def save(self, spotter) -> None:
        self.store.write("wake_references", spotter.to_dict())

    def load(self):
        from .wake_word import KeywordSpotter
        value = self.store.read("wake_references", None)
        if not value:
            return None
        return KeywordSpotter.from_dict(value)


class PersonalContextEngine:
    """Owner-consented, encrypted personal context with export/delete support."""

    ALLOWED_KEYS = {
        "owner_name", "voice_preferences", "favorite_apps", "assistant_settings",
        "connected_accounts", "custom_commands", "device_settings",
    }

    def __init__(self, store: LocalStore, owner_consent: bool = False):
        self.store = store
        self.owner_consent = owner_consent

    def _require_consent(self) -> None:
        if not self.owner_consent:
            raise PermissionError("personal context collection requires owner consent")

    def set(self, key: str, value: Any) -> None:
        self._require_consent()
        if key not in self.ALLOWED_KEYS:
            raise KeyError("unsupported personal context key")
        data = self.store.read("personal_context", {"values": {}})
        data.setdefault("values", {})[key] = value
        self.store.write("personal_context", data)

    def get(self, key: str, default=None):
        self._require_consent()
        if key not in self.ALLOWED_KEYS:
            raise KeyError("unsupported personal context key")
        return self.store.read("personal_context", {"values": {}}).get("values", {}).get(key, default)

    def all(self) -> dict:
        self._require_consent()
        return dict(self.store.read("personal_context", {"values": {}}).get("values", {}))

    def delete(self, key: str) -> bool:
        self._require_consent()
        data = self.store.read("personal_context", {"values": {}})
        values = data.get("values", {})
        if key not in values:
            return False
        del values[key]
        self.store.write("personal_context", data)
        return True

    def export(self) -> dict:
        self._require_consent()
        return self.all()

    def clear(self) -> None:
        self._require_consent()
        self.store.write("personal_context", {"values": {}})
