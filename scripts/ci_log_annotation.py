#!/usr/bin/env python3
"""Emit bounded GitHub Actions error annotations for saved CI logs."""
from __future__ import annotations

from pathlib import Path
import sys


def main() -> int:
    for filename in sys.argv[1:]:
        path = Path(filename)
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")[-16000:]
        # GitHub workflow-command escaping: '%', CR and LF have special meaning.
        text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title={path.name}::{text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
