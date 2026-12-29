"""Application automation adapters for Windows and Android.

The adapters use platform APIs/tools directly and validate every target.  They
never use a shell with untrusted command text.  Accessibility-based interaction
requires explicit user consent and is not simulated by these adapters.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import shutil
import subprocess
from typing import Protocol, Sequence


class AutomationError(RuntimeError):
    pass


class ApplicationAdapter(Protocol):
    def open_app(self, target: str) -> None: ...
    def set_volume(self, volume: float) -> None: ...
    def lock_device(self) -> None: ...
    def state(self) -> dict: ...


@dataclass(frozen=True)
class AppDescriptor:
    id: str
    name: str
    target: str
    aliases: tuple[str, ...] = ()
    permission: str | None = None


class WindowsAutomationAdapter:
    """Windows adapter using allow-listed executables and PowerShell COM APIs."""

    def __init__(self, allowed_executables: Sequence[str] | None = None,
                 runner=subprocess):
        self.allowed_executables = {Path(item).name.lower() for item in (allowed_executables or [])}
        self.runner = runner

    def _executable(self, target: str) -> str:
        # Targets are executable names or explicit paths supplied by the app
        # registry, never raw voice text.
        name = Path(target).name.lower()
        if self.allowed_executables and name not in self.allowed_executables:
            raise AutomationError(f"executable is not allow-listed: {name}")
        resolved = shutil.which(target)
        if not resolved:
            raise AutomationError(f"executable not found: {target}")
        return resolved

    def open_app(self, target: str) -> None:
        executable = self._executable(target)
        try:
            self.runner.Popen([executable], shell=False,
                              stdout=self.runner.DEVNULL, stderr=self.runner.DEVNULL)
        except (OSError, subprocess.SubprocessError) as exc:
            raise AutomationError(f"could not open application: {type(exc).__name__}") from exc

    def set_volume(self, volume: float) -> None:
        volume = max(0.0, min(1.0, float(volume)))
        # Microsoft.VisualBasic's Audio module is available on supported
        # Windows desktop installations. The numeric value is formatted, not
        # interpolated from untrusted text.
        script = (
            "[void][Reflection.Assembly]::LoadWithPartialName('Microsoft.VisualBasic');"
            f"[Microsoft.VisualBasic.Audio]::SetVolume([single]{volume:.6f})"
        )
        result = self.runner.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                 capture_output=True, text=True, timeout=15, check=False)
        if result.returncode != 0:
            raise AutomationError("Windows volume control failed")

    def lock_device(self) -> None:
        result = self.runner.run(["rundll32.exe", "user32.dll,LockWorkStation"],
                                 capture_output=True, timeout=15, check=False)
        if result.returncode != 0:
            raise AutomationError("Windows lock command failed")

    def state(self) -> dict:
        return {"platform": "windows", "automation": "native_process_and_com"}


class AndroidAutomationAdapter:
    """ADB-based Android adapter for development and device-owner tooling.

    On a production Android app, replace this with local Intent/Accessibility
    APIs. ADB is not a substitute for Play Store accessibility permission.
    """

    def __init__(self, device_serial: str | None = None, runner=subprocess,
                 allowed_packages: Sequence[str] | None = None):
        self.device_serial = device_serial
        self.runner = runner
        self.allowed_packages = set(allowed_packages or [])

    def _adb(self, *args: str) -> subprocess.CompletedProcess:
        command = ["adb"]
        if self.device_serial:
            command += ["-s", self.device_serial]
        command += list(args)
        return self.runner.run(command, capture_output=True, text=True, timeout=20, check=False)

    @staticmethod
    def _package(target: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", target):
            raise AutomationError("Android target must be a valid package name")
        return target

    def open_app(self, target: str) -> None:
        package = self._package(target)
        if self.allowed_packages and package not in self.allowed_packages:
            raise AutomationError("Android package is not allow-listed")
        result = self._adb("shell", "monkey", "-p", package,
                           "-c", "android.intent.category.LAUNCHER", "1")
        if result.returncode != 0:
            raise AutomationError("Android could not launch package")

    def set_volume(self, volume: float) -> None:
        # Android media volume is an integer 0..15 on many releases. Clamp and
        # use the platform media command rather than arbitrary shell input.
        value = max(0, min(15, round(float(volume) * 15)))
        result = self._adb("shell", "cmd", "media", "volume", "--show", "--stream", "music",
                           "--set", str(value))
        if result.returncode != 0:
            raise AutomationError("Android volume command failed")

    def lock_device(self) -> None:
        # Power key events do not prove a secure lock and are intentionally not
        # presented as a lock implementation. Device-owner API is required.
        raise AutomationError("secure Android lock requires the device-owner/official API")

    def state(self) -> dict:
        return {"platform": "android", "automation": "adb", "device": self.device_serial}


class ApplicationAutomationEngine:
    def __init__(self, adapter: ApplicationAdapter):
        self.adapter = adapter
        self.apps: dict[str, AppDescriptor] = {}

    def register(self, descriptor: AppDescriptor) -> None:
        self.apps[descriptor.id] = descriptor

    def open(self, app_id: str, permissions: set[str] | None = None) -> dict:
        descriptor = self.apps.get(app_id)
        if descriptor is None:
            raise AutomationError(f"unknown application: {app_id}")
        if descriptor.permission and (permissions is None or descriptor.permission not in permissions):
            raise PermissionError(f"permission required: {descriptor.permission}")
        self.adapter.open_app(descriptor.target)
        return {"app": app_id, "status": "opened", "target": descriptor.target}

    def set_volume(self, volume: float, permissions: set[str] | None = None) -> dict:
        if permissions is not None and "media.control" not in permissions:
            raise PermissionError("permission required: media.control")
        self.adapter.set_volume(volume)
        return {"status": "volume_set", "volume": max(0.0, min(1.0, volume))}

    def lock(self, permissions: set[str] | None = None) -> dict:
        if permissions is not None and "device.lock" not in permissions:
            raise PermissionError("permission required: device.lock")
        self.adapter.lock_device()
        return {"status": "locked"}
