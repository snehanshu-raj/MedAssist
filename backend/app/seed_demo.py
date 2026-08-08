"""Seed (or clear) realistic demo data — no API key or LLM calls needed.

    python -m app.seed_demo          # add a demo prescription
    python -m app.seed_demo --clear  # wipe ALL data

Useful for exploring the UI before you have a Gemini key, and for demos where
you don't want to depend on the network. It writes through the same tools the
Document and Medication agents call, so the result is identical to a real run.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, timedelta

from .agents.tools_document import save_prescription_details
from .agents.tools_medication import build_schedule_for_prescription
from .database import SessionLocal, init_db
from .models import (
    ChatMessage,
    DoseLog,
    Medication,
    Prescription,
    ProcessingStatus,
    ReminderLog,
    SymptomNote,
)

DEMO_MEDS = [
    {
        "name": "Metformin",
        "generic_name": "Metformin hydrochloride",
        "dosage": "500 mg",
        "form": "tablet",
        "frequency": "1-0-1",
        "duration": "30 days",
        "instructions": "after food",
        "purpose": "Type 2 diabetes — helps control blood sugar",
    },
    {
        "name": "Amoxicillin",
        "dosage": "500 mg",
        "form": "capsule",
        "frequency": "every 8 hours",
        "duration": "5 days",
        "instructions": "complete the full course",
        "purpose": "Bacterial throat infection",
    },
    {
        "name": "Vitamin D3",
        "dosage": "60000 IU",
        "form": "sachet",
        "frequency": "once weekly on Sunday",
        "duration": "8 weeks",
        "instructions": "with milk after breakfast",
        "purpose": "Vitamin D deficiency",
    },
]


def clear() -> None:
    db = SessionLocal()
    try:
        for model in (DoseLog, ReminderLog, Medication, Prescription, SymptomNote, ChatMessage):
            db.query(model).delete()
        db.commit()
        print("Cleared all prescriptions, medications, doses, notes and chat history.")
    finally:
        db.close()


def seed() -> None:
    # Backdate the visit so there is a plausible dose history behind us — a
    # prescription written today would have no past doses to chart.
    visited_on = date.today() - timedelta(days=4)

    db = SessionLocal()
    try:
        rx = Prescription(
            filename="demo-prescription.jpg",
            stored_name="demo-prescription.jpg",
            mime_type="image/jpeg",
            file_size=0,
            status=ProcessingStatus.pending,
        )
        db.add(rx)
        db.commit()
        rx_id = rx.id
    finally:
        db.close()

    result = save_prescription_details(
        prescription_id=rx_id,
        medications_json=json.dumps(DEMO_MEDS),
        doctor_name="Dr. Ananya Rao",
        doctor_specialty="Endocrinology",
        hospital="Apollo Clinic, Bengaluru",
        patient_name="Demo Patient",
        prescription_date=visited_on.isoformat(),
        diagnosis="Type 2 diabetes mellitus with vitamin D deficiency",
        summary=(
            "Ongoing diabetes management, a short antibiotic course for a throat "
            "infection, and weekly vitamin D supplementation."
        ),
    )
    print(result["message"])
    print(build_schedule_for_prescription(prescription_id=rx_id)["message"])

    # Log the past few days of doses so the adherence chart has a shape.
    # Scoped to the demo prescription — never fabricate history against
    # medicines the user actually uploaded.
    db = SessionLocal()
    try:
        for med in db.query(Medication).filter(Medication.prescription_id == rx_id).all():
            slots = json.loads(med.times or "[]")
            dows = json.loads(med.days_of_week or "[]")
            for days_ago in range(1, 5):
                day = date.today() - timedelta(days=days_ago)
                if med.start_date and day < med.start_date:
                    continue
                if med.end_date and day > med.end_date:
                    continue
                if dows and day.weekday() not in dows:
                    continue
                for slot in slots:
                    db.add(
                        DoseLog(
                            medication_id=med.id,
                            scheduled_date=day,
                            scheduled_time=slot,
                            taken=days_ago != 3,  # one missed day, so it isn't a flat 100%
                        )
                    )
        db.add(
            SymptomNote(
                note="Mild nausea about an hour after the morning Metformin.",
                severity=2,
                noted_on=date.today() - timedelta(days=1),
            )
        )
        db.commit()
        print("Added dose history and a symptom note.")
    finally:
        db.close()

    print("\nDemo data ready — open http://localhost:5173")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed or clear MedAssist demo data.")
    parser.add_argument("--clear", action="store_true", help="delete all data instead of seeding")
    args = parser.parse_args()

    init_db()
    if args.clear:
        clear()
    else:
        seed()


if __name__ == "__main__":
    main()
