"""Shared helpers for the ADK tool functions.

Every tool opens its own short-lived DB session — tools are called from the
agent runner's event loop and must not share a session across await points.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Medication, Prescription


@contextmanager
def db_session() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def jloads(value: str | None, default: Any = None) -> Any:
    if not value:
        return default if default is not None else []
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return default if default is not None else []


def jdumps(value: Any) -> str:
    return json.dumps(value, default=str)


def csv_ids(value: str | None) -> list[int]:
    """'1, 2,3' -> [1, 2, 3]. Tolerates junk so the LLM can't crash a tool."""
    if not value:
        return []
    out: list[int] = []
    for chunk in str(value).replace(";", ",").split(","):
        chunk = chunk.strip()
        if chunk.isdigit():
            out.append(int(chunk))
    return out


def med_to_dict(med: Medication, *, include_prescription: bool = False) -> dict:
    """Compact medication view handed to the LLM. Keep keys stable and readable."""
    data: dict[str, Any] = {
        "medication_id": med.id,
        "name": med.name,
        "generic_name": med.generic_name,
        "dosage": med.dosage,
        "form": med.form,
        "frequency": med.frequency,
        "doses_per_day": med.frequency_per_day,
        "times": jloads(med.times),
        "days_of_week": jloads(med.days_of_week),
        "duration": med.duration_text,
        "duration_days": med.duration_days,
        "instructions": med.instructions,
        "purpose": med.purpose,
        "food_relation": med.food_relation,
        "start_date": str(med.start_date) if med.start_date else None,
        "end_date": str(med.end_date) if med.end_date else None,
        "status": med.status.value if hasattr(med.status, "value") else med.status,
        "email_reminders": med.email_reminders,
        "on_google_calendar": bool(jloads(med.calendar_event_ids)),
    }
    if med.end_date:
        # end_date is inclusive — a course ending today still has today's
        # doses, so that is 1 day remaining, not 0.
        remaining = (med.end_date - date.today()).days
        data["days_remaining"] = remaining + 1 if remaining >= 0 else 0
        data["finished"] = remaining < 0
    if include_prescription and med.prescription:
        data["prescription_id"] = med.prescription_id
        data["prescribed_by"] = med.prescription.doctor_name
        data["hospital"] = med.prescription.hospital
    return data


def rx_to_dict(rx: Prescription, *, with_meds: bool = True) -> dict:
    data: dict[str, Any] = {
        "prescription_id": rx.id,
        "file": rx.filename,
        "doctor": rx.doctor_name,
        "specialty": rx.doctor_specialty,
        "hospital": rx.hospital,
        "patient": rx.patient_name,
        "date": str(rx.prescription_date) if rx.prescription_date else None,
        "diagnosis": rx.diagnosis,
        "summary": rx.summary,
        "uploaded_at": rx.uploaded_at.isoformat() if rx.uploaded_at else None,
        "status": rx.status.value if hasattr(rx.status, "value") else rx.status,
    }
    if with_meds:
        data["medications"] = [med_to_dict(m) for m in rx.medications]
    return data


def ok(message: str, **extra: Any) -> dict:
    """Standard success envelope. ADK feeds the dict straight back to the LLM."""
    return {"status": "success", "message": message, **extra}


def err(message: str, **extra: Any) -> dict:
    """Standard failure envelope — the LLM reads this and can recover/retry."""
    return {"status": "error", "message": message, **extra}
