#!/usr/bin/env python3
"""Fetch the small, pinned Persian WAV fixture without committing audio data."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import tempfile
import urllib.request
import zipfile

from esmairo_core.persian_model import ARCHIVE_SHA256, ARCHIVE_URL, MODEL_ID, sha256_file


WAV_SHA256 = "4a656d803a1e07eb3707365433dccdac7cf2f055d0e0aeae2084d4f6dd255bc3"
TEXT_SHA256 = "699ff8d73748f63eea0f173e62d01b1b3db1211f59d8fe4a6f4a69f393115e0d"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=Path(".artifacts/asr-fixture"))
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(suffix=".zip")
    os.close(descriptor)
    try:
        with urllib.request.urlopen(ARCHIVE_URL, timeout=120) as response, open(temporary, "wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
        archive = Path(temporary)
        if sha256_file(archive) != ARCHIVE_SHA256:
            raise RuntimeError("fixture source archive checksum mismatch")
        expected = {
            "test.wav": WAV_SHA256,
            "test.txt": TEXT_SHA256,
        }
        with zipfile.ZipFile(archive) as bundle:
            for name, digest in expected.items():
                suffix = f"{MODEL_ID}/test/{name}"
                matches = [item for item in bundle.namelist()
                           if PurePosixPath(item).as_posix().endswith(suffix)]
                if len(matches) != 1:
                    raise RuntimeError(f"expected one fixture {name}, found {len(matches)}")
                data = bundle.read(matches[0])
                if hashlib.sha256(data).hexdigest() != digest:
                    raise RuntimeError(f"fixture checksum mismatch: {name}")
                (args.destination / name).write_bytes(data)
        print(f"verified Persian ASR fixture: {args.destination}")
        return 0
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


if __name__ == "__main__":
    raise SystemExit(main())
