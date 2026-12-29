"""Offline model registry and integrity/license metadata."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path


class ModelError(RuntimeError):
    pass


@dataclass
class ModelSpec:
    id: str
    name: str
    path: Path
    license: str
    persian_support: bool
    size_bytes: int
    min_ram_mb: int
    sha256: str
    kind: str = "asr"

    def validate(self) -> None:
        if not self.path.exists() or not self.path.is_dir():
            raise ModelError(f"model directory not found: {self.path}")
        if not self.license or not self.persian_support and self.kind == "asr":
            raise ModelError("model license/Persian support metadata is incomplete")
        digest = hashlib.sha256()
        for file in sorted(p for p in self.path.rglob("*") if p.is_file()):
            digest.update(file.relative_to(self.path).as_posix().encode("utf-8"))
            digest.update(file.read_bytes())
        if digest.hexdigest() != self.sha256:
            raise ModelError("model checksum mismatch")


class OfflineModelManager:
    def __init__(self):
        self.models: dict[str, ModelSpec] = {}
        self.active: dict[str, str] = {}

    def register(self, spec: ModelSpec, validate: bool = True) -> None:
        if validate:
            spec.validate()
        self.models[spec.id] = spec

    def activate(self, model_id: str, kind: str = "asr") -> None:
        spec = self.models.get(model_id)
        if spec is None:
            raise ModelError("unknown model")
        if spec.kind != kind:
            raise ModelError("model kind mismatch")
        spec.validate()
        self.active[kind] = model_id

    def status(self) -> list[dict]:
        return [{"id": spec.id, "kind": spec.kind, "license": spec.license,
                 "persian": spec.persian_support, "size_bytes": spec.size_bytes,
                 "min_ram_mb": spec.min_ram_mb, "active": self.active.get(spec.kind) == spec.id}
                for spec in self.models.values()]
