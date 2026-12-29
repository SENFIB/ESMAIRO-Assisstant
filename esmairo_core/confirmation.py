"""Helpers for binding confirmation capabilities to exact actions/payloads."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def payload_digest(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def bind_action(action_id: str, payload: Any = None) -> str:
    if payload is None:
        return action_id
    return action_id + ":" + payload_digest(payload)
