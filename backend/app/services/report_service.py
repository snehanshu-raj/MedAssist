"""Builds the doctor-visit summary from the stored medical record."""
from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy.orm import Session

from ..models import Medication, MedicationStatus, Prescription, SymptomNote
from .schedule_service import adherence


def _jl(value: str | None) -> list:
    try:
        out = json.loads(value or "[]")
        return out if isinstance(out, list) else []
    except (ValueError, TypeError):
        return []


_DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _schedule_phrase(med: Medication) -> str:
    times = _jl(med.times)
    dows = _jl(med.days_of_week)
    when = ", ".join(times) if times else "—"
    if dows:
        when += " on " + ", ".join(_DOW[d] for d in sorted(dows) if 0 <= d < 7)
    return when


def _window(med: Medication) -> str:
    if med.start_date and med.end_date:
        # Inclusive end date: ending today means one day still to take.
        remaining = (med.end_date - date.today()).days + 1
        tail = f" ({remaining} day(s) left)" if remaining > 0 else " (finished)"
        return f"{med.start_date} → {med.end_date}{tail}"
    if med.start_date:
        return f"from {med.start_date} (ongoing)"
    return "—"


def build_report(db: Session, *, patient_name: str | None = None) -> dict:
    """Return a dict with the markdown report plus the structured pieces."""
    meds = db.query(Medication).order_by(Medication.name).all()
    active = [m for m in meds if m.status == MedicationStatus.active]
    completed = [m for m in meds if m.status != MedicationStatus.active]
    prescriptions = (
        db.query(Prescription).order_by(Prescription.uploaded_at.desc()).all()
    )
    notes = (
        db.query(SymptomNote)
        .order_by(SymptomNote.noted_on.desc(), SymptomNote.id.desc())
        .limit(20)
        .all()
    )
    pct, _ = adherence(db, 7)

    name = patient_name or next(
        (p.patient_name for p in prescriptions if p.patient_name), None
    )

    lines: list[str] = []
    lines.append("# Doctor Visit Summary")
    lines.append("")
    lines.append(f"**Prepared:** {datetime.now().strftime('%d %b %Y, %I:%M %p')}")
    if name:
        lines.append(f"**Patient:** {name}")
    lines.append(f"**7-day adherence:** {pct}%")
    lines.append("")

    # ── Current medications ──────────────────────────────────────────────
    lines.append("## Current Medications")
    lines.append("")
    if active:
        lines.append("| Medicine | Dose | Schedule | Course | Purpose | Prescriber |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for m in active:
            lines.append(
                f"| {m.name} | {m.dosage or '—'} | {_schedule_phrase(m)} | {_window(m)} "
                f"| {m.purpose or '—'} | {(m.prescription.doctor_name if m.prescription else None) or '—'} |"
            )
    else:
        lines.append("_No active medications on record._")
    lines.append("")

    # ── Special instructions ─────────────────────────────────────────────
    special = [m for m in active if m.food_relation or m.instructions]
    if special:
        lines.append("## Administration Notes")
        lines.append("")
        for m in special:
            # food_relation is derived from instructions, so they often say the
            # same thing — show each distinct phrase once.
            seen: list[str] = []
            for part in (m.food_relation, m.instructions):
                if part and part.strip().lower() not in {s.lower() for s in seen}:
                    seen.append(part.strip())
            lines.append(f"- **{m.name}** — {' · '.join(seen)}")
        lines.append("")

    # ── Past medications ─────────────────────────────────────────────────
    lines.append("## Past Medications")
    lines.append("")
    if completed:
        for m in completed:
            status = m.status.value if hasattr(m.status, "value") else m.status
            window = f"{m.start_date} → {m.end_date}" if m.start_date and m.end_date else "—"
            lines.append(f"- **{m.name}** {m.dosage or ''} — {status}, {window}")
    else:
        lines.append("_None._")
    lines.append("")

    # ── Prescription history ─────────────────────────────────────────────
    lines.append("## Prescription History")
    lines.append("")
    if prescriptions:
        for p in prescriptions:
            when = p.prescription_date or (p.uploaded_at.date() if p.uploaded_at else None)
            who = " · ".join(x for x in [p.doctor_name, p.hospital] if x) or "Unknown prescriber"
            lines.append(f"- **{when or 'undated'}** — {who} ({len(p.medications)} medicine(s))")
            if p.diagnosis:
                lines.append(f"  - Diagnosis: {p.diagnosis}")
    else:
        lines.append("_No prescriptions uploaded._")
    lines.append("")

    # ── Symptoms ─────────────────────────────────────────────────────────
    if notes:
        lines.append("## Symptoms & Notes")
        lines.append("")
        for n in notes:
            lines.append(f"- **{n.noted_on}** (severity {n.severity}/5) — {n.note}")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(
        "_Generated by MedAssist AI from uploaded prescriptions. "
        "Please verify against original documents._"
    )

    return {
        "generated_at": datetime.now(),
        "markdown": "\n".join(lines),
        "patient_name": name,
        "active_medications": active,
        "completed_medications": completed,
        "prescriptions": prescriptions,
        "symptom_notes": notes,
        "adherence_7d": pct,
    }
