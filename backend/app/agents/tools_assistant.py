"""Tools for the Assistant Agent — questions, records search and reporting."""
from __future__ import annotations

from datetime import date

from sqlalchemy import or_

from ..models import Medication, MedicationStatus, Prescription, SymptomNote
from ..services import email_service
from ..services.report_service import build_report
from ..services.schedule_service import adherence, ending_soon
from ._common import db_session, err, med_to_dict, ok, rx_to_dict


def get_active_medications() -> dict:
    """List every medicine the user is currently taking, with dose and schedule.

    This is the right tool for "what am I taking right now?".
    """
    with db_session() as db:
        meds = (
            db.query(Medication)
            .filter(Medication.status == MedicationStatus.active)
            .order_by(Medication.name)
            .all()
        )
        items = [med_to_dict(m, include_prescription=True) for m in meds]
    if not items:
        return ok("No active medications on record. The user hasn't uploaded a prescription yet, "
                  "or all courses have finished.", medications=[])
    return ok(f"{len(items)} active medicine(s).", medications=items)


def get_medication_history(include_active: bool = False) -> dict:
    """List finished or stopped medicines from the user's history.

    Args:
        include_active: Set True to include currently active medicines too.
    """
    with db_session() as db:
        query = db.query(Medication)
        if not include_active:
            query = query.filter(Medication.status != MedicationStatus.active)
        meds = query.order_by(Medication.end_date.desc().nullslast(), Medication.name).all()
        items = [med_to_dict(m, include_prescription=True) for m in meds]
    return ok(f"{len(items)} medicine(s) in history.", medications=items)


def find_medication(name: str) -> dict:
    """Look up a specific medicine by name across all prescriptions.

    Answers "when does X end?", "who prescribed X?", "what is X for?".

    Args:
        name: All or part of the medicine name, e.g. "metformin".
    """
    needle = f"%{name.strip()}%"
    with db_session() as db:
        meds = (
            db.query(Medication)
            .filter(or_(Medication.name.ilike(needle), Medication.generic_name.ilike(needle)))
            .order_by(Medication.status, Medication.name)
            .all()
        )
        items = [med_to_dict(m, include_prescription=True) for m in meds]
    if not items:
        return err(
            f'No medicine matching "{name}" is on record. '
            "Tell the user it isn't in their uploaded prescriptions."
        )
    return ok(f'{len(items)} match(es) for "{name}".', medications=items)


def search_prescriptions(query: str = "", limit: int = 10) -> dict:
    """Search stored prescriptions by doctor, hospital, diagnosis or medicine name.

    Args:
        query: Free text to match. Empty returns the most recent prescriptions.
        limit: Maximum results (default 10).
    """
    with db_session() as db:
        q = db.query(Prescription)
        term = query.strip()
        if term:
            needle = f"%{term}%"
            matched_ids = [
                row[0]
                for row in db.query(Medication.prescription_id)
                .filter(or_(Medication.name.ilike(needle), Medication.generic_name.ilike(needle)))
                .all()
            ]
            conditions = [
                Prescription.doctor_name.ilike(needle),
                Prescription.hospital.ilike(needle),
                Prescription.diagnosis.ilike(needle),
                Prescription.patient_name.ilike(needle),
                Prescription.summary.ilike(needle),
                Prescription.raw_text.ilike(needle),
            ]
            if matched_ids:
                conditions.append(Prescription.id.in_(matched_ids))
            q = q.filter(or_(*conditions))
        rows = (
            q.order_by(Prescription.uploaded_at.desc()).limit(max(1, min(limit, 50))).all()
        )
        items = [rx_to_dict(r) for r in rows]
    label = f'matching "{query}"' if query.strip() else "on record"
    if not items:
        return ok(f"No prescriptions {label}.", prescriptions=[])
    return ok(f"{len(items)} prescription(s) {label}.", prescriptions=items)


def get_latest_prescription() -> dict:
    """Get the most recently uploaded prescription in full."""
    with db_session() as db:
        rx = db.query(Prescription).order_by(Prescription.uploaded_at.desc()).first()
        if not rx:
            return ok("No prescriptions have been uploaded yet.", prescription=None)
        data = rx_to_dict(rx)
    return ok("Latest prescription.", prescription=data)


def get_prescription_details(prescription_id: int) -> dict:
    """Get one prescription in full, including all its medicines.

    Args:
        prescription_id: Which prescription to fetch.
    """
    with db_session() as db:
        rx = db.get(Prescription, prescription_id)
        if not rx:
            return err(f"No prescription with id {prescription_id}.")
        data = rx_to_dict(rx)
    return ok("Prescription found.", prescription=data)


def get_courses_ending_soon(within_days: int = 7) -> dict:
    """Find medicine courses finishing within the next few days.

    Args:
        within_days: Look-ahead window in days (default 7).
    """
    with db_session() as db:
        meds = ending_soon(db, within_days)
        items = [med_to_dict(m) for m in meds]
    if not items:
        return ok(f"No courses end in the next {within_days} days.", medications=[])
    return ok(f"{len(items)} course(s) ending within {within_days} days.", medications=items)


def get_adherence_summary(days: int = 7) -> dict:
    """How consistently the user has been taking their medicine.

    Args:
        days: Window to measure, in days (default 7).
    """
    with db_session() as db:
        pct, series = adherence(db, max(1, min(days, 30)))
    return ok(f"{pct}% adherence over the last {days} days.", adherence_pct=pct, daily=series)


def add_symptom_note(note: str, severity: int = 3) -> dict:
    """Record a symptom or side effect the user mentions, for the doctor report.

    Args:
        note: What the user described, in their own words.
        severity: How bad it is on a 1 (mild) to 5 (severe) scale.
    """
    text = note.strip()
    if not text:
        return err("The note is empty.")
    clamped = max(1, min(int(severity), 5))
    with db_session() as db:
        row = SymptomNote(note=text, severity=clamped, noted_on=date.today())
        db.add(row)
        db.flush()
        note_id = row.id
    return ok(
        f"Noted — recorded for the next doctor visit (severity {clamped}/5).",
        note_id=note_id,
    )


def list_symptom_notes(limit: int = 20) -> dict:
    """List symptoms and side effects the user has logged.

    Args:
        limit: Maximum notes to return (default 20).
    """
    with db_session() as db:
        rows = (
            db.query(SymptomNote)
            .order_by(SymptomNote.noted_on.desc(), SymptomNote.id.desc())
            .limit(max(1, min(limit, 100)))
            .all()
        )
        items = [
            {"note_id": n.id, "date": str(n.noted_on), "severity": n.severity, "note": n.note}
            for n in rows
        ]
    return ok(f"{len(items)} note(s).", notes=items)


def generate_doctor_visit_report() -> dict:
    """Build the shareable doctor-visit summary of the whole medical record.

    Returns the report as markdown. Present the key points to the user in chat
    and tell them the full report is on the Reports page.
    """
    with db_session() as db:
        report = build_report(db)
        markdown = report["markdown"]
        counts = {
            "active": len(report["active_medications"]),
            "past": len(report["completed_medications"]),
            "prescriptions": len(report["prescriptions"]),
            "symptom_notes": len(report["symptom_notes"]),
        }
    return ok("Doctor visit report generated.", report_markdown=markdown, counts=counts)


def email_doctor_visit_report(email: str = "") -> dict:
    """Email the doctor-visit summary to the user.

    Args:
        email: Destination address. Empty uses the saved reminder address.
    """
    with db_session() as db:
        markdown = build_report(db)["markdown"]
    result = email_service.send_email(
        "MedAssist AI — your doctor visit summary",
        email_service.report_html(markdown),
        to=email or None,
    )
    if result["ok"]:
        return ok(f"Report emailed to {result['to']}.")
    return err(f"Could not email the report: {result['error']}")


ASSISTANT_TOOLS = [
    get_active_medications,
    get_medication_history,
    find_medication,
    search_prescriptions,
    get_latest_prescription,
    get_prescription_details,
    get_courses_ending_soon,
    get_adherence_summary,
    add_symptom_note,
    list_symptom_notes,
    generate_doctor_visit_report,
    email_doctor_visit_report,
]
