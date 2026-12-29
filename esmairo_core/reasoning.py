"""Deterministic offline reasoning/planning boundary.

An online AI reasoner can implement the same protocol later, but no network
call is hidden in this core. The offline implementation validates parsed
commands and produces an explicit plan; it does not claim neural AI inference.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .nlu import Command, Intent


@dataclass
class ReasoningResult:
    command: Command
    plan: list[str]
    requires_clarification: bool
    requires_confirmation: bool


class ReasoningEngine(Protocol):
    def reason(self, command: Command, context: dict) -> ReasoningResult: ...


class OfflineReasoningEngine:
    def reason(self, command: Command, context: dict) -> ReasoningResult:
        if command.clarification:
            return ReasoningResult(command, [], True, command.requires_confirmation)
        plan = [command.intent.value]
        if command.intent == Intent.OPEN_APP:
            plan.append("resolve:" + str(command.entities.get("app")))
        elif command.intent in (Intent.SEND_EMAIL, Intent.DELETE_EMAIL, Intent.PUBLISH_POST):
            plan.extend(["verify-owner-session", "request-confirmation"])
        return ReasoningResult(command, plan, False, command.requires_confirmation)
