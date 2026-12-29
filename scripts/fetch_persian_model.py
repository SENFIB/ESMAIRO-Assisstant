#!/usr/bin/env python3
"""Fetch and verify the Persian Vosk model used by desktop/Android builds."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from esmairo_core.persian_model import (
    LICENSE_SHA256,
    MODEL_ID,
    ensure_persian_model,
    validate_model_license,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path,
                        default=Path("android/app/src/main/assets/models") / MODEL_ID)
    parser.add_argument("--source", choices=("auto", "official", "archive", "force"),
                        default="auto")
    args = parser.parse_args()
    validate_model_license()
    destination = ensure_persian_model(args.destination, source=args.source)
    print(json.dumps({
        "model": MODEL_ID,
        "path": str(destination),
        "sha256_license": LICENSE_SHA256,
        "files_verified": True,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
