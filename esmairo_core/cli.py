"""Command-line tools for enrollment, activation and offline NLU/calendar use."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import sys

from .anti_spoof import AntiSpoofingEngine
from .audio import load_wav
from .calendar_engine import CalendarEngine
from .core import AssistantCore
from .enrollment import EnrollmentService
from .nlu import PersianNLU
from .storage import LocalStore
from .wake_word import WakeWordEngine


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, indent=2)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="esmairo", description="ESMAIRO offline assistant core")
    subparsers = parser.add_subparsers(dest="command", required=True)

    enroll = subparsers.add_parser("enroll", help="enroll an owner and calibrate local models")
    enroll.add_argument("--store-dir", required=True)
    enroll.add_argument("--owner-id", required=True)
    enroll.add_argument("--owner-wav", action="append", required=True,
                        help="varied owner recording; repeat for multiple phrases")
    enroll.add_argument("--negative-wav", action="append", required=True,
                        help="different-speaker/background recording; repeat as needed")
    enroll.add_argument("--background-wav", action="append", default=[],
                        help="optional additional background recording")

    activate = subparsers.add_parser("activate", help="run the owner-only activation gate on a WAV")
    activate.add_argument("--store-dir", required=True)
    activate.add_argument("--wav", required=True)

    nlu = subparsers.add_parser("nlu", help="parse a Persian command offline")
    nlu.add_argument("text")
    nlu.add_argument("--now", help="ISO datetime for deterministic calendar parsing")

    calendar = subparsers.add_parser("calendar", help="parse a Persian date/time command")
    calendar.add_argument("text")
    calendar.add_argument("--now", help="ISO datetime")

    subparsers.add_parser("status", help="show local core status")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "enroll":
        service = EnrollmentService(LocalStore(args.store_dir))
        result = service.enroll(
            args.owner_id,
            [load_wav(path) for path in args.owner_wav],
            [load_wav(path) for path in args.negative_wav],
            [load_wav(path) for path in args.background_wav],
        )
        print(_json({"owner_id": result.profile.owner_id, "calibrated": result.profile.calibrated,
                     "quality": result.quality, "store_dir": args.store_dir}))
        return 0
    if args.command == "activate":
        loaded = EnrollmentService(LocalStore(args.store_dir)).load()
        if loaded is None:
            print(_json({"activated": False, "reason": "enrollment_not_found"}))
            return 2
        verifier, profile, spotter = loaded
        core = AssistantCore(WakeWordEngine(spotter), verifier, AntiSpoofingEngine(), profile=profile)
        result = core.activate(load_wav(args.wav))
        print(_json({"activated": result.activated, "stage": result.stage, "reason": result.reason,
                     "response": result.response, "owner_id": result.owner_id}))
        return 0 if result.activated else 2
    if args.command == "nlu":
        now = datetime.fromisoformat(args.now) if args.now else None
        command = PersianNLU().parse(args.text, now=now)
        print(_json({"intent": command.intent.value, "entities": command.entities,
                     "confidence": command.confidence, "requires_confirmation": command.requires_confirmation,
                     "clarification": command.clarification}))
        return 0
    if args.command == "calendar":
        now = datetime.fromisoformat(args.now) if args.now else None
        result = CalendarEngine().parse_datetime(args.text, now=now)
        print(_json({"value": result.value, "needs_clarification": result.needs_clarification,
                     "message": result.message}))
        return 0 if not result.needs_clarification else 2
    if args.command == "status":
        print(_json({"product": "ESMAIRO", "offline_core": True,
                     "speech_model_bundled": False,
                     "note": "Provide a local Persian ASR model and platform adapters for device deployment."}))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
