"""Managed, checksum-verified Persian Vosk model installation.

The model is not stored in Git.  The official Apache-2.0 model is downloaded
only when explicitly requested, verified against its published SHA-256, and
extracted with path-traversal protection.  A pinned source archive is supported
as a fallback for restricted build environments; its individual model files are
also checked against a manifest.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import tempfile
import urllib.request
import zipfile


MODEL_ID = "vosk-model-small-fa-0.42"
MODEL_LICENSE = "Apache-2.0"
LICENSE_FILENAME = "Vosk-Persian-Model-LICENSE.txt"
LICENSE_SHA256 = "c95bae1d1ce0235ecccd3560b772ec1efb97f348a79f0fbe0a634f0c2ccefe2c"
OFFICIAL_URL = (
    "https://github.com/parniaa/sayscript-voices/releases/download/fa-0.42/"
    "vosk-model-small-fa-0.42.zip"
)
OFFICIAL_SHA256 = "977cb5faa538f3a835ccfd35f5f6d8284b5c450b89c700b9bd4736b66536ad46"
# Pinned source archive used only when the release-asset host is unavailable.
ARCHIVE_COMMIT = "188bdf502aab87852c89c1cff9eb4c82c1dd4234"
ARCHIVE_URL = f"https://codeload.github.com/omid3098/Parspeak/zip/{ARCHIVE_COMMIT}"
# codeload ZIP metadata differs between a branch and a commit archive even when
# the extracted files are identical.  This is the hash of the pinned commit ZIP.
ARCHIVE_SHA256 = "25885c76be6da4e869fde5d6acf24c33115af8663619e59947201cb6e59d994d"
BRANCH_ARCHIVE_SHA256 = "1ef2f1dde09169eaa178bc642fb74888b70b429c60ba64b14e3eb21985de60eb"

# SHA-256 for every required file in the official small Persian model.  This
# catches incomplete extraction and silent model substitution even when a
# mirror is used.  The test fixture is deliberately not part of the model.
MODEL_FILE_SHA256 = {
    "README": "1f51538baada60b1c7251606e9a585763feb492a60b0b6451452a2e2bb437a7e",
    "am/final.mdl": "c58139052502c0d25d4d0776b0af0803b45f238a9a9473de9e7e93ce3e7024ee",
    "conf/mfcc.conf": "cdb0d516e5b8886092f1d840c628107703a65b571dc3b16b888a9a3978958b96",
    "conf/model.conf": "dd7178da0e99fdbe489816c1e9702c3daa28e02accacc2993e0becb7af33b80c",
    "graph/Gr.fst": "16ab80deb396ad47fd336de13172907b0a49ee6eac55448e991852cf33a42ff5",
    "graph/HCLr.fst": "c71ac432f72e441dd347bd8a60eab5ccf7c7ac5b450820786b7c0782ed93266d",
    "graph/disambig_tid.int": "2da87a4d60dfea8bef8753bd65630715afa27957f62b6d906d594f77fffd7847",
    "graph/phones/word_boundary.int": "c5fd3a8dab9153b230bce38e6f74bf5a3f267f12d3d6d851c02baba6e7e2fe21",
    "ivector/final.dubm": "f19193771899d47c87468be766e01c26e2f19032cc66232200e3ad8c4b58a5c7",
    "ivector/final.ie": "7aed9910c08888528f0082edd7c075753f396b47a50d24dea240379821beba34",
    "ivector/final.ie.id": "9c1d71c94fcf6a087e5388b55c7a969dc237f0d9bbb4c1344e51c9772a3fc36c",
    "ivector/final.mat": "40ef340c0379c934b66a328452c8265323ea76055fadaff2dd13f411068d82e4",
    "ivector/global_cmvn.stats": "583069988ab98ab0a21b74a62e09202c382335276489bf81216563e416b572e0",
    "ivector/online_cmvn.conf": "a2f3571754b64297cb7efb2e7ca3df61995c5a45fcbb97188f90613552bb2dfe",
    "ivector/splice.conf": "9f0c5f7c82d18eaf25d8bce470efa9f7741f88411fe428774bc0a9bb69a24756",
}


class ModelInstallError(RuntimeError):
    pass


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_model_license() -> None:
    license_path = Path(__file__).with_name(LICENSE_FILENAME)
    if not license_path.is_file() or sha256_file(license_path) != LICENSE_SHA256:
        raise ModelInstallError("the verified Apache-2.0 model license is missing or corrupted")


def validate_model_directory(path: str | Path) -> None:
    validate_model_license()
    root = Path(path)
    if not root.is_dir():
        raise ModelInstallError(f"model directory does not exist: {root}")
    for relative, expected in MODEL_FILE_SHA256.items():
        file = root / relative
        if not file.is_file():
            raise ModelInstallError(f"model file is missing: {relative}")
        actual = sha256_file(file)
        if actual != expected:
            raise ModelInstallError(f"model checksum mismatch for {relative}: {actual}")


def _safe_member(name: str) -> PurePosixPath | None:
    # Reject separators/drives that have different meanings on Windows as well
    # as POSIX; a zip entry must never escape the staging directory.
    if "\\" in name or ":" in name:
        return None
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        return None
    # Both the official zip and the pinned source archive nest the model under
    # a directory.  Only files below that model directory are eligible.
    parts = list(path.parts)
    try:
        index = parts.index(MODEL_ID)
    except ValueError:
        return None
    relative = PurePosixPath(*parts[index + 1:])
    if not relative.parts or relative.is_absolute() or ".." in relative.parts:
        return None
    return relative


def _extract_verified(archive: Path, destination: Path, expected_archive_sha: str,
                      replace: bool = False) -> None:
    if sha256_file(archive) != expected_archive_sha:
        raise ModelInstallError("downloaded model archive checksum mismatch")
    staging = Path(tempfile.mkdtemp(prefix=destination.name + ".tmp-", dir=str(destination.parent)))
    try:
        with zipfile.ZipFile(archive) as bundle:
            for info in bundle.infolist():
                if info.is_dir():
                    continue
                relative = _safe_member(info.filename)
                if relative is None or relative.as_posix() not in MODEL_FILE_SHA256:
                    continue
                target = staging / relative
                if not target.resolve().is_relative_to(staging.resolve()):
                    raise ModelInstallError(f"unsafe model archive member: {info.filename}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, open(target, "wb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
        validate_model_directory(staging)
        if destination.exists():
            if not replace:
                raise ModelInstallError(f"refusing to overwrite existing model directory: {destination}")
            backup = destination.with_name(destination.name + ".previous")
            if backup.exists():
                import shutil
                shutil.rmtree(backup, ignore_errors=True)
            destination.replace(backup)
            try:
                staging.replace(destination)
            except Exception:
                backup.replace(destination)
                raise
            import shutil
            shutil.rmtree(backup, ignore_errors=True)
        else:
            staging.replace(destination)
    finally:
        if staging.exists():
            import shutil
            shutil.rmtree(staging, ignore_errors=True)


def ensure_persian_model(destination: str | Path, source: str = "auto",
                         opener=urllib.request.urlopen) -> Path:
    """Install and validate the model, returning its directory.

    ``source`` may be ``official``, ``archive``, or ``auto``.  No network request
    is made when an already valid model directory is present.
    """
    destination = Path(destination)
    replace = source == "force"
    if not replace:
        try:
            validate_model_directory(destination)
            return destination
        except ModelInstallError:
            if destination.exists():
                # A partial/corrupt installation is never silently reused.  The
                # caller must explicitly request force after inspection.
                raise
    destination.parent.mkdir(parents=True, exist_ok=True)
    sources = {"official": [(OFFICIAL_URL, OFFICIAL_SHA256)],
               "archive": [(ARCHIVE_URL, ARCHIVE_SHA256)]}
    if source == "auto":
        sources["auto"] = sources["official"] + sources["archive"]
    if source not in sources and source != "force":
        raise ValueError("source must be official, archive, auto, or force")
    if source == "force":
        sources = {"force": sources["official"] + sources["archive"]}
    errors = []
    for url, expected in sources[source]:
        descriptor, temporary = tempfile.mkstemp(prefix="esmairo-model-", suffix=".zip",
                                                  dir=str(destination.parent))
        os.close(descriptor)
        try:
            with opener(url, timeout=120) as response, open(temporary, "wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
            _extract_verified(Path(temporary), destination, expected, replace=replace)
            return destination
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    raise ModelInstallError("could not install a verified Persian model; " + " | ".join(errors))
