"""Local Jalali, Gregorian and arithmetic Hijri calendar support.

Jalali conversion uses the pure-Python ``jdatetime`` package and Hijri
conversion uses ``hijridate``. Both run offline. The Hijri calendar is the
civil/tabular conversion supplied by that library; users who need a specific
religious sighting convention should select it explicitly in the UI.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
import re

import jdatetime
from hijridate import Gregorian as HijriGregorian, Hijri

from .text import MONTHS, WEEKDAYS, find_clock, normalize_persian, parse_number_phrase


@dataclass
class CalendarDate:
    gregorian: date
    jalali: jdatetime.date
    hijri: Hijri

    @classmethod
    def from_gregorian(cls, value: date) -> "CalendarDate":
        return cls(value, jdatetime.date.fromgregorian(date=value),
                   HijriGregorian(value.year, value.month, value.day).to_hijri())

    def format(self, calendar: str = "jalali") -> str:
        if calendar == "gregorian":
            return self.gregorian.isoformat()
        if calendar == "hijri":
            return f"{self.hijri.year:04d}-{self.hijri.month:02d}-{self.hijri.day:02d}"
        if calendar == "jalali":
            return f"{self.jalali.year:04d}-{self.jalali.month:02d}-{self.jalali.day:02d}"
        raise ValueError("unknown calendar")


def gregorian_to_jalali(value: date) -> tuple[int, int, int]:
    result = jdatetime.date.fromgregorian(date=value)
    return result.year, result.month, result.day


def jalali_to_gregorian(year: int, month: int, day: int) -> date:
    return jdatetime.date(year, month, day).togregorian()


def gregorian_to_hijri(value: date) -> tuple[int, int, int]:
    result = HijriGregorian(value.year, value.month, value.day).to_hijri()
    return result.year, result.month, result.day


def hijri_to_gregorian(year: int, month: int, day: int) -> date:
    result = Hijri(year, month, day).to_gregorian()
    return date(result.year, result.month, result.day)


@dataclass
class DateTimeParse:
    value: datetime | None = None
    needs_clarification: bool = False
    message: str | None = None
    calendar: str = "jalali"
    raw_text: str = ""


@dataclass
class ScheduledItem:
    id: str
    kind: str  # alarm or reminder
    title: str
    when: datetime
    recurrence: str | None = None  # daily, weekly, monthly
    created_at: datetime = field(default_factory=lambda: datetime.now().astimezone())
    enabled: bool = True
    last_fired: datetime | None = None

    def last_occurrence(self, before: datetime) -> datetime | None:
        """Return the latest occurrence at or before ``before``."""
        if not self.enabled or self.when > before:
            return None
        if self.recurrence is None:
            return self.when
        if self.recurrence == "daily":
            candidate = self.when + timedelta(days=max(0, (before - self.when).days))
            while candidate > before:
                candidate -= timedelta(days=1)
            while candidate + timedelta(days=1) <= before:
                candidate += timedelta(days=1)
            return candidate
        if self.recurrence == "weekly":
            candidate = self.when + timedelta(weeks=max(0, (before - self.when).days // 7))
            while candidate > before:
                candidate -= timedelta(weeks=1)
            while candidate + timedelta(weeks=1) <= before:
                candidate += timedelta(weeks=1)
            return candidate
        if self.recurrence == "monthly":
            candidate = self.when
            for _ in range(1200):
                month = candidate.month % 12 + 1
                year = candidate.year + (1 if candidate.month == 12 else 0)
                try:
                    following = candidate.replace(year=year, month=month)
                except ValueError:
                    following = candidate.replace(day=28, year=year, month=month)
                if following > before:
                    break
                candidate = following
            return candidate
        return None

    def next_occurrence(self, after: datetime) -> datetime | None:
        """Return the first occurrence strictly after ``after``."""
        if not self.enabled:
            return None
        candidate = self.when
        if candidate > after:
            return candidate
        if self.recurrence == "daily":
            candidate += timedelta(days=1)
            while candidate <= after:
                candidate += timedelta(days=1)
            return candidate
        if self.recurrence == "weekly":
            candidate += timedelta(weeks=1)
            while candidate <= after:
                candidate += timedelta(weeks=1)
            return candidate
        if self.recurrence == "monthly":
            for _ in range(240):
                month = candidate.month % 12 + 1
                year = candidate.year + (1 if candidate.month == 12 else 0)
                try:
                    candidate = candidate.replace(year=year, month=month)
                except ValueError:
                    # Keep a valid day for short months; do not silently drift
                    # into a different month.
                    candidate = candidate.replace(day=28, year=year, month=month)
                if candidate > after:
                    return candidate
            return None
        return None


class CalendarEngine:
    """Parse natural Persian date/time commands and manage local schedules."""

    def __init__(self, timezone: tzinfo | None = None):
        self.timezone = timezone
        self.items: dict[str, ScheduledItem] = {}
        self._counter = 0

    def _now(self, now: datetime | None) -> datetime:
        if now is None:
            return datetime.now(self.timezone).astimezone() if self.timezone else datetime.now().astimezone()
        if now.tzinfo is None:
            return now.replace(tzinfo=self.timezone) if self.timezone else now
        return now

    @staticmethod
    def _day_before_month(normalized: str, month_name: str) -> int | None:
        prefix = normalized.split(month_name, 1)[0]
        tokens = prefix.split()
        # Try the complete ordinal phrase before its individual tokens. This is
        # important for "بیست و پنجم" (25), not just the final "پنجم" (5).
        for count in range(min(5, len(tokens)), 0, -1):
            value = parse_number_phrase(" ".join(tokens[-count:]))
            if value is not None and 1 <= value <= 31:
                return value
        return None

    @staticmethod
    def _next_jalali_anniversary(current_date: date, normalized: str) -> date | None:
        current_jalali = jdatetime.date.fromgregorian(date=current_date)
        for month_name, month_number in MONTHS.items():
            if month_name not in normalized:
                continue
            day = CalendarEngine._day_before_month(normalized, month_name)
            if day is None:
                continue
            for year in (current_jalali.year, current_jalali.year + 1):
                try:
                    candidate = jalali_to_gregorian(year, month_number, day)
                except (ValueError, OverflowError):
                    continue
                if candidate >= current_date:
                    return candidate
        return None

    def parse_datetime(self, text: str, now: datetime | None = None) -> DateTimeParse:
        current = self._now(now)
        normalized = normalize_persian(text)
        clock = find_clock(normalized)
        if clock is None and re.search(r"(?:ساعت|آلارم|یادآوری|هشدار|بیدارم)", normalized):
            return DateTimeParse(needs_clarification=True,
                                 message="ساعت موردنظر را مشخص کنید.", raw_text=text)

        weekday: int | None = None
        # Longest first: "پنجشنبه" contains "شنبه" and must not be read as
        # Saturday. Word boundaries prevent matching inside another word.
        for name in sorted(WEEKDAYS, key=len, reverse=True):
            if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", normalized):
                weekday = WEEKDAYS[name]
                break
        next_week = "هفته بعد" in normalized or "هفته آتی" in normalized

        jalali_day: int | None = None
        jalali_month: int | None = None
        for month_name, month_number in MONTHS.items():
            if month_name in normalized:
                jalali_day = self._day_before_month(normalized, month_name)
                jalali_month = month_number
                if jalali_day is not None:
                    break
        explicit_jalali = jalali_day is not None and jalali_month is not None
        year_match = re.search(r"(?:سال\s+([0-9]{4})|\b([0-9]{4})\s+سال\b)", normalized)
        explicit_year = int(year_match.group(1) or year_match.group(2)) if year_match else None
        if explicit_year is None and explicit_jalali:
            # Also accept the common "۲۵ اسفند ۱۴۰۵" form without the word
            # "سال". A four-digit standalone number is unambiguous in this
            # date context; clock values use HH:MM or one/two digits.
            years = re.findall(r"(?<!\d)([0-9]{4})(?!\d)", normalized)
            if years:
                explicit_year = int(years[-1])

        day_offset: int | None = None
        if "پریروز" in normalized:
            day_offset = -2
        elif "فردا" in normalized:
            day_offset = 1
        elif "امروز" in normalized:
            day_offset = 0

        target_date: date | None = None
        needs_confirmation = False
        clarification: str | None = None
        if explicit_jalali:
            if weekday is not None or day_offset is not None:
                return DateTimeParse(needs_clarification=True,
                                     message="تاریخ و روز نسبی باهم تداخل دارند.", raw_text=text)
            year = explicit_year
            if year is None:
                target_date = self._next_jalali_anniversary(current.date(), normalized)
                needs_confirmation = True
                clarification = "سال تاریخ را تأیید کنید."
            else:
                try:
                    target_date = jalali_to_gregorian(year, jalali_month, jalali_day)
                except (ValueError, OverflowError):
                    return DateTimeParse(needs_clarification=True,
                                         message="تاریخ Jalali واردشده معتبر نیست.", raw_text=text)
        elif weekday is not None:
            days_ahead = (weekday - current.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            if next_week:
                days_ahead += 7
            target_date = current.date() + timedelta(days=days_ahead)
        elif day_offset is not None:
            target_date = current.date() + timedelta(days=day_offset)
        elif next_week:
            target_date = current.date() + timedelta(days=7)
        else:
            return DateTimeParse(needs_clarification=True,
                                 message="روز موردنظر را مشخص کنید (امروز یا فردا).", raw_text=text)

        if target_date is None:
            return DateTimeParse(needs_clarification=True,
                                 message="تاریخ موردنظر را مشخص کنید.", raw_text=text)
        if clock is None:
            return DateTimeParse(needs_clarification=True,
                                 message="ساعت یادآوری یا آلارم را مشخص کنید.", raw_text=text)
        hour, minute = clock
        value = datetime.combine(target_date, time(hour, minute), tzinfo=current.tzinfo)
        if value <= current and not needs_confirmation:
            return DateTimeParse(needs_clarification=True,
                                 message="زمان واردشده در گذشته است؛ روز دیگری انتخاب کنید.", raw_text=text)
        return DateTimeParse(value=value, needs_clarification=needs_confirmation,
                             message=clarification, raw_text=text)

    def add_item(self, kind: str, title: str, when: datetime, recurrence: str | None = None,
                 require_confirmation: bool = False) -> ScheduledItem:
        if kind not in ("alarm", "reminder"):
            raise ValueError("kind must be alarm or reminder")
        if when.tzinfo is None:
            raise ValueError("scheduled datetime must include a timezone")
        if recurrence not in (None, "daily", "weekly", "monthly"):
            raise ValueError("unknown recurrence")
        if require_confirmation:
            raise PermissionError("sensitive schedule creation requires owner confirmation")
        self._counter += 1
        item = ScheduledItem(f"schedule-{self._counter}", kind, title, when, recurrence)
        self.items[item.id] = item
        return item

    def due_items(self, now: datetime | None = None) -> list[ScheduledItem]:
        current = self._now(now)
        due = []
        for item in self.items.values():
            occurrence = item.last_occurrence(current)
            if occurrence is not None and (item.last_fired is None or occurrence > item.last_fired):
                due.append(item)
        return sorted(due, key=lambda item: item.when)

    def mark_fired(self, item_id: str, occurrence: datetime | None = None) -> None:
        item = self.items.get(item_id)
        if item is None:
            raise KeyError("unknown schedule item")
        item.last_fired = occurrence or item.last_occurrence(datetime.now().astimezone())

    def remove(self, item_id: str) -> bool:
        return self.items.pop(item_id, None) is not None

    def format_calendar_date(self, value: date, calendar: str = "jalali") -> str:
        return CalendarDate.from_gregorian(value).format(calendar)
