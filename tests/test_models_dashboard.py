from __future__ import annotations

import hashlib

import pytest

from esmairo_core.dashboard import DashboardModel
from esmairo_core.models import ModelError, ModelSpec, OfflineModelManager
from esmairo_core.speech import SpeechRecognitionError, VoskPersianRecognizer


def test_offline_model_registry_checksum_and_dashboard(tmp_path):
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    (model_dir / "model.bin").write_bytes(b"test-model")
    digest = hashlib.sha256()
    for file in sorted(p for p in model_dir.rglob("*") if p.is_file()):
        digest.update(file.relative_to(model_dir).as_posix().encode())
        digest.update(file.read_bytes())
    spec = ModelSpec("local-fa", "Local Persian", model_dir, "MIT", True,
                     (model_dir / "model.bin").stat().st_size, 512, digest.hexdigest())
    manager = OfflineModelManager()
    manager.register(spec)
    manager.activate("local-fa")
    assert manager.status()[0]["active"]
    snapshot = DashboardModel(model_manager=manager).snapshot()
    assert snapshot.offline_models[0]["id"] == "local-fa"
    assert not snapshot.microphone_active
    (model_dir / "model.bin").write_bytes(b"tampered")
    with pytest.raises(ModelError):
        manager.activate("local-fa")


def test_missing_asr_model_fails_explicitly(tmp_path):
    with pytest.raises(SpeechRecognitionError):
        VoskPersianRecognizer(tmp_path / "missing-model")
