"""Shared, non-sensitive serialization helpers for desktop/mobile front ends."""
from __future__ import annotations

import numpy as np

from .audio import AudioClip


def pcm_to_clip(pcm, sample_rate: int) -> AudioClip:
    raw = bytes(pcm)
    if len(raw) % 2:
        raise ValueError("PCM input must contain 16-bit samples")
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return AudioClip(samples, int(sample_rate))


def safe_step(step) -> dict:
    """Return UI-safe execution state, excluding raw account/message results."""
    command = step.command
    return {
        "intent": command.intent.value,
        "status": step.status.value,
        "requires_confirmation": command.requires_confirmation,
        "clarification": command.clarification,
        "message": getattr(step, "message", None),
        "error": step.error,
    }


def activation_dict(result) -> dict:
    run = result.run
    return {
        "activated": result.activated,
        "stage": result.stage,
        "reason": result.reason,
        "message": getattr(result, "message", None) or (run.message if run is not None else None),
        "session_id": result.session_id,
        "error": result.error,
        "steps": [safe_step(step) for step in run.steps] if run is not None else [],
    }


def command_dict(run, session_id: str) -> dict:
    return {"activated": True, "stage": "command", "reason": "owner_session_verified",
            "message": run.message, "session_id": session_id, "error": None,
            "steps": [safe_step(step) for step in run.steps]}
