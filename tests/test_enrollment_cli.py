from __future__ import annotations

from esmairo_core.cli import main
from esmairo_core.enrollment import EnrollmentService
from esmairo_core.storage import LocalStore

from conftest import synthetic_speaker


def test_enrollment_service_persists_numerical_models(tmp_path):
    owner = synthetic_speaker(130, 0.0, 1.2)
    owner_varied = synthetic_speaker(130, 0.2, 1.3)
    negative = synthetic_speaker(260, 0.4, 1.2)
    negative_varied = synthetic_speaker(260, 0.7, 1.3)
    service = EnrollmentService(LocalStore(tmp_path / "state"))
    result = service.enroll("owner", [owner, owner_varied], [negative, negative_varied])
    assert result.profile.calibrated
    loaded = EnrollmentService(LocalStore(tmp_path / "state")).load()
    assert loaded is not None
    verifier, profile, spotter = loaded
    assert verifier.verify(owner, profile).accepted
    assert spotter.detect(owner) is not None
    raw_files = list((tmp_path / "state").glob("*.json"))
    assert raw_files
    assert all("samples" not in path.read_text() for path in raw_files)


def test_cli_nlu_and_status(capsys):
    assert main(["nlu", "تلگرام رو باز کن"]) == 0
    output = capsys.readouterr().out
    assert "open_app" in output
    assert main(["status"]) == 0
    assert "offline_core" in capsys.readouterr().out
