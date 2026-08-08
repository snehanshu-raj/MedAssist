"""Tools for the Medication Agent — schedules, calendar and email reminders."""
from __future__ import annotations

from datetime import date, timedelta

from google.adk.tools import ToolContext

from ..config import settings
from ..models import Medication, MedicationStatus, Prescription
from ..services import calendar_service, email_service
from ..services.schedule_service import schedule_for_day
from ..services.settings_store import get_setting, set_setting
from . import schedule_logic as sl
from ._common import csv_ids, db_session, err, jdumps, jloads, med_to_dict, ok


def get_medication_schedule(day_offset: int = 0) -> dict:
    """Get the dose-by-dose medication schedule for a day.

    Args:
        day_offset: 0 for today (default), 1 for tomorrow, -1 for yesterday.
    """
    day = date.today() + timedelta(days=day_offset)
    with db_session() as db:
        slots = schedule_for_day(db, day)
    if not slots:
        return ok(f"Nothing scheduled for {day.isoformat()}.", day=day.isoformat(), schedule=[])
    return ok(
        f"{len(slots)} dose(s) scheduled for {day.isoformat()}.",
        day=day.isoformat(),
        schedule=slots,
    )


def get_medications_for_prescription(prescription_id: int) -> dict:
    """List the medicines stored for one prescription, with their schedules.

    Args:
        prescription_id: Which prescription to look up.
    """
    with db_session() as db:
        rx = db.get(Prescription, prescription_id)
        if not rx:
            return err(f"No prescription with id {prescription_id}.")
        meds = [med_to_dict(m) for m in rx.medications]
    return ok(f"{len(meds)} medicine(s).", prescription_id=prescription_id, medications=meds)


def set_medication_times(medication_id: int, times: str) -> dict:
    """Change the clock times a medicine is taken at.

    Args:
        medication_id: Which medicine to reschedule.
        times: Comma-separated times, 24-hour or with am/pm.
            Examples: "08:00,20:00" or "8am, 2pm, 8pm".
    """
    parsed = [sl.normalise_time(t) for t in str(times).split(",")]
    cleaned = sorted({t for t in parsed if t})
    if not cleaned:
        return err(f'Could not read any time from "{times}". Try a format like "08:00,20:00".')

    with db_session() as db:
        med = db.get(Medication, medication_id)
        if not med:
            return err(f"No medicine with id {medication_id}.")
        med.times = jdumps(cleaned)
        med.frequency_per_day = len(cleaned)
        name = med.name
        stale = jloads(med.calendar_event_ids)
        med.calendar_event_ids = jdumps([])

    if stale:
        calendar_service.delete_events(stale)
        return ok(
            f"{name} is now scheduled at {', '.join(cleaned)}. "
            "Its old calendar events were removed — re-add it to Google Calendar to sync the new times.",
            medication_id=medication_id,
            times=cleaned,
        )
    return ok(f"{name} is now scheduled at {', '.join(cleaned)}.",
              medication_id=medication_id, times=cleaned)


def set_medication_duration(medication_id: int, duration_days: int) -> dict:
    """Set how many days a medicine course runs, recomputing its end date.

    Args:
        medication_id: Which medicine to update.
        duration_days: Number of days in the course (use 0 for ongoing/indefinite).
    """
    with db_session() as db:
        med = db.get(Medication, medication_id)
        if not med:
            return err(f"No medicine with id {medication_id}.")
        start = med.start_date or date.today()
        med.start_date = start
        med.duration_days = duration_days if duration_days > 0 else None
        med.end_date = sl.compute_end_date(start, med.duration_days)
        med.duration_text = f"{duration_days} days" if duration_days > 0 else "ongoing"
        result = med_to_dict(med)
    end_txt = result["end_date"] or "ongoing (no end date)"
    return ok(f"{result['name']} now ends on {end_txt}.", medication=result)


def update_medication_status(medication_id: int, status: str) -> dict:
    """Mark a medicine as active, completed, or stopped.

    Args:
        medication_id: Which medicine to update.
        status: One of "active", "completed", "stopped".
    """
    value = str(status).strip().lower()
    if value not in {s.value for s in MedicationStatus}:
        return err('status must be one of "active", "completed", "stopped".')

    with db_session() as db:
        med = db.get(Medication, medication_id)
        if not med:
            return err(f"No medicine with id {medication_id}.")
        med.status = MedicationStatus(value)
        name = med.name
        stale = jloads(med.calendar_event_ids) if value != "active" else []
        if stale:
            med.calendar_event_ids = jdumps([])
            med.email_reminders = False

    if stale:
        calendar_service.delete_events(stale)
    return ok(f"{name} is now marked {value}.", medication_id=medication_id, status=value)


def add_reminders_to_google_calendar(medication_ids: str = "") -> dict:
    """Create recurring Google Calendar events for medication doses.

    Args:
        medication_ids: Comma-separated medicine ids, e.g. "3,4".
            Leave empty to add every currently active medicine.
    """
    if not calendar_service.is_connected():
        return err(
            "Google Calendar isn't connected yet. Tell the user to open Settings and click "
            "'Connect Google Calendar'. They can also download an .ics file instead, which "
            "imports into any calendar app.",
            needs_action="connect_google_calendar",
            calendar_configured=calendar_service.is_configured(),
        )

    ids = csv_ids(medication_ids)
    with db_session() as db:
        query = db.query(Medication).filter(Medication.status == MedicationStatus.active)
        if ids:
            query = query.filter(Medication.id.in_(ids))
        targets = [(m.id, med_to_dict(m)) for m in query.all()]

    if not targets:
        return err("No matching active medicines to add.")

    added, failed = [], []
    for med_id, payload in targets:
        if payload.get("on_google_calendar"):
            continue  # already synced — don't create duplicates
        result = calendar_service.create_medication_events(payload)
        if result["ok"]:
            with db_session() as db:
                med = db.get(Medication, med_id)
                if med:
                    med.calendar_event_ids = jdumps(result["event_ids"])
            added.append(payload["name"])
        else:
            failed.append({"name": payload["name"], "error": result["error"]})

    if not added and not failed:
        return ok("Those medicines are already on Google Calendar.")
    if failed and not added:
        return err(f"Could not add events: {failed[0]['error']}", failures=failed)
    return ok(
        f"Added {len(added)} medicine(s) to Google Calendar: {', '.join(added)}.",
        added=added,
        failures=failed,
    )


def remove_reminders_from_google_calendar(medication_ids: str = "") -> dict:
    """Delete the Google Calendar events previously created for medicines.

    Args:
        medication_ids: Comma-separated medicine ids. Empty means all medicines.
    """
    ids = csv_ids(medication_ids)
    removed_total, names = 0, []
    with db_session() as db:
        query = db.query(Medication)
        if ids:
            query = query.filter(Medication.id.in_(ids))
        pending = [(m.id, m.name, jloads(m.calendar_event_ids)) for m in query.all()]

    for med_id, name, event_ids in pending:
        if not event_ids:
            continue
        removed_total += calendar_service.delete_events(event_ids)
        names.append(name)
        with db_session() as db:
            med = db.get(Medication, med_id)
            if med:
                med.calendar_event_ids = jdumps([])

    if not names:
        return ok("Nothing to remove — no calendar events were linked.")
    return ok(f"Removed {removed_total} calendar event(s) for: {', '.join(names)}.")


def set_email_reminders(medication_ids: str = "", enabled: bool = True, email: str = "") -> dict:
    """Turn dose-time reminder emails on or off for medicines.

    Args:
        medication_ids: Comma-separated medicine ids. Empty means all active medicines.
        enabled: True to start sending reminder emails, False to stop.
        email: Optionally set/update the address reminders are sent to.
    """
    if email.strip():
        set_setting("reminder_email", email.strip())

    destination = get_setting("reminder_email")
    if enabled and not destination:
        return err(
            "No reminder email address is set. Ask the user which address to use, then call "
            "this tool again with the email argument.",
            needs_action="ask_for_email",
        )

    ids = csv_ids(medication_ids)
    with db_session() as db:
        query = db.query(Medication).filter(Medication.status == MedicationStatus.active)
        if ids:
            query = query.filter(Medication.id.in_(ids))
        meds = query.all()
        if not meds:
            return err("No matching active medicines.")
        for med in meds:
            med.email_reminders = enabled
        names = [m.name for m in meds]

    if not enabled:
        return ok(f"Email reminders turned off for: {', '.join(names)}.")
    if not settings.email_configured:
        return ok(
            f"Email reminders enabled for {', '.join(names)}, but SMTP isn't configured yet, "
            "so nothing can actually be delivered. Tell the user to add SMTP_USER and "
            "SMTP_PASSWORD to backend/.env.",
            delivery_blocked=True,
            recipient=destination,
        )
    return ok(
        f"Email reminders enabled for {', '.join(names)}. Reminders go to {destination}.",
        recipient=destination,
        medications=names,
    )


def send_test_reminder_email(email: str = "") -> dict:
    """Send a test email so the user can confirm reminders will arrive.

    Args:
        email: Address to test. Empty uses the saved reminder address.
    """
    result = email_service.send_email(
        "MedAssist AI — test reminder", email_service.test_email_html(), to=email or None
    )
    if result["ok"]:
        return ok(f"Test email sent to {result['to']}.")
    return err(f"Could not send the test email: {result['error']}")


def get_reminder_settings() -> dict:
    """Check how reminders are currently configured (email address, SMTP, calendar)."""
    return ok(
        "Current reminder configuration.",
        reminder_email=get_setting("reminder_email") or None,
        smtp_configured=settings.email_configured,
        google_calendar_connected=calendar_service.is_connected(),
        google_calendar_configured=calendar_service.is_configured(),
        timezone=get_setting("timezone"),
    )


def build_schedule_for_prescription(prescription_id: int, tool_context: ToolContext = None) -> dict:
    """Recompute dose times and end dates for every medicine on a prescription.

    Use this right after a prescription is extracted, to turn the free-text
    frequency and duration into a concrete schedule.

    Args:
        prescription_id: The prescription whose schedule should be built.
    """
    with db_session() as db:
        rx = db.get(Prescription, prescription_id)
        if not rx:
            return err(f"No prescription with id {prescription_id}.")
        if not rx.medications:
            return err(f"Prescription {prescription_id} has no medicines stored yet.")

        start_default = rx.prescription_date or date.today()
        built = []
        for med in rx.medications:
            per_day, dows = sl.parse_frequency(med.frequency, med.instructions)
            days = med.duration_days or sl.parse_duration_days(med.duration_text, med.instructions)
            med.frequency_per_day = per_day
            med.days_of_week = jdumps(dows)
            if not jloads(med.times):
                med.times = jdumps(sl.suggest_times(per_day, med.frequency, med.instructions))
            med.duration_days = days
            med.start_date = med.start_date or start_default
            med.end_date = sl.compute_end_date(med.start_date, days)
            if not med.food_relation:
                med.food_relation = sl.detect_food_relation(
                    f"{med.frequency or ''} {med.instructions or ''}"
                )
            db.flush()
            built.append(med_to_dict(med))

    if tool_context is not None:
        tool_context.state["active_prescription_id"] = prescription_id

    return ok(
        f"Schedule built for {len(built)} medicine(s).",
        prescription_id=prescription_id,
        medications=built,
    )


MEDICATION_TOOLS = [
    build_schedule_for_prescription,
    get_medication_schedule,
    get_medications_for_prescription,
    set_medication_times,
    set_medication_duration,
    update_medication_status,
    add_reminders_to_google_calendar,
    remove_reminders_from_google_calendar,
    set_email_reminders,
    send_test_reminder_email,
    get_reminder_settings,
]
