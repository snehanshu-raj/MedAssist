"""Prescription upload, agent processing (streamed), listing and deletion."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import AsyncIterator
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi import Response
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from ..agents import runner as agent_runner
from ..config import UPLOAD_DIR
from ..database import get_db
from ..models import Prescription, ProcessingStatus
from ..schemas import PrescriptionListOut, PrescriptionOut
from ..services import calendar_service, document_service

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/prescriptions", tags=["prescriptions"])


@router.post("/upload", response_model=PrescriptionOut, status_code=201)
async def upload_prescription(
    file: UploadFile = File(...), db: Session = Depends(get_db)
) -> Prescription:
    """Store an uploaded prescription. Processing happens via /{id}/process."""
    data = await file.read()
    if not data:
        raise HTTPException(400, "The uploaded file is empty.")
    if len(data) > document_service.MAX_BYTES:
        raise HTTPException(413, "File is larger than 20 MB.")

    mime = (file.content_type or "").lower()
    if mime not in document_service.ALLOWED_MIME:
        raise HTTPException(
            415,
            f"Unsupported file type '{mime or 'unknown'}'. "
            "Upload a JPG, PNG, WEBP or PDF prescription.",
        )

    stored = document_service.store_upload(data, file.filename or "prescription", mime)
    raw_text = document_service.extract_pdf_text(data) if mime == "application/pdf" else ""

    rx = Prescription(
        filename=file.filename or stored,
        stored_name=stored,
        mime_type=mime,
        file_size=len(data),
        raw_text=raw_text or None,
        status=ProcessingStatus.pending,
    )
    db.add(rx)
    db.commit()
    db.refresh(rx)
    return rx


@router.get("/{prescription_id}/process")
async def process_prescription(prescription_id: int, db: Session = Depends(get_db)):
    """Run the multi-agent pipeline over a stored document, streaming progress.

    Server-sent events let the UI show the handoffs as they happen:
    Coordinator → Document Agent → Medication Agent.
    """
    rx = db.get(Prescription, prescription_id)
    if not rx:
        raise HTTPException(404, "Prescription not found.")

    data = document_service.load_upload(rx.stored_name)
    if data is None:
        raise HTTPException(410, "The stored file is missing from disk.")

    attachments, note = document_service.to_model_attachments(data, rx.mime_type)
    if not attachments:
        rx.status = ProcessingStatus.failed
        rx.error = note
        db.commit()
        raise HTTPException(422, f"Could not prepare the document for reading: {note}")

    rx.status = ProcessingStatus.processing
    rx.error = None
    db.commit()

    prompt = (
        f"A new prescription has been uploaded and needs processing.\n"
        f"prescription_id: {prescription_id}\n"
        f"Original file: {rx.filename} ({note} attached).\n\n"
        "Read the attached prescription and save every detail you can see, then "
        "build the medication schedule and tell me what I need to take and when."
    )
    message = agent_runner.build_message(prompt, attachments)
    session_id = f"upload-{prescription_id}"

    async def event_stream() -> AsyncIterator[str]:
        yield _sse({"type": "status", "message": "Handing the document to the agents…"})
        try:
            async for event in agent_runner.iter_turn(message, session_id=session_id):
                yield _sse(event)
        except Exception as exc:  # noqa: BLE001 — report, don't drop the connection
            log.exception("Agent processing failed for prescription %s", prescription_id)
            _mark_failed(prescription_id, f"{type(exc).__name__}: {exc}")
            yield _sse({"type": "error", "message": _friendly_error(exc)})
            yield _sse({"type": "done", "prescription": _snapshot(prescription_id)})
            return

        _finalise(prescription_id)
        yield _sse({"type": "done", "prescription": _snapshot(prescription_id)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("", response_model=list[PrescriptionListOut])
def list_prescriptions(db: Session = Depends(get_db)) -> list[Prescription]:
    return db.query(Prescription).order_by(Prescription.uploaded_at.desc()).all()


@router.get("/{prescription_id}", response_model=PrescriptionOut)
def get_prescription(prescription_id: int, db: Session = Depends(get_db)) -> Prescription:
    rx = db.get(Prescription, prescription_id)
    if not rx:
        raise HTTPException(404, "Prescription not found.")
    return rx


@router.get("/{prescription_id}/file")
def get_prescription_file(prescription_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """Serve the original upload so the UI can display it next to the extraction."""
    rx = db.get(Prescription, prescription_id)
    if not rx:
        raise HTTPException(404, "Prescription not found.")
    path = UPLOAD_DIR / rx.stored_name
    if not path.exists():
        raise HTTPException(410, "The stored file is missing from disk.")
    # HTTP headers must be Latin-1 encodable. A prescription named in Hindi or
    # Chinese would otherwise raise inside Starlette and 500 the download, so
    # send an ASCII fallback plus the RFC 5987 UTF-8 form.
    ascii_name = unicodedata.normalize("NFKD", rx.filename).encode("ascii", "ignore").decode()
    ascii_name = re.sub(r'[\\"\r\n]', "", ascii_name).strip() or "prescription"
    return FileResponse(
        path,
        media_type=rx.mime_type,
        headers={
            "Content-Disposition": (
                f'inline; filename="{ascii_name}"; '
                f"filename*=UTF-8''{quote(rx.filename)}"
            )
        },
    )


@router.get("/{prescription_id}/preview")
def get_prescription_preview(
    prescription_id: int,
    width: int = 900,
    db: Session = Depends(get_db),
) -> Response:
    """A PNG preview of the document — first page for PDFs, downscaled image otherwise.

    Lets the UI show a real thumbnail of every prescription instead of a
    generic file icon, and sidesteps the browser's patchy inline PDF support.
    """
    rx = db.get(Prescription, prescription_id)
    if not rx:
        raise HTTPException(404, "Prescription not found.")

    data = document_service.load_upload(rx.stored_name)
    if data is None:
        raise HTTPException(410, "The stored file is missing from disk.")

    png = document_service.render_preview(
        data, rx.mime_type, max_width=max(120, min(width, 1600))
    )
    if png is None:
        raise HTTPException(422, "This document could not be rendered as an image.")

    return Response(
        content=png,
        media_type="image/png",
        # The stored file never changes, so let the browser keep it.
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.delete("/{prescription_id}", status_code=204)
def delete_prescription(prescription_id: int, db: Session = Depends(get_db)) -> None:
    rx = db.get(Prescription, prescription_id)
    if not rx:
        raise HTTPException(404, "Prescription not found.")

    # Clean up any calendar events this prescription's medicines created.
    event_ids: list[str] = []
    for med in rx.medications:
        try:
            event_ids.extend(json.loads(med.calendar_event_ids or "[]"))
        except json.JSONDecodeError:
            pass
    if event_ids:
        calendar_service.delete_events(event_ids)

    (UPLOAD_DIR / rx.stored_name).unlink(missing_ok=True)
    db.delete(rx)
    db.commit()


# ── helpers ──────────────────────────────────────────────────────────────────

def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, default=str)}\n\n"


def _snapshot(prescription_id: int) -> dict | None:
    from ..database import SessionLocal

    db = SessionLocal()
    try:
        rx = db.get(Prescription, prescription_id)
        return PrescriptionOut.model_validate(rx).model_dump(mode="json") if rx else None
    finally:
        db.close()


def _finalise(prescription_id: int) -> None:
    """If the agents saved medicines, the upload succeeded; otherwise flag it."""
    from ..database import SessionLocal

    db = SessionLocal()
    try:
        rx = db.get(Prescription, prescription_id)
        if not rx:
            return
        if rx.medications:
            rx.status = ProcessingStatus.completed
            rx.error = None
        elif rx.status != ProcessingStatus.failed:
            rx.status = ProcessingStatus.failed
            rx.error = "The agents could not read any medicines from this document."
        db.commit()
    finally:
        db.close()


def _mark_failed(prescription_id: int, detail: str) -> None:
    from ..database import SessionLocal

    db = SessionLocal()
    try:
        rx = db.get(Prescription, prescription_id)
        if rx:
            rx.status = ProcessingStatus.failed
            rx.error = detail[:500]
            db.commit()
    finally:
        db.close()


def _friendly_error(exc: Exception) -> str:
    text = str(exc)
    # Check "not configured" before "bad key" — the not-configured message
    # mentions GEMINI_API_KEY and would otherwise match the rejection branch.
    if "No LLM configured" in text:
        return text
    if "API key" in text or "API_KEY" in text or "PERMISSION_DENIED" in text:
        return (
            "The AI model rejected the API key. Check GEMINI_API_KEY in backend/.env "
            "and restart the server."
        )
    if "RESOURCE_EXHAUSTED" in text or "429" in text:
        return "The AI model is rate-limited right now. Wait a moment and try again."
    return f"Processing failed: {type(exc).__name__}: {text[:300]}"
