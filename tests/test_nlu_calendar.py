from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from esmairo_core.calendar_engine import (
    CalendarEngine, gregorian_to_hijri, gregorian_to_jalali,
    hijri_to_gregorian, jalali_to_gregorian,
)
from esmairo_core.nlu import Intent, PersianNLU
from esmairo_core.text import find_clock, normalize_persian, parse_number_phrase


NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


def test_persian_normalization_and_numbers():
    assert normalize_persian("تِلِگرامِ رو باز کن") == "تلگرام رو باز کن"
    assert parse_number_phrase("بیست و پنجم") == 25
    assert parse_number_phrase("سی ثانیه") == 30
    assert parse_number_phrase("یک دقیقه") == 1
    assert find_clock("فردا ساعت 07:30") == (7, 30)


def test_nlu_requested_examples():
    nlu = PersianNLU()
    assert nlu.parse("تلگرام رو باز کن").intent == Intent.OPEN_APP
    assert nlu.parse("برو توی تلگرام").entities["app"] == "telegram"
    seek = nlu.parse("آهنگ رو یکم جلوتر ببر")
    assert seek.intent == Intent.MEDIA_SEEK
    assert seek.entities["seconds"] == 60
    assert nlu.parse("ایمیل های جدید رو نشون بده").intent == Intent.SHOW_EMAIL
    assert nlu.parse("برو").clarification


def test_additional_requested_command_forms():
    nlu = PersianNLU()
    assert nlu.parse("شorts رو باز کن").entities["section"] == "shorts"
    assert nlu.parse("ویدئوی بعدی رو پخش کن").intent == Intent.MEDIA_NEXT
    story = nlu.parse("یک استوری آماده کن", context={"app": "instagram"})
    assert story.intent == Intent.COMPOSE_MESSAGE
    assert not story.requires_confirmation
    assert story.entities["app"] == "instagram"
    assert nlu.parse("این صفحه رو دنبال کن", context={"app": "instagram"}).requires_confirmation
    search = nlu.parse("ایمیل‌های تبلیغاتی رو پیدا کن")
    assert search.intent == Intent.SEARCH_EMAIL
    assert search.entities["query"] == "تبلیغاتی"
    assert nlu.parse("ماشین رو روشن کن").intent == Intent.START_VEHICLE
    reopened = nlu.parse("برنامه‌ای که قبلاً باز کرده بودم رو دوباره اجرا کن",
                         context={"last_app": "telegram"})
    assert reopened.intent == Intent.REOPEN_LAST_APP
    assert reopened.entities["app"] == "telegram"


def test_calendar_relative_and_explicit_dates():
    engine = CalendarEngine()
    tomorrow = engine.parse_datetime("فردا ساعت هفت بیدارم کن", NOW)
    assert tomorrow.value == datetime(2026, 12, 29, 7, 0, tzinfo=timezone.utc)
    explicit = engine.parse_datetime("بیست و پنجم اسفند ساعت چهار یادآوری بساز", NOW)
    assert explicit.value.date() == date(2027, 3, 16)
    assert explicit.needs_clarification  # omitted year must be confirmed
    thursday = engine.parse_datetime("پنجشنبه هفته بعد ساعت ده هشدار بده", NOW)
    assert thursday.value.weekday() == 3
    ambiguous = engine.parse_datetime("ساعت هفت", NOW)
    assert ambiguous.needs_clarification


def test_calendar_conversion_roundtrips():
    value = date(2026, 12, 28)
    jalali = gregorian_to_jalali(value)
    assert jalali == (1405, 10, 7)
    assert jalali_to_gregorian(*jalali) == value
    hijri = gregorian_to_hijri(value)
    assert hijri_to_gregorian(*hijri) == value


def test_nlu_context_and_multistep():
    nlu = PersianNLU()
    commands = nlu.parse_many("تلگرام رو باز کن، ایمیل های جدید رو نشون بده", now=NOW)
    assert [command.intent for command in commands] == [Intent.OPEN_APP, Intent.SHOW_EMAIL]
    contextual = nlu.parse("بفرستشون سطل زباله", context={"app": "gmail"})
    assert contextual.intent == Intent.DELETE_EMAIL
    assert contextual.requires_confirmation
    assert contextual.clarification
    selected = nlu.parse("بفرستشون سطل زباله", context={"app": "gmail", "email_ids": ["m1", "m2"]})
    assert selected.clarification is None
    assert selected.entities["message_ids"] == ["m1", "m2"]
    assert nlu.parse("برو جیمیل").intent == Intent.OPEN_APP
    assert nlu.parse("جستجوی ایمیل", context={"app": "gmail"}).clarification


def test_schedule_due_and_recurrence():
    engine = CalendarEngine()
    when = datetime(2026, 12, 29, 7, 0, tzinfo=timezone.utc)
    item = engine.add_item("alarm", "wake", when, recurrence="daily")
    assert engine.due_items(when - timedelta(seconds=1)) == []
    assert engine.due_items(when) == [item]
    assert engine.due_items(when + timedelta(hours=2)) == [item]
    engine.mark_fired(item.id, when)
    assert engine.due_items(when + timedelta(hours=2)) == []
    assert item.next_occurrence(when) == when + timedelta(days=1)
    assert engine.due_items(when + timedelta(days=1)) == [item]
