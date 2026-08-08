"""Tools for the Document Agent — reading prescriptions into structured records."""
from __future__ import annotations

import json
from datetime import date

from google.adk.tools import ToolContext

from ..models import Medication, MedicationStatus, Prescription, ProcessingStatus
from . import schedule_logic as sl
from ._common import db_session, err, jdumps, ok, rx_to_dict


def save_prescription_details(
    prescription_id: int,
    medications_json: str,
    doctor_name: str = "",
    doctor_specialty: str = "",
    hospital: str = "",
    patient_name: str = "",
    prescription_date: str = "",
    diagnosis: str = "",
    summary: str = "",
    tool_context: ToolContext = None,
) -> dict:
    """Save everything read off a prescription image/PDF into the medical record.

    Call this exactly once per prescription, after you have read the document.
    Leave a string empty if the prescription does not show that field — never
    invent a value.

    Args:
        prescription_id: The id of the prescription being processed.
        medications_json: A JSON array string of the prescribed medicines. Each
            object supports the keys: "name" (required), "generic_name",
            "dosage" (e.g. "500 mg"), "form" (tablet/capsule/syrup/injection),
            "frequency" (verbatim, e.g. "twice daily" / "1-0-1" / "BD"),
            "duration" (verbatim, e.g. "5 days"), "instructions" (verbatim,
            e.g. "after food"), and "purpose" (what the medicine treats).
            Example: '[{"name":"Metformin","dosage":"500 mg","frequency":"twice daily","duration":"30 days","instructions":"after food","purpose":"Type 2 diabetes"}]'
        doctor_name: Prescribing doctor's name, if printed.
        doctor_specialty: The doctor's specialty, if printed.
        hospital: Hospital or clinic name, if printed.
        patient_name: Patient's name, if printed.
        prescription_date: Date on the prescription, ideally YYYY-MM-DD.
        diagnosis: The diagnosis or complaint, if printed.
        summary: One or two plain-English sentences describing this prescription.

    Returns:
        A dict with the saved medication ids, or an error to correct and retry.
    """
    # The parameter is declared as a string, but models frequently send the
    # actual array or object instead. json.loads() raises TypeError on those,
    # and ADK re-raises tool exceptions — which would kill the whole upload
    # turn instead of letting the agent correct itself.
    if isinstance(medications_json, (list, dict)):
        parsed = medications_json
    else:
        try:
            parsed = json.loads(medications_json) if medications_json else []
        except (TypeError, ValueError) as exc:
            return err(
                f"medications_json could not be parsed ({exc}). "
                "Send a JSON array string, e.g. '[{\"name\":\"Metformin\"}]'."
            )
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return err("medications_json must be a JSON array of medicine objects.")

    with db_session() as db:
        rx = db.get(Prescription, prescription_id)
        if not rx:
            return err(f"No prescription with id {prescription_id}.")

        rx.doctor_name = doctor_name.strip() or None
        rx.doctor_specialty = doctor_specialty.strip() or None
        rx.hospital = hospital.strip() or None
        rx.patient_name = patient_name.strip() or None
        rx.prescription_date = sl.parse_date(prescription_date)
        rx.diagnosis = diagnosis.strip() or None
        rx.summary = summary.strip() or None

        # Re-processing an existing prescription replaces its medications.
        for old in list(rx.medications):
            db.delete(old)
        db.flush()

        start = rx.prescription_date or date.today()
        saved: list[dict] = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue

            frequency = str(item.get("frequency") or "").strip() or None
            duration = str(item.get("duration") or "").strip() or None
            instructions = str(item.get("instructions") or "").strip() or None

            per_day, dows = sl.parse_frequency(frequency, instructions)
            days = sl.parse_duration_days(duration, instructions)

            med = Medication(
                prescription_id=rx.id,
                name=name,
                generic_name=str(item.get("generic_name") or "").strip() or None,
                dosage=str(item.get("dosage") or "").strip() or None,
                form=str(item.get("form") or "").strip() or None,
                frequency=frequency,
                frequency_per_day=per_day,
                times=jdumps(sl.suggest_times(per_day, frequency, instructions)),
                days_of_week=jdumps(dows),
                duration_text=duration,
                duration_days=days,
                instructions=instructions,
                purpose=str(item.get("purpose") or "").strip() or None,
                food_relation=sl.detect_food_relation(f"{frequency or ''} {instructions or ''}"),
                start_date=start,
                end_date=sl.compute_end_date(start, days),
                status=MedicationStatus.active,
            )
            db.add(med)
            db.flush()
            saved.append({"medication_id": med.id, "name": med.name, "dosage": med.dosage})

        rx.status = ProcessingStatus.completed if saved else ProcessingStatus.failed
        if not saved:
            rx.error = "No medicines could be read from this document."
        db.flush()
        # The rows above were inserted by prescription_id, not appended to the
        # relationship, so rx.medications still holds the pre-delete list.
        # Expire it or the agent gets handed a stale medication list.
        db.expire(rx, ["medications"])
        payload = rx_to_dict(rx)

    if tool_context is not None:
        tool_context.state["active_prescription_id"] = prescription_id
        tool_context.state["last_extraction"] = payload

    if not saved:
        return err(
            "Saved the prescription header but found no medicines. If the image is "
            "readable, look again for a medicines table; otherwise tell the user "
            "the scan is too unclear.",
            prescription_id=prescription_id,
        )
    return ok(
        f"Saved {len(saved)} medicine(s) from prescription {prescription_id}.",
        prescription_id=prescription_id,
        medications=saved,
        prescription=payload,
    )


def record_unreadable_document(prescription_id: int, reason: str) -> dict:
    """Mark a prescription as unreadable when the scan genuinely cannot be read.

    Only use this after honestly trying to read the document.

    Args:
        prescription_id: The prescription that could not be read.
        reason: A short, user-facing explanation (e.g. "the photo is too blurry
            to read the medicine names").
    """
    with db_session() as db:
        rx = db.get(Prescription, prescription_id)
        if not rx:
            return err(f"No prescription with id {prescription_id}.")
        rx.status = ProcessingStatus.failed
        rx.error = reason
    return ok(f"Prescription {prescription_id} marked unreadable.", reason=reason)


def get_prescription_document(prescription_id: int) -> dict:
    """Look up what is already stored for one prescription.

    Use this to check whether a document was already processed before redoing
    the work.

    Args:
        prescription_id: The prescription to inspect.
    """
    with db_session() as db:
        rx = db.get(Prescription, prescription_id)
        if not rx:
            return err(f"No prescription with id {prescription_id}.")
        data = rx_to_dict(rx)
        data["raw_text"] = (rx.raw_text or "")[:4000]
    return ok("Prescription found.", prescription=data)


def list_uploaded_documents(limit: int = 10) -> dict:
    """List recently uploaded prescription documents, newest first.

    Args:
        limit: How many to return (default 10).
    """
    with db_session() as db:
        rows = (
            db.query(Prescription)
            .order_by(Prescription.uploaded_at.desc())
            .limit(max(1, min(limit, 50)))
            .all()
        )
        items = [rx_to_dict(r, with_meds=False) for r in rows]
    return ok(f"{len(items)} upload(s).", uploads=items)


DOCUMENT_TOOLS = [
    save_prescription_details,
    record_unreadable_document,
    get_prescription_document,
    list_uploaded_documents,
]
