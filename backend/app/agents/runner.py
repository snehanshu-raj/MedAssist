"""Drives the ADK Runner and turns its event stream into UI-friendly output.

The interesting part is `iter_turn`: ADK emits an event for every model reply,
tool call and agent transfer. We surface all of it so the frontend can *show*
the handoffs ("Coordinator → Document Agent → Medication Agent") instead of
hiding the multi-agent system behind a single opaque answer.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from google.adk.artifacts import InMemoryArtifactService
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from ..config import BASE_DIR
from .agents import APP_NAME, build_agent_tree

log = logging.getLogger(__name__)

USER_ID = "local-user"

_runner: Runner | None = None
_session_service = None
_known_sessions: set[str] = set()
_session_lock = asyncio.Lock()


def get_session_service():
    """The session store, independent of the agent tree.

    Kept separate from the Runner so session housekeeping (clearing a
    conversation) works even when no LLM key is configured — building the agent
    tree requires a model, deleting a row does not.
    """
    global _session_service
    if _session_service is None:
        _session_service = _build_session_service()
    return _session_service


def get_runner() -> Runner:
    """Build (once) and return the process-wide Runner."""
    global _runner
    if _runner is None:
        _runner = Runner(
            app_name=APP_NAME,
            agent=build_agent_tree(),
            session_service=get_session_service(),
            artifact_service=InMemoryArtifactService(),
        )
        log.info("ADK runner ready (app=%s)", APP_NAME)
    return _runner


def reset_runner() -> None:
    """Drop the cached runner so the next call rebuilds it (e.g. after a key change)."""
    global _runner, _session_service, _known_sessions
    _runner = None
    _session_service = None
    _known_sessions = set()


def _build_session_service():
    """Persist ADK conversation state to SQLite; fall back to memory if unavailable.

    The driver prefix matters: ADK 2.x builds the engine with SQLAlchemy's
    ``create_async_engine``, which rejects the default sync ``pysqlite``
    driver. ``sqlite+aiosqlite`` is the async one (aiosqlite ships with the
    ``google-adk[db]`` extra).
    """
    try:
        from google.adk.sessions import DatabaseSessionService

        db_path = (BASE_DIR / "adk_sessions.db").as_posix()
        return DatabaseSessionService(db_url=f"sqlite+aiosqlite:///{db_path}")
    except Exception as exc:  # noqa: BLE001 — any failure should degrade, not crash
        log.warning("DatabaseSessionService unavailable (%s); using in-memory sessions.", exc)
        return InMemorySessionService()


async def ensure_session(session_id: str) -> None:
    """Create the ADK session on first use; safe to call repeatedly."""
    if session_id in _known_sessions:
        return
    # There is an await between the existence check and the create, so two
    # concurrent first-uses of the same id can both decide to create it.
    async with _session_lock:
        if session_id in _known_sessions:
            return
        service = get_session_service()
        existing = await service.get_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=session_id
        )
        if existing is None:
            await service.create_session(
                app_name=APP_NAME, user_id=USER_ID, session_id=session_id
            )
        _known_sessions.add(session_id)


async def reset_session(session_id: str) -> None:
    """Forget an ADK conversation so the next turn starts from the coordinator.

    Clearing only our own ChatMessage rows would leave the agents holding the
    full history — and ADK's sticky transfer would keep routing straight to
    whichever specialist handled the last turn.
    """
    try:
        await get_session_service().delete_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=session_id
        )
    except Exception as exc:  # noqa: BLE001 — nothing to delete is fine
        log.info("Could not delete ADK session %s: %s", session_id, exc)
    _known_sessions.discard(session_id)


# ── Turn execution ───────────────────────────────────────────────────────────

@dataclass
class TurnResult:
    reply: str = ""
    agent: str | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)


def build_message(text: str, attachments: list[tuple[bytes, str]] | None = None) -> types.Content:
    """Compose the user turn, inlining any image/PDF pages for the vision model."""
    parts: list[types.Part] = []
    for data, mime in attachments or []:
        parts.append(types.Part.from_bytes(data=data, mime_type=mime))
    parts.append(types.Part.from_text(text=text))
    return types.Content(role="user", parts=parts)


async def iter_turn(
    message: types.Content,
    session_id: str = "default",
) -> AsyncIterator[dict[str, Any]]:
    """Run one turn, yielding UI events as they happen.

    Yielded shapes::

        {"type": "transfer", "from": "...", "to": "...", "label": "..."}
        {"type": "tool",     "agent": "...", "name": "...", "label": "..."}
        {"type": "tool_result", "name": "...", "ok": True, "message": "..."}
        {"type": "text",     "agent": "...", "content": "..."}   # final answer
        {"type": "error",    "message": "..."}
    """
    await ensure_session(session_id)
    runner = get_runner()

    # Tell the model router whether this turn actually carries an image. It
    # cannot infer that from the history: once control moves to a sub-agent,
    # ADK replays earlier agents' replies as role='user' context, which erases
    # the boundary between this exchange and an upload from earlier in the
    # conversation. Every model call in this turn reads the same stamp.
    from .ollama_llm import begin_turn, content_has_image

    begin_turn(content_has_image(message))

    current = "medassist_coordinator"
    yielded_text = False

    async for event in runner.run_async(
        user_id=USER_ID, session_id=session_id, new_message=message
    ):
        author = event.author or current

        # --- agent handoff -------------------------------------------------
        target = getattr(event.actions, "transfer_to_agent", None) if event.actions else None
        if target:
            yield {
                "type": "transfer",
                "from": author,
                "to": target,
                "label": f"{_pretty(author)} → {_pretty(target)}",
            }
            current = target

        # --- tool calls ----------------------------------------------------
        for call in event.get_function_calls():
            if call.name == "transfer_to_agent":
                continue  # already reported above
            yield {
                "type": "tool",
                "agent": author,
                "name": call.name,
                "label": _humanise_tool(call.name),
            }

        # --- tool results --------------------------------------------------
        for resp in event.get_function_responses():
            if resp.name == "transfer_to_agent":
                continue
            payload = resp.response if isinstance(resp.response, dict) else {}
            # Our tools use {"status": "error", "message": ...}; ADK's own
            # failure envelope uses a bare {"error": ...}. Honour both, or a
            # crashed tool shows up in the UI as a success.
            failed = payload.get("status") == "error" or "error" in payload
            yield {
                "type": "tool_result",
                "name": resp.name,
                "ok": not failed,
                "message": str(payload.get("message") or payload.get("error") or "")[:300],
            }

        # --- assistant text ------------------------------------------------
        if event.content and event.content.parts and not event.partial:
            text = "".join(p.text for p in event.content.parts if p.text)
            if text.strip() and event.author != "user" and event.is_final_response():
                yielded_text = True
                yield {"type": "text", "agent": author, "content": text}

    # Key the fallback on what actually reached the UI. Text emitted alongside
    # a transfer call is deliberately not yielded, so tracking "any text seen"
    # would suppress this message and leave the user with a silent turn.
    if not yielded_text:
        yield {
            "type": "text",
            "agent": current,
            "content": "I wasn't able to produce a reply for that. Could you rephrase?",
        }


async def run_turn(
    text: str,
    session_id: str = "default",
    attachments: list[tuple[bytes, str]] | None = None,
) -> TurnResult:
    """Run a turn to completion and collect the final answer plus its trace."""
    result = TurnResult()
    chunks: list[str] = []

    async for ev in iter_turn(build_message(text, attachments), session_id):
        kind = ev["type"]
        if kind == "transfer":
            result.trace.append({"type": "transfer", "name": ev["to"], "detail": ev["label"]})
            result.agent = ev["to"]
        elif kind == "tool":
            result.trace.append({"type": "tool", "name": ev["name"], "detail": ev["label"]})
        elif kind == "text":
            chunks.append(ev["content"])
            result.agent = ev["agent"]

    result.reply = "\n\n".join(c.strip() for c in chunks if c.strip())
    return result


# ── Presentation helpers ─────────────────────────────────────────────────────

_AGENT_LABELS = {
    "medassist_coordinator": "Coordinator",
    "document_agent": "Document Agent",
    "medication_agent": "Medication Agent",
    "assistant_agent": "Assistant Agent",
}


def _pretty(agent_name: str) -> str:
    return _AGENT_LABELS.get(agent_name, agent_name.replace("_", " ").title())


_TOOL_LABELS = {
    "save_prescription_details": "Saving prescription details",
    "record_unreadable_document": "Flagging unreadable scan",
    "get_prescription_document": "Loading document",
    "list_uploaded_documents": "Listing uploads",
    "build_schedule_for_prescription": "Building dose schedule",
    "get_medication_schedule": "Reading today's schedule",
    "get_medications_for_prescription": "Loading medicines",
    "set_medication_times": "Updating dose times",
    "set_medication_duration": "Updating course length",
    "update_medication_status": "Updating medication status",
    "add_reminders_to_google_calendar": "Adding to Google Calendar",
    "remove_reminders_from_google_calendar": "Removing calendar events",
    "set_email_reminders": "Configuring email reminders",
    "send_test_reminder_email": "Sending test email",
    "get_reminder_settings": "Checking reminder settings",
    "get_active_medications": "Looking up active medicines",
    "get_medication_history": "Reading medication history",
    "find_medication": "Searching for that medicine",
    "search_prescriptions": "Searching prescriptions",
    "get_latest_prescription": "Fetching latest prescription",
    "get_prescription_details": "Opening prescription",
    "get_courses_ending_soon": "Checking what's ending soon",
    "get_adherence_summary": "Calculating adherence",
    "add_symptom_note": "Recording symptom note",
    "list_symptom_notes": "Reading symptom notes",
    "generate_doctor_visit_report": "Generating doctor report",
    "email_doctor_visit_report": "Emailing report",
}


def _humanise_tool(name: str) -> str:
    return _TOOL_LABELS.get(name, name.replace("_", " ").capitalize())
