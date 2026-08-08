"""Tests for the deterministic scheduling core.

This module decides when a person takes medicine, so it is the one place where
a silent bug does real harm. Run with:

    .venv\\Scripts\\python -m pytest tests -q
    .venv\\Scripts\\python tests/test_schedule_logic.py     (no pytest needed)
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents.schedule_logic import (  # noqa: E402
    compute_end_date,
    detect_food_relation,
    interval_hours,
    normalise_time,
    occurs_on,
    parse_date,
    parse_duration_days,
    parse_frequency,
    suggest_times,
)


def test_latin_sig_codes():
    assert parse_frequency("OD")[0] == 1
    assert parse_frequency("BD")[0] == 2
    assert parse_frequency("b.i.d")[0] == 2
    assert parse_frequency("TDS")[0] == 3
    assert parse_frequency("TID")[0] == 3
    assert parse_frequency("QID")[0] == 4
    assert parse_frequency("QDS")[0] == 4


def test_morning_noon_night_notation():
    assert parse_frequency("1-0-1")[0] == 2
    assert parse_frequency("1-1-1")[0] == 3
    assert parse_frequency("0-0-1")[0] == 1
    assert parse_frequency("1-0-0")[0] == 1


def test_plain_english_frequency():
    assert parse_frequency("twice daily")[0] == 2
    assert parse_frequency("three times a day")[0] == 3
    assert parse_frequency("4 times a day")[0] == 4
    assert parse_frequency("once daily")[0] == 1


def test_hourly_intervals_spaced_evenly():
    """Antibiotics need even spacing, not the generic 3-a-day pattern."""
    assert interval_hours("every 8 hours") == 8
    assert interval_hours("every 6 hrs") == 6
    assert interval_hours("q6h") == 6
    assert interval_hours("twice daily") is None

    n, _ = parse_frequency("every 8 hours")
    assert n == 3
    assert suggest_times(n, "every 8 hours") == ["06:00", "14:00", "22:00"]

    n, _ = parse_frequency("every 12 hours")
    assert suggest_times(n, "every 12 hours") == ["06:00", "18:00"]


def test_weekly_and_alternate_day_dosing():
    assert parse_frequency("once weekly on Sunday") == (1, [6])
    assert parse_frequency("every Monday and Thursday") == (1, [0, 3])
    assert parse_frequency("weekly") == (1, [6])
    # A weekly-repeating calendar can't express true 48-hour dosing.
    assert parse_frequency("every other day") == (1, [0, 2, 4])


def test_appointment_weekdays_do_not_hijack_the_schedule():
    """Regression: a weekday anywhere in the text used to collapse dosing to 1/week.

    "Metformin 1-0-1, review on Monday" must stay twice-daily, not become a
    single Monday dose.
    """
    assert parse_frequency("1-0-1", "review on Monday") == (2, [])
    assert parse_frequency("twice daily", "next visit Tuesday") == (2, [])
    assert parse_frequency("TDS", "follow up Friday") == (3, [])
    assert parse_frequency("1-1-1", "report back next Wednesday for review") == (3, [])
    # Genuine weekly dosing must still be recognised.
    assert parse_frequency("every Sunday") == (1, [6])
    assert parse_frequency("once weekly on Sunday") == (1, [6])
    assert parse_frequency("Mondays") == (1, [0])


def test_explicit_duration_beats_prn_wording():
    """Regression: "continue" in the instructions used to erase a stated duration."""
    assert parse_duration_days("5 days", "continue as advised") == 5
    assert parse_duration_days("30 days", "ongoing therapy") == 30
    # With no stated number, PRN wording still means open-ended.
    assert parse_duration_days(None, "continue") is None
    assert parse_duration_days("", "as needed") is None


def test_explicit_times_drive_the_dose_count():
    assert parse_frequency("8am and 8pm")[0] == 2
    assert suggest_times(2, "8am and 8pm") == ["08:00", "20:00"]
    assert parse_frequency("8am, 2pm and 8pm")[0] == 3


def test_meal_and_bedtime_anchors():
    assert suggest_times(1, "once daily", "at bedtime") == ["22:00"]
    assert suggest_times(1, "OD", "in the morning") == ["09:00"]


def test_times_always_match_dose_count():
    """A mismatch here means missed or phantom doses in the schedule."""
    cases = ["OD", "BD", "TDS", "QID", "1-0-1", "every 8 hours", "twice daily",
             "8am and 8pm", "every sunday", "", "3 times a day"]
    for freq in cases:
        n, _ = parse_frequency(freq)
        assert len(suggest_times(n, freq)) == n, f"{freq!r} -> {n} doses"


def test_duration_parsing():
    assert parse_duration_days("5 days") == 5
    assert parse_duration_days("x 10 days") == 10
    assert parse_duration_days("2 weeks") == 14
    assert parse_duration_days("1 month") == 30
    assert parse_duration_days("seven days") == 7
    assert parse_duration_days("continue") is None
    assert parse_duration_days("ongoing") is None
    assert parse_duration_days("SOS") is None
    assert parse_duration_days(None) is None


def test_end_date_is_inclusive():
    """A 5-day course started on the 1st ends on the 5th, not the 6th."""
    assert compute_end_date(date(2026, 8, 1), 5) == date(2026, 8, 5)
    assert compute_end_date(date(2026, 8, 1), 1) == date(2026, 8, 1)
    assert compute_end_date(date(2026, 8, 1), None) is None
    assert compute_end_date(date(2026, 8, 1), 0) is None


def test_time_normalisation():
    assert normalise_time("8") == "08:00"
    assert normalise_time("8am") == "08:00"
    assert normalise_time("8:00 PM") == "20:00"
    assert normalise_time("20:00") == "20:00"
    assert normalise_time("12am") == "00:00"
    assert normalise_time("12pm") == "12:00"
    assert normalise_time("7:30am") == "07:30"
    assert normalise_time("25:00") is None
    assert normalise_time("nonsense") is None
    assert normalise_time("") is None


def test_food_relation():
    assert detect_food_relation("after food") == "after food"
    assert detect_food_relation("take before meals") == "before food"
    assert detect_food_relation("with food") == "with food"
    assert detect_food_relation("on an empty stomach") == "empty stomach"
    assert detect_food_relation("twice daily") is None


def test_prescription_date_formats():
    assert parse_date("2026-08-06") == date(2026, 8, 6)
    assert parse_date("06/08/2026") == date(2026, 8, 6)   # day-first
    assert parse_date("6 Aug 2026") == date(2026, 8, 6)
    assert parse_date("not mentioned") is None
    assert parse_date("") is None
    assert parse_date(None) is None


def test_occurs_on_windows():
    start, end = date(2026, 8, 1), date(2026, 8, 5)
    assert occurs_on(date(2026, 8, 1), start, end, [])       # first day included
    assert occurs_on(date(2026, 8, 5), start, end, [])       # last day included
    assert not occurs_on(date(2026, 7, 31), start, end, [])
    assert not occurs_on(date(2026, 8, 6), start, end, [])
    # Weekday mask: 2026-08-02 is a Sunday.
    assert occurs_on(date(2026, 8, 2), start, end, [6])
    assert not occurs_on(date(2026, 8, 3), start, end, [6])
    # No window means ongoing.
    assert occurs_on(date(2030, 1, 1), None, None, [])


def _run_all() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL  {fn.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run_all())
