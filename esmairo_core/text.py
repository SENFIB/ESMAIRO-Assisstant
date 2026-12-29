"""Persian text normalization and small offline language helpers."""
from __future__ import annotations

import re
import unicodedata


_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_DIACRITICS = dict.fromkeys(map(ord, "ًٌٍَُِّْٰ"), None)


def normalize_persian(text: str) -> str:
    """Normalize common Persian/Arabic orthographic variations.

    Matching is deliberately conservative: it does not attempt to translate or
    execute text. ZWNJ is treated as a space for rule-based command parsing.
    A colon is retained because it is meaningful in HH:MM clock expressions.
    """
    if not isinstance(text, str):
        text = str(text)
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_PERSIAN_DIGITS).translate(_ARABIC_DIGITS)
    text = text.replace("ي", "ی").replace("ك", "ک").replace("ۀ", "ه")
    text = text.translate(_DIACRITICS).replace("־", "").replace("ـ", "")
    text = text.replace("\u200c", " ").replace("\u200f", " ").replace("\u200e", " ")
    text = text.lower()
    text = re.sub(r"[.!?،؛,()\[\]{}]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


UNITS = {
    "صفر": 0, "یک": 1, "یکم": 1, "دو": 2, "دوم": 2, "سه": 3, "سوم": 3,
    "چهار": 4, "چهارم": 4, "پنج": 5, "پنجم": 5, "شش": 6, "ششم": 6,
    "هفت": 7, "هفتم": 7, "هشت": 8, "هشتم": 8, "نه": 9, "نهم": 9,
    "ده": 10, "دهم": 10, "یازده": 11, "دوازده": 12, "سیزده": 13,
    "چهارده": 14, "پانزده": 15, "شانزده": 16, "هفده": 17, "هجده": 18,
    "نوزده": 19,
}
TENS = {
    "بیست": 20, "سی": 30, "چهل": 40, "پنجاه": 50, "شصت": 60,
    "هفتاد": 70, "هشتاد": 80, "نود": 90,
}
MONTHS = {
    "فروردین": 1, "اردیبهشت": 2, "خرداد": 3, "تیر": 4, "مرداد": 5,
    "شهریور": 6, "مهر": 7, "آبان": 8, "آذر": 9, "دی": 10, "بهمن": 11,
    "اسفند": 12,
}
# Python datetime weekday numbers: Monday=0, Sunday=6.
WEEKDAYS = {
    "شنبه": 5, "یکشنبه": 6, "دوشنبه": 0, "سه شنبه": 1,
    "چهارشنبه": 2, "پنجشنبه": 3, "جمعه": 4,
}
_NUMBER_UNITS = (
    "دقیقه", "دقیقه ها", "ثانیه", "ثانیه ها", "ساعت", "ساعتی", "تومان",
    "ریال", "نفر", "دفعه", "بار",
)


def _strip_ordinal(token: str) -> str:
    for suffix in ("مین", "م", "ام"):
        if token.endswith(suffix) and len(token) > len(suffix):
            candidate = token[:-len(suffix)]
            if candidate in UNITS or candidate in TENS:
                return candidate
    return token


def parse_number_phrase(text: str) -> int | None:
    """Parse the number words used by command/calendar rules.

    Examples: ``هفت``, ``بیست و پنجم``, ``سی``, ``صد و پنج``, ``یک دقیقه``.
    The function returns ``None`` rather than guessing for a non-number phrase.
    """
    normalized = normalize_persian(text)
    for unit in _NUMBER_UNITS:
        normalized = re.sub(r"\s+" + re.escape(unit) + r"$", "", normalized).strip()
    if re.fullmatch(r"[0-9]+", normalized):
        return int(normalized)
    tokens = [token for token in normalized.split() if token != "و"]
    if not tokens:
        return None
    tokens = [_strip_ordinal(token) for token in tokens]
    if len(tokens) == 1:
        if tokens[0] in UNITS:
            return UNITS[tokens[0]]
        if tokens[0] in TENS:
            return TENS[tokens[0]]
        if tokens[0] == "صد":
            return 100
        return None
    if len(tokens) == 2 and tokens[0] in TENS and tokens[1] in UNITS and UNITS[tokens[1]] < 10:
        return TENS[tokens[0]] + UNITS[tokens[1]]
    if len(tokens) == 2 and tokens[0] == "صد":
        if tokens[1] in UNITS and UNITS[tokens[1]] < 100:
            return 100 + UNITS[tokens[1]]
        if tokens[1] in TENS:
            return 100 + TENS[tokens[1]]
    if len(tokens) == 3 and tokens[0] == "صد" and tokens[1] in TENS and tokens[2] in UNITS:
        if UNITS[tokens[2]] < 10:
            return 100 + TENS[tokens[1]] + UNITS[tokens[2]]
    return None


def parse_clock_after(text: str, start: int) -> tuple[int, int, int] | None:
    """Parse an hour/minute phrase beginning at character ``start``.

    Returns ``(hour, minute, consumed_characters)`` or ``None``. Supported
    forms include ``7``, ``07:30``, ``هفت``, ``هفت و نیم`` and
    ``هفت و چهل و پنج``.
    """
    whitespace = re.match(r"\s*", text[start:])
    pos = start + whitespace.end()
    numeric = re.match(r"([0-9]{1,2})(?::([0-9]{2}))?", text[pos:])
    if numeric:
        hour = int(numeric.group(1))
        minute = int(numeric.group(2) or 0)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute, pos + numeric.end() - start
        return None
    tokens = list(re.finditer(r"\S+", text[pos:]))
    if not tokens:
        return None
    # An unit-hour followed by a minute phrase (هفت و چهل و پنج) is different
    # from a tens-based number such as بیست و یک (21). Handle the former before
    # the generic longest-number match.
    if (len(tokens) >= 3 and tokens[1].group(0) == "و"
            and tokens[2].group(0) != "نیم"
            and tokens[0].group(0) in UNITS
            and tokens[0].group(0) not in TENS):
        hour = parse_number_phrase(tokens[0].group(0))
        for count in range(min(5, len(tokens) - 2), 0, -1):
            minute = parse_number_phrase(" ".join(token.group(0) for token in tokens[2:2 + count]))
            if minute is not None and 0 <= minute <= 59:
                return hour, minute, tokens[1 + count].end() + pos - start
    # Prefer the longest valid phrase, then handle hour + minute expressions.
    for count in range(min(7, len(tokens)), 0, -1):
        selected = tokens[:count]
        phrase = " ".join(token.group(0) for token in selected)
        if phrase.endswith(" نیم"):
            base_phrase = phrase[:-len(" نیم")].strip()
            if base_phrase.endswith(" و"):
                base_phrase = base_phrase[:-2].strip()
            base = parse_number_phrase(base_phrase)
            if base is not None and 0 <= base <= 23:
                return base, 30, selected[-1].end() + pos - start
        value = parse_number_phrase(phrase)
        if value is not None and 0 <= value <= 23:
            return value, 0, selected[-1].end() + pos - start
    return None


def find_clock(text: str) -> tuple[int, int] | None:
    normalized = normalize_persian(text)
    for match in re.finditer(r"(?:در\s+ساعت|ساعت)\s*", normalized):
        parsed = parse_clock_after(normalized, match.end())
        if parsed is not None:
            return parsed[0], parsed[1]
    bare = re.search(r"(?<!\d)([0-9]{1,2}):([0-9]{2})(?!\d)", normalized)
    if bare and int(bare.group(1)) <= 23 and int(bare.group(2)) <= 59:
        return int(bare.group(1)), int(bare.group(2))
    return None
