"""Chat with the agent system — streaming and non-streaming."""
from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..agents import runner as agent_runner
from ..agents.agents import AGENT_DESCRIPTIONS
from ..database import SessionLocal, get_db
from ..models import ChatMessage, Prescription, ProcessingStatus
from ..schemas import ChatMessageOut, ChatRequest, ChatResponse
from ..services import document_service

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])


SUGGESTIONS = [
    "Attach a prescription and I will set it up",
    "What medicines am I currently taking?",
    "When does my medication end?",
    "Show my latest prescription",
    "Remind me by email at 9am and 9pm",
    "Generate my doctor visit summary",
]


@router.get("/agents")
def list_agents() -> dict:
    """Describe the agent team — the UI renders this as the system diagram."""
    return {
        "root": "medassist_coordinator",
        "agents": [
            {"name": name, "label": _label(name), "description": desc}
            for name, desc in AGENT_DESCRIPTIONS.items()
        ],
        "suggestions": SUGGESTIONS,
    }


@router.get("/history", response_model=list[ChatMessageOut])
def history(
    session_id: str = Query("default"), db: Session = Depends(get_db)
) -> list[ChatMessage]:
    return (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
        .all()
    )


@router.delete("/history", status_code=204)
async def clear_history(
    session_id: str = Query("default"), db: Session = Depends(get_db)
) -> None:
    db.query(ChatMessage).filter(ChatMessage.session_id == session_id).delete()
    db.commit()
    # Also drop the ADK conversation, or the agents keep the full memory the
    # user just cleared — and sticky transfer would skip the coordinator.
    await agent_runner.reset_session(session_id)


@router.post("", response_model=ChatResponse)
async def chat(payload: ChatRequest) -> ChatResponse:
    """Send a message and wait for the complete reply."""
    _save(payload.session_id, "user", payload.message)
    try:
        result = await agent_runner.run_turn(payload.message, session_id=payload.session_id)
    except Exception as exc:  # noqa: BLE001
        log.exception("Chat turn failed")
        raise HTTPException(502, _friendly_error(exc)) from exc

    _save(payload.session_id, "assistant", result.reply, agent=result.agent, trace=result.trace)
    return ChatResponse(
        reply=result.reply,
        agent=result.agent,
        trace=result.trace,
        session_id=payload.session_id,
    )


@router.get("/stream")
async def chat_stream(
    message: str = Query(..., min_length=1),
    session_id: str = Query("default"),
    prescription_id: int | None = Query(None),
):
    """Stream a reply as server-sent events, including every agent handoff.

    Passing ``prescription_id`` attaches an already-uploaded document to the
    turn, so a prescription can be dropped straight into the conversation and
    the whole pipeline (read it, schedule it, offer reminders) plays out in
    chat rather than on a separate page.
    """
    attachments: list[tuple[bytes, str]] = []
    prompt = message

    if prescription_id is not None:
        rx, data = _load_prescription(prescription_id)
        if rx is None:
            raise HTTPException(404, "Prescription not found.")
        if data is None:
            raise HTTPException(410, "The stored file is missing from disk.")

        attachments, note = document_service.to_model_attachments(data, rx["mime_type"])
        if not attachments:
            raise HTTPException(422, f"Could not prepare that document: {note}")

        _mark_processing(prescription_id)
        # The user's own words still lead; the id and file note are context.
        prompt = (
            f"{message.strip()}\n\n"
            f"[Attached prescription. prescription_id: {prescription_id}. "
            f"File: {rx['filename']} ({note}).]"
        )

    _save(session_id, "user", message, attachment=bool(attachments))

    async def event_stream() -> AsyncIterator[str]:
        trace: list[dict] = []
        chunks: list[str] = []
        final_agent: str | None = None

        try:
            content = agent_runner.build_message(prompt, attachments)
            async for event in agent_runner.iter_turn(content, session_id=session_id):
                kind = event["type"]
                if kind == "transfer":
                    trace.append({"type": "transfer", "name": event["to"], "detail": event["label"]})
                    final_agent = event["to"]
                elif kind == "tool":
                    trace.append({"type": "tool", "name": event["name"], "detail": event["label"]})
                elif kind == "text":
                    chunks.append(event["content"])
                    final_agent = event["agent"]
                yield _sse(event)
        except Exception as exc:  # noqa: BLE001
            log.exception("Chat stream failed")
            yield _sse({"type": "error", "message": _friendly_error(exc)})
            yield _sse({"type": "done"})
            return

        reply = "\n\n".join(c.strip() for c in chunks if c.strip())
        _save(session_id, "assistant", reply, agent=final_agent, trace=trace)

        payload: dict = {"type": "done", "agent": final_agent, "trace": trace}
        if prescription_id is not None:
            # Let the UI refresh the schedule and show what was extracted.
            payload["prescription"] = _finalise_prescription(prescription_id)
        yield _sse(payload)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# ── helpers ──────────────────────────────────────────────────────────────────

def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, default=str)}\n\n"


def _save(
    session_id: str,
    role: str,
    content: str,
    agent: str | None = None,
    trace: list[dict] | None = None,
    attachment: bool = False,
) -> None:
    if not content.strip():
        return
    trace = list(trace or [])
    if attachment:
        # Recorded in the trace so history can show the paperclip without
        # needing a new column on the messages table.
        trace.insert(0, {"type": "attachment", "name": "prescription"})
    db = SessionLocal()
    try:
        db.add(
            ChatMessage(
                session_id=session_id,
                role=role,
                content=content,
                agent=agent,
                trace=json.dumps(trace or []),
            )
        )
        db.commit()
    finally:
        db.close()


def _load_prescription(prescription_id: int) -> tuple[dict | None, bytes | None]:
    """Return (plain details, file bytes) for an uploaded document.

    Deliberately returns a dict rather than the ORM object: the session closes
    here, and reading attributes off a detached instance is a trap waiting for
    the first lazily-loaded field.
    """
    db = SessionLocal()
    try:
        rx = db.get(Prescription, prescription_id)
        if rx is None:
            return None, None
        details = {"filename": rx.filename, "mime_type": rx.mime_type, "stored_name": rx.stored_name}
    finally:
        db.close()
    return details, document_service.load_upload(details["stored_name"])


def _mark_processing(prescription_id: int) -> None:
    db = SessionLocal()
    try:
        rx = db.get(Prescription, prescription_id)
        if rx:
            rx.status = ProcessingStatus.processing
            rx.error = None
            db.commit()
    finally:
        db.close()


def _finalise_prescription(prescription_id: int) -> dict | None:
    """Mark the upload done or failed, mirroring the Upload page behaviour."""
    from ..schemas import PrescriptionOut

    db = SessionLocal()
    try:
        rx = db.get(Prescription, prescription_id)
        if not rx:
            return None
        if rx.medications:
            rx.status = ProcessingStatus.completed
            rx.error = None
        elif rx.status != ProcessingStatus.failed:
            rx.status = ProcessingStatus.failed
            rx.error = "The agents could not read any medicines from this document."
        db.commit()
        return PrescriptionOut.model_validate(rx).model_dump(mode="json")
    finally:
        db.close()


def _label(name: str) -> str:
    return {
        "medassist_coordinator": "Coordinator",
        "document_agent": "Document Agent",
        "medication_agent": "Medication Agent",
        "assistant_agent": "Assistant Agent",
    }.get(name, name.replace("_", " ").title())


def _friendly_error(exc: Exception) -> str:
    text = str(exc)
    if "No LLM configured" in text:
        return text
    if "API key" in text or "API_KEY" in text or "PERMISSION_DENIED" in text:
        return "The AI model rejected the API key. Check GEMINI_API_KEY in backend/.env."
    if "RESOURCE_EXHAUSTED" in text or "429" in text:
        return "The AI model is rate-limited right now. Please try again shortly."
    return f"The assistant hit an error: {type(exc).__name__}: {text[:300]}"
