#!/usr/bin/env python3
"""Build the Windows ESMAIRO executable with PyInstaller.

Run on Windows after installing requirements-windows.txt.  Use --require-model
for an offline ASR build; without it the executable explicitly reports that the
speech model is unavailable.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from esmairo_core.persian_model import MODEL_ID


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-model", action="store_true")
    args = parser.parse_args()
    model = ROOT / "windows" / "model" / MODEL_ID
    if args.require_model and not (model / "am/final.mdl").is_file():
        parser.error("fetch the verified model with scripts/fetch_persian_model.py first")
    try:
        from PyInstaller.__main__ import run
    except ImportError as exc:
        parser.error(f"install requirements-windows.txt: {exc}")
    build = ROOT / "windows" / "build"
    options = [
        "--noconfirm", "--clean", "--onefile", "--windowed", "--name", "ESMAIRO",
        "--distpath", str(ROOT / "windows" / "dist"),
        "--workpath", str(build / "pyinstaller"),
        "--specpath", str(build),
        "--collect-submodules", "esmairo_core",
        "--add-data", f"{ROOT / 'esmairo_core' / 'Vosk-Persian-Model-LICENSE.txt'}{os.pathsep}esmairo_core",
    ]
    if (model / "am/final.mdl").is_file():
        options += ["--add-data", f"{model}{os.pathsep}model/{MODEL_ID}"]
    options.append(str(ROOT / "windows" / "esmairo_windows.py"))
    run(options)
    executable = ROOT / "windows" / "dist" / "ESMAIRO.exe"
    if not executable.is_file():
        raise RuntimeError(f"PyInstaller completed without expected executable: {executable}")
    print(executable)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
