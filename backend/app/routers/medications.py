"""Medications, daily schedule, dose logging and the dashboard summary."""
from __future__ import annotations

import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..agents._common import med_to_dict
from ..agents.schedule_logic import compute_end_date, normalise_time
from ..database import get_db
from ..models import DoseLog, Medication, MedicationStatus, Prescription
from ..schemas import (
    DashboardStats,
    DaySchedule,
    DoseLogIn,
    MedicationOut,
    MedicationUpdate,
    PrescriptionListOut,
    ScheduleSlot,
)
from ..services import calendar_service
from ..services.schedule_service import (
    adherence,
    ending_soon,
    next_dose,
    refresh_statuses,
    schedule_for_day,
    schedule_range,
)

router = APIRouter(prefix="/api", tags=["medications"])


# ── Medications ──────────────────────────────────────────────────────────────

@router.get("/medications", response_model=list[MedicationOut])
def list_medications(
    status: str | None = Query(None, pattern="^(active|completed|stopped)$"),
    db: Session = Depends(get_db),
) -> list[Medication]:
    refresh_statuses(db)
    query = db.query(Medication)
    if status:
        query = query.filter(Medication.status == MedicationStatus(status))
    return query.order_by(Medication.status, Medication.name).all()


@router.patch("/medications/{medication_id}", response_model=MedicationOut)
def update_medication(
    medication_id: int, payload: MedicationUpdate, db: Session = Depends(get_db)
) -> Medication:
    med = db.get(Medication, medication_id)
    if not med:
        raise HTTPException(404, "Medication not found.")

    data = payload.model_dump(exclude_unset=True)

    if "times" in data and data["times"] is not None:
        cleaned = sorted({t for t in (normalise_time(x) for x in data["times"]) if t})
        if not cleaned:
            raise HTTPException(400, "No valid times supplied.")
        med.times = json.dumps(cleaned)
        med.frequency_per_day = len(cleaned)
        data.pop("times")

    if "days_of_week" in data and data["days_of_week"] is not None:
        med.days_of_week = json.dumps(sorted({int(d) % 7 for d in data["days_of_week"]}))
        data.pop("days_of_week")

    # Pop status unconditionally so a falsy-but-present value (notably "")
    # can never fall through to the generic setter below — writing '' into the
    # enum column poisons the row and 500s every later read of it.
    if "status" in data:
        raw_status = data.pop("status")
        if raw_status is not None:
            try:
                med.status = MedicationStatus(raw_status)
            except ValueError as exc:
                raise HTTPException(
                    400, "status must be active, completed or stopped."
                ) from exc

    # `exclude_unset` already dropped absent fields, so a None that survives is
    # an explicit "clear this" — skipping them made duration impossible to
    # unset, stranding a stale end_date on an ongoing medicine.
    never_null = {"name"}
    for field, value in data.items():
        if value is None and field in never_null:
            continue
        setattr(med, field, value)

    # Keep the end date consistent whenever the course window changes.
    if "duration_days" in data or "start_date" in data:
        med.start_date = med.start_date or date.today()
        med.end_date = compute_end_date(med.start_date, med.duration_days)

    db.commit()
    db.refresh(med)
    return med


@router.delete("/medications/{medication_id}", status_code=204)
def delete_medication(medication_id: int, db: Session = Depends(get_db)) -> None:
    med = db.get(Medication, medication_id)
    if not med:
        raise HTTPException(404, "Medication not found.")
    try:
        events = json.loads(med.calendar_event_ids or "[]")
    except json.JSONDecodeError:
        events = []
    if events:
        calendar_service.delete_events(events)
    db.delete(med)
    db.commit()


# ── Schedule ─────────────────────────────────────────────────────────────────

@router.get("/schedule", response_model=list[DaySchedule])
def get_schedule(
    start: date | None = Query(None),
    days: int = Query(1, ge=1, le=31),
    db: Session = Depends(get_db),
) -> list[dict]:
    refresh_statuses(db)
    return schedule_range(db, start or date.today(), days)


@router.get("/schedule/next", response_model=ScheduleSlot | None)
def get_next_dose(db: Session = Depends(get_db)) -> dict | None:
    return next_dose(db)


@router.post("/doses", response_model=ScheduleSlot)
def log_dose(payload: DoseLogIn, db: Session = Depends(get_db)) -> dict:
    """Mark a dose taken or not taken (idempotent per medicine/date/time)."""
    med = db.get(Medication, payload.medication_id)
    if not med:
        raise HTTPException(404, "Medication not found.")
    slot = normalise_time(payload.scheduled_time)
    if not slot:
        raise HTTPException(400, f"Invalid time '{payload.scheduled_time}'.")

    existing = (
        db.query(DoseLog)
        .filter(
            DoseLog.medication_id == payload.medication_id,
            DoseLog.scheduled_date == payload.scheduled_date,
            DoseLog.scheduled_time == slot,
        )
        .first()
    )
    if existing:
        existing.taken = payload.taken
        row = existing
    else:
        row = DoseLog(
            medication_id=payload.medication_id,
            scheduled_date=payload.scheduled_date,
            scheduled_time=slot,
            taken=payload.taken,
        )
        db.add(row)
    db.commit()
    db.refresh(row)

    return {
        "time": slot,
        "medication_id": med.id,
        "medication": med.name,
        "dosage": med.dosage,
        "food_relation": med.food_relation,
        "instructions": med.instructions,
        "taken": row.taken,
        "dose_log_id": row.id,
    }


# ── Google Calendar sync ─────────────────────────────────────────────────────
# Direct endpoints so the calendar works without an LLM key. The Medication
# Agent can do this too, but requiring a chat turn to press a button is silly.

@router.post("/calendar/sync")
def calendar_sync(db: Session = Depends(get_db)) -> dict:
    """Push every active medicine to Google Calendar, skipping ones already there."""
    if not calendar_service.is_connected():
        raise HTTPException(
            409,
            "Google Calendar isn't connected. Open Settings and click "
            "'Connect Google Calendar' first.",
        )

    meds = (
        db.query(Medication).filter(Medication.status == MedicationStatus.active).all()
    )
    if not meds:
        raise HTTPException(404, "No active medications to add.")

    added: list[str] = []
    skipped: list[str] = []
    failed: list[dict] = []

    for med in meds:
        payload = med_to_dict(med)
        if payload["on_google_calendar"]:
            skipped.append(med.name)
            continue
        result = calendar_service.create_medication_events(payload)
        if result["ok"]:
            med.calendar_event_ids = json.dumps(result["event_ids"])
            added.append(med.name)
        else:
            failed.append({"name": med.name, "error": result["error"]})
    db.commit()

    if failed and not added:
        raise HTTPException(502, failed[0]["error"])
    return {"added": added, "skipped": skipped, "failed": failed}


@router.post("/medications/{medication_id}/calendar", response_model=MedicationOut)
def add_medication_to_calendar(
    medication_id: int, db: Session = Depends(get_db)
) -> Medication:
    """Create recurring Google Calendar events for one medicine."""
    med = db.get(Medication, medication_id)
    if not med:
        raise HTTPException(404, "Medication not found.")
    if not calendar_service.is_connected():
        raise HTTPException(
            409,
            "Google Calendar isn't connected. Open Settings and click "
            "'Connect Google Calendar' first.",
        )

    payload = med_to_dict(med)
    if payload["on_google_calendar"]:
        return med  # already synced — don't create duplicates

    result = calendar_service.create_medication_events(payload)
    if not result["ok"]:
        raise HTTPException(502, result["error"])

    med.calendar_event_ids = json.dumps(result["event_ids"])
    db.commit()
    db.refresh(med)
    return med


@router.delete("/medications/{medication_id}/calendar", response_model=MedicationOut)
def remove_medication_from_calendar(
    medication_id: int, db: Session = Depends(get_db)
) -> Medication:
    """Delete this medicine's Google Calendar events."""
    med = db.get(Medication, medication_id)
    if not med:
        raise HTTPException(404, "Medication not found.")
    try:
        events = json.loads(med.calendar_event_ids or "[]")
    except json.JSONDecodeError:
        events = []
    if events:
        calendar_service.delete_events(events)
    med.calendar_event_ids = json.dumps([])
    db.commit()
    db.refresh(med)
    return med


@router.get("/schedule/export.ics")
def export_ics(db: Session = Depends(get_db)) -> Response:
    """Download the whole active schedule as .ics — works with any calendar app."""
    meds = [
        med_to_dict(m)
        for m in db.query(Medication).filter(Medication.status == MedicationStatus.active).all()
    ]
    if not meds:
        raise HTTPException(404, "No active medications to export.")
    return Response(
        content=calendar_service.build_ics(meds),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="medassist-schedule.ics"'},
    )


# ── Dashboard ────────────────────────────────────────────────────────────────

@router.get("/dashboard", response_model=DashboardStats)
def dashboard(db: Session = Depends(get_db)) -> DashboardStats:
    refresh_statuses(db)
    today = date.today()
    slots = schedule_for_day(db, today)
    pct, series = adherence(db, 7)

    meds = db.query(Medication).all()
    active = [m for m in meds if m.status == MedicationStatus.active]
    completed = [m for m in meds if m.status != MedicationStatus.active]

    recent = (
        db.query(Prescription).order_by(Prescription.uploaded_at.desc()).limit(5).all()
    )
    upcoming = next_dose(db)

    return DashboardStats(
        total_prescriptions=db.query(Prescription).count(),
        active_medications=len(active),
        completed_medications=len(completed),
        doses_today=len(slots),
        doses_taken_today=sum(1 for s in slots if s["taken"]),
        adherence_7d=pct,
        next_dose=ScheduleSlot(**upcoming) if upcoming else None,
        ending_soon=[MedicationOut.model_validate(m) for m in ending_soon(db, 5)],
        recent_uploads=[PrescriptionListOut.model_validate(p) for p in recent],
        adherence_series=series,
    )


@router.get("/timeline")
def timeline(db: Session = Depends(get_db)) -> list[dict]:
    """Chronological medical history for the records page."""
    events: list[dict] = []
    for rx in db.query(Prescription).order_by(Prescription.uploaded_at.desc()).all():
        events.append(
            {
                "kind": "prescription",
                "date": (rx.prescription_date or rx.uploaded_at.date()).isoformat(),
                "title": rx.doctor_name or "Prescription",
                "subtitle": rx.hospital or rx.diagnosis or rx.filename,
                "prescription_id": rx.id,
                "medications": [m.name for m in rx.medications],
                "status": rx.status.value if hasattr(rx.status, "value") else rx.status,
            }
        )
    for med in (
        db.query(Medication)
        .filter(Medication.end_date.isnot(None), Medication.end_date >= date.today() - timedelta(days=60))
        .all()
    ):
        events.append(
            {
                "kind": "course_end",
                "date": med.end_date.isoformat(),
                "title": f"{med.name} course ends",
                "subtitle": med.dosage or "",
                "medication_id": med.id,
                "status": med.status.value if hasattr(med.status, "value") else med.status,
            }
        )
    events.sort(key=lambda e: e["date"], reverse=True)
    return events
