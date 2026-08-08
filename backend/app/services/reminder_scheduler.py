"""Background job that emails dose reminders at the scheduled times."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from ..database import SessionLocal
from ..models import DoseLog, Medication, MedicationStatus, ReminderLog
from . import email_service
from .schedule_service import refresh_statuses, schedule_for_day

log = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None

# A reminder still fires if the worker was briefly down, but never more than
# this far past its slot — nobody wants a 9am reminder at 4pm.
GRACE_MINUTES = 20


def _due_slots(now: datetime) -> dict[str, list[dict]]:
    """Group doses due right now by their time slot, skipping already-sent ones."""
    today = now.date()
    current = now.strftime("%H:%M")
    # Clamp instead of wrapping: just after midnight, `now - 20min` lands on the
    # previous day, and a naive "23:4x" <= slot <= "00:0x" string compare is
    # never true — so 00:00–00:19 doses never fired.
    earliest_dt = now - timedelta(minutes=GRACE_MINUTES)
    earliest = "00:00" if earliest_dt.date() != today else earliest_dt.strftime("%H:%M")

    grouped: dict[str, list[dict]] = {}
    db = SessionLocal()
    try:
        opted_in = {
            m.id
            for m in db.query(Medication).filter(
                Medication.status == MedicationStatus.active,
                Medication.email_reminders.is_(True),
            )
        }
        if not opted_in:
            return {}

        # Only a *successful* send suppresses a retry. Recording failures as
        # "already sent" meant one SMTP hiccup silently killed that dose's
        # reminder for the whole day.
        already = {
            (r.medication_id, r.scheduled_time)
            for r in db.query(ReminderLog).filter(
                ReminderLog.scheduled_date == today,
                ReminderLog.channel == "email",
                ReminderLog.ok.is_(True),
            )
        }

        for slot in schedule_for_day(db, today):
            if slot["medication_id"] not in opted_in:
                continue
            if not (earliest <= slot["time"] <= current):
                continue
            if (slot["medication_id"], slot["time"]) in already:
                continue
            grouped.setdefault(slot["time"], []).append(slot)
    finally:
        db.close()
    return grouped


def _record(medication_id: int, day: date, slot_time: str, ok: bool, detail: str) -> None:
    db = SessionLocal()
    try:
        db.add(
            ReminderLog(
                medication_id=medication_id,
                scheduled_date=day,
                scheduled_time=slot_time,
                channel="email",
                ok=ok,
                detail=detail[:400],
            )
        )
        db.commit()
    finally:
        db.close()


def run_due_reminders(now: datetime | None = None) -> dict:
    """Send any reminder emails that are due. Returns a small summary."""
    now = now or datetime.now()
    sent = failed = 0

    for slot_time, items in _due_slots(now).items():
        label = _format_time(slot_time)
        result = email_service.send_email(
            subject=f"💊 {label} — {_subject_names(items)}",
            html=email_service.dose_reminder_html(items, label),
        )
        for slot in items:
            _record(
                slot["medication_id"],
                now.date(),
                slot_time,
                result["ok"],
                result.get("error") or f"sent to {result.get('to', '')}",
            )
        if result["ok"]:
            sent += len(items)
            log.info("Reminder sent for %s (%d medicine(s))", slot_time, len(items))
        else:
            failed += len(items)
            log.warning("Reminder failed for %s: %s", slot_time, result.get("error"))

    result = {"sent": sent, "failed": failed, "checked_at": now.isoformat()}
    if sent == 0 and failed == 0:
        # "0 sent" on its own reads like a failure. Say why nothing went out.
        result["reason"] = _why_nothing_due(now)
    return result


def _why_nothing_due(now: datetime) -> str:
    """Explain an empty sweep: usually just that no dose is due yet."""
    db = SessionLocal()
    try:
        opted_in = (
            db.query(Medication)
            .filter(
                Medication.status == MedicationStatus.active,
                Medication.email_reminders.is_(True),
            )
            .count()
        )
        if not opted_in:
            return "No active medicine has email reminders switched on."

        current = now.strftime("%H:%M")
        upcoming = sorted(
            {s["time"] for s in schedule_for_day(db, now.date()) if s["time"] > current}
        )
    finally:
        db.close()

    if upcoming:
        return (
            f"Nothing is due right now. The next dose is at {upcoming[0]}, and the "
            f"worker will email then as long as the server is running."
        )
    return "No doses left today. The next reminder will be tomorrow."


def _subject_names(items: list[dict]) -> str:
    names = [i["medication"] for i in items]
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return f"{names[0]} and {len(names) - 1} more"


def _format_time(hhmm: str) -> str:
    try:
        return datetime.strptime(hhmm, "%H:%M").strftime("%-I:%M %p")
    except ValueError:
        try:  # Windows uses a different padding flag
            return datetime.strptime(hhmm, "%H:%M").strftime("%#I:%M %p")
        except ValueError:
            return hhmm


def _tick() -> None:
    try:
        run_due_reminders()
    except Exception:  # noqa: BLE001 — a scheduler job must never die
        log.exception("Reminder tick failed")


def _daily_maintenance() -> None:
    """Retire finished courses and prune old dose/reminder rows."""
    db = SessionLocal()
    try:
        changed = refresh_statuses(db)
        cutoff = date.today() - timedelta(days=120)
        db.query(ReminderLog).filter(ReminderLog.scheduled_date < cutoff).delete()
        db.query(DoseLog).filter(DoseLog.scheduled_date < cutoff).delete()
        db.commit()
        if changed:
            log.info("Marked %d medication(s) completed", changed)
    except Exception:  # noqa: BLE001
        log.exception("Daily maintenance failed")
        db.rollback()
    finally:
        db.close()


def start() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(_tick, "interval", minutes=1, id="dose-reminders", max_instances=1)
    _scheduler.add_job(_daily_maintenance, "cron", hour=0, minute=5, id="maintenance")
    _scheduler.start()
    _daily_maintenance()
    log.info("Reminder scheduler started (checks every minute)")


def stop() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
