"""Turns stored medications into concrete day-by-day dose schedules."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..agents.schedule_logic import occurs_on
from ..models import DoseLog, Medication, MedicationStatus


def _jl(value: str | None) -> list:
    import json

    try:
        out = json.loads(value or "[]")
        return out if isinstance(out, list) else []
    except (ValueError, TypeError):
        return []


def active_medications(db: Session) -> list[Medication]:
    return (
        db.query(Medication)
        .filter(Medication.status == MedicationStatus.active)
        .order_by(Medication.name)
        .all()
    )


def refresh_statuses(db: Session) -> int:
    """Flip medications whose course has ended to 'completed'. Returns count."""
    today = date.today()
    changed = 0
    for med in db.query(Medication).filter(Medication.status == MedicationStatus.active).all():
        if med.end_date and med.end_date < today:
            med.status = MedicationStatus.completed
            changed += 1
    if changed:
        db.commit()
    return changed


def schedule_for_day(db: Session, day: date, *, include_inactive: bool = False) -> list[dict]:
    """All doses due on ``day``, sorted by clock time, with taken/not-taken state.

    ``include_inactive`` also counts medication whose course has finished — used
    by the adherence history so past days still show what was scheduled then.
    Deliberately *stopped* medication is always excluded: the user was told to
    quit, so those doses were never owed.
    """
    query = db.query(Medication)
    if include_inactive:
        query = query.filter(Medication.status != MedicationStatus.stopped)
    else:
        query = query.filter(Medication.status == MedicationStatus.active)

    logs = {
        (log.medication_id, log.scheduled_time): log
        for log in db.query(DoseLog).filter(DoseLog.scheduled_date == day).all()
    }

    slots: list[dict] = []
    for med in query.all():
        if not occurs_on(day, med.start_date, med.end_date, _jl(med.days_of_week)):
            continue
        for slot_time in _jl(med.times) or ["09:00"]:
            log = logs.get((med.id, slot_time))
            slots.append(
                {
                    "time": slot_time,
                    "medication_id": med.id,
                    "medication": med.name,
                    "dosage": med.dosage,
                    "food_relation": med.food_relation,
                    "instructions": med.instructions,
                    "taken": bool(log and log.taken),
                    "dose_log_id": log.id if log else None,
                }
            )
    slots.sort(key=lambda s: (s["time"], s["medication"].lower()))
    return slots


def schedule_range(db: Session, start: date, days: int) -> list[dict]:
    return [
        {"day": start + timedelta(days=i), "slots": schedule_for_day(db, start + timedelta(days=i))}
        for i in range(days)
    ]


def next_dose(db: Session, now: datetime | None = None, look_ahead_days: int = 8) -> dict | None:
    """The next dose due, searching forward up to ``look_ahead_days``.

    Looking only at today and tomorrow reported "no upcoming dose" for weekly
    medication on five days out of seven, so scan far enough to always cross a
    full week.
    """
    now = now or datetime.now()
    today = now.date()
    hhmm = now.strftime("%H:%M")

    for slot in schedule_for_day(db, today):
        if slot["time"] >= hhmm and not slot["taken"]:
            return slot

    for offset in range(1, max(1, look_ahead_days) + 1):
        slots = schedule_for_day(db, today + timedelta(days=offset))
        if slots:
            return slots[0]
    return None


def adherence(db: Session, days: int = 7) -> tuple[float, list[dict]]:
    """Rolling adherence over the last ``days`` days (today included).

    Returns ``(percentage, per_day_series)``. Days with nothing scheduled are
    excluded from the percentage so they don't dilute the score.
    """
    today = date.today()
    series: list[dict] = []
    total = taken = 0

    for i in range(days - 1, -1, -1):
        day = today - timedelta(days=i)
        slots = schedule_for_day(db, day, include_inactive=True)
        day_total = len(slots)
        day_taken = sum(1 for s in slots if s["taken"])
        # Don't penalise doses later today that simply haven't happened yet.
        if day == today:
            hhmm = datetime.now().strftime("%H:%M")
            day_total = sum(1 for s in slots if s["time"] <= hhmm)
            day_taken = sum(1 for s in slots if s["time"] <= hhmm and s["taken"])
        total += day_total
        taken += day_taken
        series.append(
            {
                "day": day.isoformat(),
                "label": day.strftime("%a"),
                "scheduled": day_total,
                "taken": day_taken,
                "pct": round(day_taken / day_total * 100) if day_total else None,
            }
        )

    pct = round(taken / total * 100, 1) if total else 0.0
    return pct, series


def ending_soon(db: Session, within_days: int = 5) -> list[Medication]:
    today = date.today()
    limit = today + timedelta(days=within_days)
    return (
        db.query(Medication)
        .filter(
            Medication.status == MedicationStatus.active,
            Medication.end_date.isnot(None),
            Medication.end_date >= today,
            Medication.end_date <= limit,
        )
        .order_by(Medication.end_date)
        .all()
    )
