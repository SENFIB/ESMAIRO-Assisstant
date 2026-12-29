#!/usr/bin/env python3
"""Emit bounded, error-focused GitHub Actions annotations for saved CI logs."""
from __future__ import annotations

from pathlib import Path
import re
import sys


# These markers occur before most Gradle/Maven/Python exception details.  Keep
# the beginning of a failure close to the annotation instead of showing only a
# stack trace at the end of a long log.
_MARKERS = re.compile(
    r"what went wrong|caused by:|could not|failed to|execution failed|"
    r"\berror\b|\bexception\b|\be:\s|\bfatal\b|\bunsupported\b",
    re.IGNORECASE,
)
_MAX_LOG_CHARS = 12000


def _excerpt(text: str) -> str:
    """Prefer the first actionable error over an undifferentiated log tail."""
    match = _MARKERS.search(text)
    if match is None:
        return text[:_MAX_LOG_CHARS]
    start = max(0, match.start() - 1200)
    end = min(len(text), start + _MAX_LOG_CHARS)
    return text[start:end]


def main() -> int:
    for filename in sys.argv[1:]:
        path = Path(filename)
        if not path.is_file():
            continue
        text = _excerpt(path.read_text(encoding="utf-8", errors="replace"))
        # GitHub workflow-command escaping: '%', CR and LF have special meaning.
        text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title={path.name}::{text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
