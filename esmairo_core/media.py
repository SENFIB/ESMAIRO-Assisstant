"""Offline media-control engine behind a platform media backend."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class MediaBackend(Protocol):
    def play(self) -> None: ...
    def pause(self) -> None: ...
    def next(self) -> None: ...
    def previous(self) -> None: ...
    def seek(self, seconds: float) -> None: ...
    def set_volume(self, volume: float) -> None: ...
    def get_state(self) -> dict: ...


@dataclass
class MediaState:
    active: bool = False
    playing: bool = False
    position_seconds: float = 0.0
    volume: float = 0.5
    title: str | None = None


class MediaEngine:
    def __init__(self, backend: MediaBackend):
        self.backend = backend

    def _state(self) -> MediaState:
        value = self.backend.get_state()
        return MediaState(**{key: value[key] for key in MediaState.__dataclass_fields__ if key in value})

    def play(self) -> MediaState:
        self.backend.play()
        return self._state()

    def pause(self) -> MediaState:
        self.backend.pause()
        return self._state()

    def next(self) -> MediaState:
        self.backend.next()
        return self._state()

    def previous(self) -> MediaState:
        self.backend.previous()
        return self._state()

    def seek(self, seconds: float, direction: str = "forward") -> MediaState:
        if seconds < 0:
            raise ValueError("seek distance cannot be negative")
        if direction not in ("forward", "backward"):
            raise ValueError("direction must be forward or backward")
        state = self._state()
        target = state.position_seconds + (seconds if direction == "forward" else -seconds)
        self.backend.seek(max(0.0, target))
        return self._state()

    def set_volume(self, volume: float) -> MediaState:
        if not 0.0 <= volume <= 1.0:
            raise ValueError("volume must be between 0 and 1")
        self.backend.set_volume(volume)
        return self._state()

    def state(self) -> MediaState:
        return self._state()
