"""Doctor visit report + symptom notes."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SymptomNote
from ..schemas import ReportOut, SymptomNoteIn, SymptomNoteOut
from ..services import email_service
from ..services.report_service import build_report

router = APIRouter(prefix="/api", tags=["reports"])


@router.get("/report", response_model=ReportOut)
def get_report(db: Session = Depends(get_db)) -> dict:
    return build_report(db)


@router.get("/report/download")
def download_report(db: Session = Depends(get_db)) -> Response:
    markdown = build_report(db)["markdown"]
    filename = f"medassist-doctor-summary-{date.today().isoformat()}.md"
    return Response(
        content=markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/report/email")
def email_report(payload: dict = Body(default={}), db: Session = Depends(get_db)) -> dict:
    markdown = build_report(db)["markdown"]
    result = email_service.send_email(
        "MedAssist AI — your doctor visit summary",
        email_service.report_html(markdown),
        to=(payload or {}).get("email"),
    )
    if not result["ok"]:
        raise HTTPException(502, result["error"])
    return {"sent": True, "to": result["to"]}


# ── Symptom notes ────────────────────────────────────────────────────────────

@router.get("/notes", response_model=list[SymptomNoteOut])
def list_notes(db: Session = Depends(get_db)) -> list[SymptomNote]:
    return (
        db.query(SymptomNote)
        .order_by(SymptomNote.noted_on.desc(), SymptomNote.id.desc())
        .all()
    )


@router.post("/notes", response_model=SymptomNoteOut, status_code=201)
def add_note(payload: SymptomNoteIn, db: Session = Depends(get_db)) -> SymptomNote:
    row = SymptomNote(
        note=payload.note.strip(),
        severity=payload.severity,
        noted_on=payload.noted_on or date.today(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: int, db: Session = Depends(get_db)) -> None:
    row = db.get(SymptomNote, note_id)
    if not row:
        raise HTTPException(404, "Note not found.")
    db.delete(row)
    db.commit()
