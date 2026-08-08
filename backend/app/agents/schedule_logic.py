"""Pure functions that turn prescription free-text into a concrete schedule.

Kept dependency-free and side-effect-free so it is trivially testable and so the
agents can rely on deterministic behaviour instead of asking the LLM to do
arithmetic (which it is bad at).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

# Default clock positions for an N-times-a-day medication.
DEFAULT_TIMES: dict[int, list[str]] = {
    1: ["09:00"],
    2: ["09:00", "21:00"],
    3: ["08:00", "14:00", "20:00"],
    4: ["08:00", "12:00", "16:00", "20:00"],
    5: ["07:00", "11:00", "15:00", "19:00", "22:00"],
    6: ["06:00", "10:00", "14:00", "18:00", "21:00", "23:00"],
}

# Times anchored to meals, used when the instruction mentions food.
MEAL_TIMES = {"breakfast": "08:00", "lunch": "13:00", "dinner": "20:00", "bedtime": "22:00"}

WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}

_NUM_WORDS = {
    "once": 1, "one": 1, "twice": 2, "two": 2, "thrice": 3, "three": 3,
    "four": 4, "five": 5, "six": 6,
}


def normalise_time(value: str) -> str | None:
    """Accept '8', '8am', '08:00', '8:00 PM', '20:00' -> 'HH:MM' (24h)."""
    if not value:
        return None
    s = str(value).strip().lower().replace(".", "")
    m = re.match(r"^(\d{1,2})\s*:?\s*(\d{2})?\s*(am|pm)?$", s)
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    meridiem = m.group(3)
    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


_DAY_WORDS = "|".join(sorted(WEEKDAYS, key=len, reverse=True))

# "review on Monday", "next visit Tuesday" — a date to attend, not a dose.
_NON_DOSING_CONTEXT = re.compile(
    r"\b(review|revisit|re-?visit|visit|follow[\s-]?up|appointment|appt|return|"
    r"consult|report|check[\s-]?up|see (?:me|the doctor)|next)\b[^.;]{0,40}$"
)


def _dosing_weekdays(text: str) -> set[int]:
    """Weekdays that describe *dosing*, not an appointment.

    A bare weekday anywhere in the text used to collapse the whole schedule to
    one dose a week — so "1-0-1, review on Monday" silently became a single
    Monday dose. Only count a weekday when it reads as a recurring instruction
    ("every Sunday", "on Mon and Thu", "Mondays") and isn't part of a
    follow-up phrase.
    """
    days: set[int] = set()

    # "every sunday", "each mon", "on tuesday", and bare plurals like "mondays"
    pattern = re.compile(
        rf"(?:\b(?:every|each|on|alternate)\s+(?:{_DAY_WORDS})\b)"
        rf"|(?:\b(?:{_DAY_WORDS})s\b)"
    )
    for match in pattern.finditer(text):
        preceding = text[: match.start()]
        if _NON_DOSING_CONTEXT.search(preceding):
            continue
        for word, num in WEEKDAYS.items():
            if re.search(rf"\b{word}s?\b", match.group()):
                days.add(num)

    # "once weekly on Sunday" style: a weekly marker legitimises a plain day name.
    if not days and re.search(r"\bweek(ly)?\b", text):
        for word, num in WEEKDAYS.items():
            for m in re.finditer(rf"\b{word}\b", text):
                if not _NON_DOSING_CONTEXT.search(text[: m.start()]):
                    days.add(num)

    # Chained days: "every mon and thu" — pick up the tail after a conjunction.
    if days:
        for word, num in WEEKDAYS.items():
            for m in re.finditer(rf"(?:and|,|&|/)\s*{word}\b", text):
                if not _NON_DOSING_CONTEXT.search(text[: m.start()]):
                    days.add(num)

    return days


def parse_frequency(frequency: str | None, instructions: str | None = None) -> tuple[int, list[int]]:
    """Return ``(doses_per_day, days_of_week)``.

    ``days_of_week`` is empty for daily medication, otherwise a sorted list of
    weekday numbers (Monday=0).

    The two answers are independent: "twice daily on Mon, Wed and Fri" is two
    doses on three days. Deriving the weekday mask used to short-circuit the
    dose count to 1, which silently under-dosed anything that named a day.
    """
    text = f"{frequency or ''} {instructions or ''}".lower().strip()
    if not text:
        return 1, []

    # ---- Which days: "every sunday", "on mon and thu", "weekly" ------------
    days = _dosing_weekdays(text)
    if not days:
        if re.search(r"\b(once|1\s*time)?\s*(a|per|every)\s*week\b|\bweekly\b", text):
            days = {6}  # default a bare "weekly" to Sunday
        elif re.search(r"\balternate days?\b|\bevery other day\b", text):
            # A weekly-repeating calendar can't express true every-48-hours
            # dosing; Mon/Wed/Fri is the standard clinical reading.
            days = {0, 2, 4}

    # ---- How many times on each of those days ------------------------------
    return _doses_per_day(text) or 1, sorted(days)


def _doses_per_day(text: str) -> int | None:
    """Doses per dosing day, or None when the text says nothing about count."""
    # ---- Latin sig codes: OD / BD / BID / TDS / TID / QID / QDS / HS / SOS --
    sig = {
        r"\bq\.?i\.?d\b|\bq\.?d\.?s\b": 4,
        r"\bt\.?i\.?d\b|\bt\.?d\.?s\b": 3,
        r"\bb\.?i\.?d\b|\bb\.?d\b|\bb\.?d\.?s\b": 2,
        r"\bo\.?d\b|\bq\.?d\b|\bq\.?a\.?m\b|\bh\.?s\b|\bnocte\b": 1,
    }
    for pattern, n in sig.items():
        if re.search(pattern, text):
            return n

    # ---- "1-0-1" / "1-1-1" morning-noon-night notation ---------------------
    m = re.search(r"\b([01])\s*-\s*([01])\s*-\s*([01])\b", text)
    if m:
        return max(sum(int(g) for g in m.groups()), 1)

    # ---- "every 8 hours" ---------------------------------------------------
    hours = interval_hours(text)
    if hours:
        return max(1, min(round(24 / hours), 6))

    # ---- "3 times a day", "twice daily" ------------------------------------
    m = re.search(r"\b(\d+)\s*(?:times?|x)\b", text)
    if m:
        return max(1, min(int(m.group(1)), 6))

    for word, n in _NUM_WORDS.items():
        if re.search(rf"\b{word}\b", text):
            return n

    # ---- fall back to however many clock times are written out -------------
    explicit = _explicit_times(text)
    if len(explicit) > 1:
        return len(explicit)

    return None


def interval_hours(text: str) -> int | None:
    """Extract N from 'every 8 hours' / 'q6h' / 'every 4 hrs'."""
    m = re.search(r"every\s*(\d+)\s*(?:hours?|hrs?|h)\b", text)
    if not m:
        m = re.search(r"\bq\.?\s*(\d+)\s*h\b", text)  # q6h / q.8h
    if not m:
        return None
    hours = int(m.group(1))
    return hours if 1 <= hours <= 24 else None


def _explicit_times(text: str) -> list[str]:
    """Clock times written directly in the text, e.g. '8am and 8pm' -> 08:00, 20:00."""
    found = [
        normalise_time(t)
        for t in re.findall(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm))\b", text)
    ]
    return sorted({t for t in found if t})


def parse_duration_days(duration: str | None, instructions: str | None = None) -> int | None:
    """'5 days' -> 5, '2 weeks' -> 14, '1 month' -> 30, 'continue'/'ongoing' -> None."""
    text = f"{duration or ''} {instructions or ''}".lower().strip()
    if not text:
        return None

    # An explicitly stated length wins. Checking the ongoing/PRN keywords first
    # let stray instruction wording ("continue as advised") erase a real
    # "5 days" and leave the course with no end date.
    explicit = _explicit_duration_days(text)
    if explicit is not None:
        return explicit

    if re.search(r"\b(continue|ongoing|long term|lifelong|indefinite|as needed|sos|prn)\b", text):
        return None
    return None


def _explicit_duration_days(text: str) -> int | None:
    m = re.search(r"(\d+)\s*(day|week|month|year)s?", text)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return n * {"day": 1, "week": 7, "month": 30, "year": 365}[unit]

    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}
    m = re.search(r"\b(" + "|".join(words) + r")\s*(day|week|month)s?", text)
    if m:
        return words[m.group(1)] * {"day": 1, "week": 7, "month": 30}[m.group(2)]
    return None


def detect_food_relation(text: str | None) -> str | None:
    """-> 'before food' | 'after food' | 'with food' | 'empty stomach' | None."""
    if not text:
        return None
    t = text.lower()
    if re.search(r"empty stomach|before breakfast on an empty", t):
        return "empty stomach"
    if re.search(r"\b(before|ante)\s*(food|meal|meals|eating)\b|\bac\b", t):
        return "before food"
    if re.search(r"\b(after|post)\s*(food|meal|meals|eating|breakfast|lunch|dinner)\b|\bpc\b", t):
        return "after food"
    if re.search(r"\bwith\s*(food|meal|meals)\b", t):
        return "with food"
    return None


def suggest_times(
    doses_per_day: int,
    frequency: str | None = None,
    instructions: str | None = None,
) -> list[str]:
    """Pick clock times, honouring meal anchors when the text mentions them."""
    text = f"{frequency or ''} {instructions or ''}".lower()

    # Explicit times written in the prescription always win.
    explicit = _explicit_times(text)
    if len(explicit) >= doses_per_day and explicit:
        return explicit[:doses_per_day]

    # "every N hours" needs even spacing — it matters for antibiotics.
    hours = interval_hours(text)
    if hours and doses_per_day > 1:
        return [f"{(6 + hours * i) % 24:02d}:00" for i in range(doses_per_day)]

    anchors = [MEAL_TIMES[k] for k in ("breakfast", "lunch", "dinner", "bedtime") if k in text]
    if len(anchors) >= doses_per_day and anchors:
        return sorted(set(anchors))[:doses_per_day]

    if re.search(r"\b(bedtime|at night|nocte|\bhs\b)\b", text) and doses_per_day == 1:
        return ["22:00"]
    if re.search(r"\b(morning|\bqam\b|\bod\b)\b", text) and doses_per_day == 1:
        return ["09:00"]

    return list(DEFAULT_TIMES.get(doses_per_day, DEFAULT_TIMES[1]))


def compute_end_date(start: date, duration_days: int | None) -> date | None:
    """Inclusive end date: a 5-day course started today ends on day 5, not day 6."""
    if not duration_days or duration_days <= 0:
        return None
    return start + timedelta(days=duration_days - 1)


def parse_date(value: str | None) -> date | None:
    """Best-effort parse of the many date formats that appear on prescriptions."""
    if not value:
        return None
    v = str(value).strip()
    if not v or v.lower() in {"none", "null", "n/a", "unknown", "not mentioned"}:
        return None
    fmts = [
        "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y",
        "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%Y/%m/%d",
        "%d-%m-%y", "%d/%m/%y",
    ]
    for fmt in fmts:
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return None


def occurs_on(day: date, start: date | None, end: date | None, days_of_week: list[int]) -> bool:
    """Is a dose due on ``day`` given the medication's window and weekday mask?"""
    if start and day < start:
        return False
    if end and day > end:
        return False
    if days_of_week and day.weekday() not in days_of_week:
        return False
    return True
