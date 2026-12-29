"""Offline rule-based Persian NLU for ESMAIRO commands.

This module implements deterministic intent recognition and entity extraction;
it does not pretend to be a large neural language model.  Commands that need
more information produce a clarification instead of an executable action.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Any, Iterable

from .calendar_engine import CalendarEngine, DateTimeParse
from .text import normalize_persian, parse_number_phrase


class Intent(str, Enum):
    OPEN_APP = "open_app"
    REOPEN_LAST_APP = "reopen_last_app"
    FOLLOW_PAGE = "follow_page"
    START_VEHICLE = "start_vehicle"
    SWITCH_ACCOUNT = "switch_account"
    SHOW_EMAIL = "show_email"
    SEARCH_EMAIL = "search_email"
    READ_EMAIL = "read_email"
    DELETE_EMAIL = "delete_email"
    DRAFT_EMAIL = "draft_email"
    SEND_EMAIL = "send_email"
    COMPOSE_MESSAGE = "compose_message"
    PUBLISH_POST = "publish_post"
    MEDIA_PLAY = "media_play"
    MEDIA_PAUSE = "media_pause"
    MEDIA_NEXT = "media_next"
    MEDIA_PREVIOUS = "media_previous"
    MEDIA_SEEK = "media_seek"
    VOLUME_UP = "volume_up"
    VOLUME_DOWN = "volume_down"
    SET_ALARM = "set_alarm"
    REMINDER = "reminder"
    LOCK_DEVICE = "lock_device"
    SHOW_STATUS = "show_status"
    SHOW_DATE = "show_date"
    UNKNOWN = "unknown"


@dataclass
class Command:
    intent: Intent
    text: str
    entities: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    requires_confirmation: bool = False
    clarification: str | None = None
    raw_intent: str | None = None

    @property
    def executable(self) -> bool:
        return self.intent != Intent.UNKNOWN and self.clarification is None


APP_ALIASES: dict[str, tuple[str, ...]] = {
    "telegram": ("تلگرام", "telegram"),
    "instagram": ("اینستاگرام", "instagram"),
    "youtube": ("یوتیوب", "youtube", "یوتیوب"),
    "linkedin": ("لینکدین", "linkedin"),
    "whatsapp": ("واتساپ", "whatsapp"),
    "gmail": ("جیمیل", "جی میل", "gmail", "ایمیل"),
    "music": ("موزیک", "موسیقی", "آهنگ", "music"),
    "video": ("ویدیو", "ویدئو", "فیلم", "video"),
    "vpn": ("vpn", "وی پی ان", "وی‌پی‌ان"),
    "chrome": ("کروم", "chrome"),
    "files": ("فایل ها", "فایل‌ها", "مدیر فایل", "files"),
}

# Longest aliases first prevents "ایمیل" from hiding a more specific phrase.
_ALIAS_LIST = sorted(
    ((alias, app) for app, aliases in APP_ALIASES.items() for alias in aliases),
    key=lambda item: len(item[0]), reverse=True,
)


def extract_app(text: str) -> str | None:
    normalized = normalize_persian(text)
    for alias, app in _ALIAS_LIST:
        if re.search(r"(?<!\w)" + re.escape(normalize_persian(alias)) + r"(?!\w)", normalized):
            return app
    # Some Persian commands use a suffix such as "تلگرام رو"; the boundary
    # expression above handles that, while this fallback covers Latin names.
    for app, aliases in APP_ALIASES.items():
        for alias in aliases:
            if normalize_persian(alias) in normalized:
                return app
    return None


def _has(text: str, *words: str) -> bool:
    return any(word in text for word in words)


def _extract_seek(text: str) -> int | None:
    normalized = normalize_persian(text)
    direction = re.search(r"(?:جلوتر|جلو|عقب تر|عقب)", normalized)
    if not direction:
        return None
    before = normalized[:direction.start()]
    tokens = before.split()
    for count in range(min(5, len(tokens)), 0, -1):
        phrase = " ".join(tokens[-count:])
        value = parse_number_phrase(phrase)
        if value is None:
            continue
        if re.search(r"(?:دقیقه|دقیقه ها)$", phrase):
            return value * 60
        if re.search(r"(?:ثانیه|ثانیه ها)$", phrase):
            return value
        # A bare number before "جلوتر/عقب" is seconds. "یکم" is a common
        # colloquial one-minute request; retain it as an explicit entity.
        if phrase.strip() in ("یکم", "یک"):
            return 60
        return value
    return None


def _extract_query(text: str) -> str | None:
    normalized = normalize_persian(text)
    patterns = [
        r"(?:درباره|درباره ی|در مورد|جستجوی|جستجو برای)\s+(.+)$",
        r"(?:ایمیل|جیمیل)\s+(?:هایی?\s+که\s+)?(?:درباره|در مورد)\s+(.+)$",
    ]
    for pattern in patterns:
        match = re.search(pattern, normalized)
        if match:
            return match.group(1).strip(" ?")
    return None


def _extract_gmail_topic(text: str) -> str | None:
    normalized = normalize_persian(text)
    tokens = normalized.split()
    for index, token in enumerate(tokens):
        if token in ("ایمیل", "جیمیل", "gmail") and index + 1 < len(tokens):
            # "ایمیل های تبلیغاتی رو پیدا کن" -> تبلیغاتی.
            start = index + 1
            if tokens[start] in ("های", "ها", "ه"):
                start += 1
            if start < len(tokens) and tokens[start] not in ("رو", "را", "جدید", "در", "برای"):
                return tokens[start]
    return None


class PersianNLU:
    """Deterministic, offline Persian intent and entity extractor."""

    def __init__(self, calendar_engine: CalendarEngine | None = None):
        self.calendar = calendar_engine or CalendarEngine()

    def parse(self, text: str, now=None, context: dict | None = None) -> Command:
        original = text or ""
        normalized = normalize_persian(original)
        if not normalized:
            return Command(Intent.UNKNOWN, original, clarification="دستوری دریافت نشد.", confidence=0.0)
        context = context or {}
        app = extract_app(original)
        # Context is for Gmail follow-ups only. It must not turn an explicit
        # video/media/volume command into a Gmail action merely because Gmail
        # was open earlier.
        if app is None and context.get("app") == "gmail" and _has(
                normalized, "ایمیل", "جیمیل", "gmail", "سطل زباله", "حذف",
                "ارسال", "بفرست", "پیش نویس", "inbox", "جدید", "جستجو", "بخوان"):
            app = "gmail"
        entities: dict[str, Any] = {}

        # Account switching is a Gmail-specific context action.
        if _has(normalized, "حساب بعدی", "حساب قبلی", "account next", "account previous"):
            direction = "next" if _has(normalized, "بعدی", "next") else "previous"
            return Command(Intent.SWITCH_ACCOUNT, original,
                           {"app": "gmail", "direction": direction}, 0.96)

        # Calendar commands are parsed by the calendar engine so date ambiguity
        # is surfaced before any scheduled item is created.
        if _has(normalized, "یادآوری", "آلارم", "هشدار", "بیدارم"):
            parsed: DateTimeParse = self.calendar.parse_datetime(original, now=now)
            kind = Intent.REMINDER if _has(normalized, "یادآوری", "reminder") else Intent.SET_ALARM
            entities["when"] = parsed.value
            entities["calendar_parse"] = parsed
            if _has(normalized, "هر روز", "daily"):
                entities["recurrence"] = "daily"
            elif _has(normalized, "هر هفته", "weekly"):
                entities["recurrence"] = "weekly"
            elif _has(normalized, "هر ماه", "monthly"):
                entities["recurrence"] = "monthly"
            if parsed.needs_clarification or parsed.value is None:
                return Command(kind, original, entities, 0.75, True,
                               parsed.message or "تاریخ و ساعت را مشخص کنید.")
            return Command(kind, original, entities, 0.94,
                           requires_confirmation=parsed.needs_clarification,
                           clarification=parsed.message)

        if _has(normalized, "صفحه رو قفل", "صفحه را قفل", "قفل کن", "lock device", "lock screen"):
            return Command(Intent.LOCK_DEVICE, original, {"app": app}, 0.95,
                           requires_confirmation=True)

        if _has(normalized, "ماشین رو روشن کن", "ماشین را روشن کن", "خودرو رو روشن کن",
                "خودرو را روشن کن", "start vehicle", "start car"):
            return Command(Intent.START_VEHICLE, original, {"operation": "start"}, 0.94, True)

        if _has(normalized, "ساعت چند", "تاریخ امروز", "تاریخ رو بگو", "what time", "what date"):
            if _has(normalized, "تاریخ"):
                return Command(Intent.SHOW_DATE, original, confidence=0.95)
            return Command(Intent.SHOW_STATUS, original, {"query": "time"}, 0.95)

        # Reopening the previous app requires actual context; never invent an
        # application when no previous app is known.
        if _has(normalized, "قبلا باز کرده بودم", "قبلاً باز کرده بودم", "دوباره اجرا کن",
                "دوباره باز کن", "reopen last", "reopen previous"):
            previous = app or context.get("last_app") or context.get("app")
            if previous:
                return Command(Intent.REOPEN_LAST_APP, original,
                               {"app": previous, "reopen_last": True}, 0.88)
            return Command(Intent.UNKNOWN, original,
                           clarification="برنامه قبلی در حافظه نیست؛ نام برنامه را بگویید.",
                           confidence=0.45)

        if _has(normalized, "shorts", "شورتس", "شorts", "شورت"):
            return Command(Intent.OPEN_APP, original,
                           {"app": "youtube", "section": "shorts"}, 0.92)

        # Gmail actions take precedence over generic app opening.
        if app == "gmail" or _has(normalized, "ایمیل", "جیمیل", "gmail"):
            # Carry explicit selection/context into follow-up commands.
            for key in ("message_id", "message_ids", "payload", "to", "subject", "body"):
                if key in context:
                    entities[key] = context[key]
            if "email_ids" in context:
                entities["message_ids"] = context["email_ids"]
            if _has(normalized, "سطل زباله", "حذف", "trash", "delete"):
                entities["query"] = _extract_query(original) or _extract_gmail_topic(original)
                if not entities.get("message_id") and not entities.get("message_ids"):
                    return Command(Intent.DELETE_EMAIL, original, entities, 0.93, True,
                                   "ایمیل موردنظر را انتخاب کنید.")
                return Command(Intent.DELETE_EMAIL, original, entities, 0.93, True)
            if _has(normalized, "ارسال", "بفرست", "send email", "send"):
                entities["query"] = _extract_query(original) or _extract_gmail_topic(original)
                if not all(entities.get(key) for key in ("to", "subject", "body")) and not entities.get("payload"):
                    return Command(Intent.SEND_EMAIL, original, entities, 0.93, True,
                                   "گیرنده، موضوع و متن ایمیل را مشخص کنید.")
                return Command(Intent.SEND_EMAIL, original, entities, 0.93, True)
            if _has(normalized, "پیش نویس", "بنویس", "draft"):
                if not all(entities.get(key) for key in ("to", "subject", "body")) and not entities.get("payload"):
                    return Command(Intent.DRAFT_EMAIL, original, entities, 0.92,
                                   clarification="گیرنده، موضوع و متن پیش‌نویس را مشخص کنید.")
                return Command(Intent.DRAFT_EMAIL, original, entities, 0.92)
            if _has(normalized, "جستجو", "جست و جو", "پیدا کن", "پیدا کردن", "search"):
                query = _extract_query(original)
                if query and re.match(r"^(ایمیل|جیمیل|gmail)(?:\s|$)", query):
                    query = _extract_gmail_topic(original)
                entities["query"] = query or _extract_gmail_topic(original)
                if not entities["query"]:
                    return Command(Intent.SEARCH_EMAIL, original, entities, 0.90,
                                   clarification="عبارت جستجوی ایمیل را مشخص کنید.")
                return Command(Intent.SEARCH_EMAIL, original, entities, 0.90)
            if _has(normalized, "بخوان", "بخوانید", "read"):
                if not entities.get("message_id"):
                    return Command(Intent.READ_EMAIL, original, entities, 0.90,
                                   clarification="کدام ایمیل را بخوانم؟")
                return Command(Intent.READ_EMAIL, original, entities, 0.90)
            if _has(normalized, "باز کن", "برو") and not _has(normalized, "جدید", "inbox", "نمایش"):
                return Command(Intent.OPEN_APP, original, {"app": "gmail"}, 0.88)
            if _has(normalized, "جدید", "inbox", "نمایش"):
                return Command(Intent.SHOW_EMAIL, original, entities, 0.91)
            return Command(Intent.OPEN_APP, original, {"app": "gmail"}, 0.88)

        # Draft composition is local/preparatory. Publishing, following, or
        # sending is a public action and always requires confirmation.
        context_app = context.get("app")
        social_app = app or (context_app if context_app in
                             {"telegram", "instagram", "youtube", "linkedin", "whatsapp"} else None)
        entities["app"] = social_app
        for key in ("payload", "text", "media", "url"):
            if key in context:
                entities[key] = context[key]
        has_content = bool(entities.get("payload") or entities.get("text")
                           or entities.get("media") or entities.get("url"))
        if _has(normalized, "استوری آماده", "متن استوری", "پیش نویس استوری"):
            entities["content_type"] = "story"
            if not has_content:
                return Command(Intent.COMPOSE_MESSAGE, original, entities, 0.88,
                               clarification="متن یا محتوای استوری را مشخص کنید.")
            return Command(Intent.COMPOSE_MESSAGE, original, entities, 0.88, False)
        if _has(normalized, "دنبال کن", "follow this", "follow page"):
            if not has_content:
                return Command(Intent.FOLLOW_PAGE, original, entities, 0.90, True,
                               "صفحه یا نشانی موردنظر برای دنبال کردن را مشخص کنید.")
            return Command(Intent.FOLLOW_PAGE, original, entities, 0.90, True)
        if _has(normalized, "استوری", "منتشر کن", "publish", "انتشار"):
            if not has_content:
                return Command(Intent.PUBLISH_POST, original, entities, 0.90, True,
                               "محتوای موردنظر برای انتشار را مشخص کنید.")
            return Command(Intent.PUBLISH_POST, original, entities, 0.90, True)
        if _has(normalized, "پیام آماده", "متن پیام", "compose message"):
            if not has_content:
                return Command(Intent.COMPOSE_MESSAGE, original, entities, 0.88,
                               clarification="متن پیام را مشخص کنید.")
            return Command(Intent.COMPOSE_MESSAGE, original, entities, 0.88, False)

        # Media controls.
        if (_has(normalized, "آهنگ", "موزیک", "موسیقی", "music", "پخش", "play", "متوقف", "توقف", "pause")
                and not _has(normalized, "ویدیو", "ویدئو", "فیلم", "video")):
            seek = _extract_seek(original)
            if seek is not None:
                entities["seconds"] = seek
                entities["direction"] = "forward" if _has(normalized, "جلو") else "backward"
                return Command(Intent.MEDIA_SEEK, original, entities, 0.93)
            if _has(normalized, "آهنگ بعدی", "موزیک بعدی", "next song", "next"):
                return Command(Intent.MEDIA_NEXT, original, entities, 0.95)
            if _has(normalized, "آهنگ قبلی", "موزیک قبلی", "previous song", "previous"):
                return Command(Intent.MEDIA_PREVIOUS, original, entities, 0.95)
            if _has(normalized, "متوقف", "توقف", "pause", "stop"):
                return Command(Intent.MEDIA_PAUSE, original, entities, 0.95)
            return Command(Intent.MEDIA_PLAY, original, entities, 0.90)
        if _has(normalized, "ویدیو", "ویدئو", "فیلم", "video"):
            if _has(normalized, "متوقف", "توقف", "pause"):
                return Command(Intent.MEDIA_PAUSE, original, entities, 0.94)
            if _has(normalized, "ویدئوی بعدی", "ویدیو بعدی", "ویدئو بعدی", "next video"):
                return Command(Intent.MEDIA_NEXT, original, entities, 0.94)
            if _has(normalized, "ویدئوی قبلی", "ویدیو قبلی", "ویدئو قبلی", "previous video"):
                return Command(Intent.MEDIA_PREVIOUS, original, entities, 0.94)
            if _has(normalized, "جلو", "عقب", "next", "previous"):
                seek = _extract_seek(original)
                if seek is None:
                    return Command(Intent.UNKNOWN, original,
                                   clarification="چند ثانیه یا چند دقیقه جابه‌جا شوم؟", confidence=0.45)
                entities["seconds"] = seek
                entities["direction"] = "forward" if _has(normalized, "جلو") else "backward"
                return Command(Intent.MEDIA_SEEK, original, entities, 0.90)
            return Command(Intent.MEDIA_PLAY, original, entities, 0.88)
        if _has(normalized, "صدای رو بیشتر", "صدای بیشتر", "volume up", "بلندتر"):
            return Command(Intent.VOLUME_UP, original, entities, 0.94)
        if _has(normalized, "صدای رو کمتر", "صدای کمتر", "volume down", "آهسته تر"):
            return Command(Intent.VOLUME_DOWN, original, entities, 0.94)

        # Generic application opening. VPN power state is an entity for a real
        # VPN handler; the core does not claim to toggle it by itself.
        if app == "vpn" and _has(normalized, "روشن کن", "turn on", "فعال کن"):
            return Command(Intent.OPEN_APP, original, {"app": "vpn", "operation": "turn_on"},
                           0.90, requires_confirmation=True)
        if app is not None and _has(normalized, "باز کن", "برو", "اجرا کن", "اجرا", "open", "launch"):
            return Command(Intent.OPEN_APP, original, {"app": app}, 0.94)
        if _has(normalized, "باز کن", "برو", "open", "launch"):
            return Command(Intent.UNKNOWN, original,
                           clarification="کدام برنامه را باز کنم؟", confidence=0.45)

        return Command(Intent.UNKNOWN, original,
                       clarification="دستوری برای ESMAIRO شناختم نشد.", confidence=0.25)

    def parse_many(self, text: str, now=None, context: dict | None = None) -> list[Command]:
        """Split explicit multi-step instructions without splitting number words."""
        # Split on Persian sentence punctuation and explicit sequence markers.
        parts = re.split(r"[،,.!?؟]+|\s+(?:سپس|و سپس|بعد از آن|بعد)\s+", text or "")
        working = dict(context or {})
        commands = []
        for part in parts:
            if not part.strip():
                continue
            command = self.parse(part.strip(), now=now, context=working)
            commands.append(command)
            if command.intent in (Intent.OPEN_APP, Intent.REOPEN_LAST_APP) and command.entities.get("app"):
                working["app"] = command.entities["app"]
                working["last_app"] = command.entities["app"]
            elif command.intent in (Intent.SHOW_EMAIL, Intent.SWITCH_ACCOUNT):
                working["app"] = "gmail"
                working["last_app"] = "gmail"
        return commands or [self.parse(text, now=now, context=context)]

    def explain(self, command: Command) -> str:
        if command.clarification:
            return command.clarification
        if command.intent == Intent.OPEN_APP:
            return f"برنامه {command.entities.get('app', 'نامشخص')} باز می‌شود."
        if command.intent in (Intent.SEND_EMAIL, Intent.DELETE_EMAIL, Intent.PUBLISH_POST,
                              Intent.FOLLOW_PAGE, Intent.START_VEHICLE, Intent.LOCK_DEVICE):
            return "برای این عملیات حساس، تأیید صاحب سیستم لازم است."
        return command.intent.value.replace("_", " ")
