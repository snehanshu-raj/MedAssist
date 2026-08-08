"""Tests for which model a turn is sent to.

Getting this wrong is expensive in both directions. Route a vision turn to the
self-hosted model and it cannot see the prescription. Route ordinary chat to
Gemini and every message pays a network round trip, burns the quota the local
box exists to protect, and dies outright once that quota is gone.

The regression this file exists for: ``request_has_image`` used to scan the
whole conversation, so a single upload pinned the entire rest of that session
to Gemini. Run with:

    .venv\\Scripts\\python -m pytest tests -q
    .venv\\Scripts\\python tests/test_llm_routing.py     (no pytest needed)
"""
from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncGenerator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google.adk.models.base_llm import BaseLlm  # noqa: E402
from google.adk.models.llm_response import LlmResponse  # noqa: E402
from google.genai import types  # noqa: E402

from app.agents.ollama_llm import (  # noqa: E402
    TURN_HAS_IMAGE,
    RoutedLlm,
    _exchange_start,
    _messages_payload,
    content_has_image,
    request_has_image,
)

PNG = b"\x89PNG\r\n\x1a\n-pretend-this-is-a-prescription"


# ── Builders that mirror what ADK actually replays ───────────────────────────

def user_text(text: str) -> types.Content:
    return types.Content(role="user", parts=[types.Part.from_text(text=text)])


def user_upload(text: str = "here is my prescription") -> types.Content:
    """What runner.build_message produces for an upload: image first, then text."""
    return types.Content(
        role="user",
        parts=[
            types.Part.from_bytes(data=PNG, mime_type="image/png"),
            types.Part.from_text(text=text),
        ],
    )


def model_text(text: str) -> types.Content:
    """A finished answer to the user. This is what closes an exchange."""
    return types.Content(role="model", parts=[types.Part.from_text(text=text)])


def model_call(name: str, args: dict | None = None) -> types.Content:
    return types.Content(
        role="model", parts=[types.Part.from_function_call(name=name, args=args or {})]
    )


def model_text_and_call(text: str, name: str, args: dict | None = None) -> types.Content:
    """The coordinator commonly narrates and transfers in the same content."""
    return types.Content(
        role="model",
        parts=[
            types.Part.from_text(text=text),
            types.Part.from_function_call(name=name, args=args or {}),
        ],
    )


def tool_result(name: str, payload: dict | None = None) -> types.Content:
    return types.Content(
        role="user",
        parts=[
            types.Part.from_function_response(name=name, response=payload or {"status": "ok"})
        ],
    )


class Req:
    """The only bit of LlmRequest these functions touch."""

    def __init__(self, contents, config=None):
        self.contents = contents
        self.config = config
        self.model = "routed"


# ── request_has_image: the exchange boundary ─────────────────────────────────

def test_plain_chat_is_not_a_vision_turn():
    assert request_has_image(Req([user_text("what am I taking?")])) is False


def test_upload_turn_is_a_vision_turn():
    assert request_has_image(Req([user_upload()])) is True


def test_document_agent_still_sees_the_image_after_the_handoff():
    """The image is two contents back by the time the specialist runs.

    There is no OCR tool. The document agent reads the page itself, so scoping
    this to "the last content only" would silently break extraction.
    """
    contents = [
        user_upload(),
        model_call("transfer_to_agent", {"agent_name": "document_agent"}),
        tool_result("transfer_to_agent"),
    ]
    assert request_has_image(Req(contents)) is True


def test_narrating_coordinator_does_not_close_the_exchange():
    """Text alongside a tool call means the turn is still in flight."""
    contents = [
        user_upload(),
        model_text_and_call("Let me read that for you.", "transfer_to_agent"),
        tool_result("transfer_to_agent"),
    ]
    assert request_has_image(Req(contents)) is True


def test_image_survives_a_multi_tool_extraction():
    contents = [
        user_upload(),
        model_call("transfer_to_agent", {"agent_name": "document_agent"}),
        tool_result("transfer_to_agent"),
        model_call("save_prescription_details", {"prescription_id": 1}),
        tool_result("save_prescription_details", {"status": "ok"}),
    ]
    assert request_has_image(Req(contents)) is True


def test_chat_after_an_upload_goes_back_to_local():
    """The regression. One upload used to pin the whole session to Gemini."""
    contents = [
        user_upload(),
        model_call("transfer_to_agent", {"agent_name": "document_agent"}),
        tool_result("transfer_to_agent"),
        model_text("I saved 3 medicines from that prescription."),
        user_text("when should I take the metformin?"),
    ]
    assert request_has_image(Req(contents)) is False


def test_many_turns_after_an_upload_stay_local():
    contents = [user_upload(), model_text("Saved 3 medicines.")]
    for i in range(12):
        contents += [user_text(f"question {i}"), model_text(f"answer {i}")]
    contents.append(user_text("and one more thing"))
    assert request_has_image(Req(contents)) is False


def test_a_second_upload_routes_to_vision_again():
    contents = [
        user_upload(),
        model_text("Saved 3 medicines."),
        user_text("thanks"),
        model_text("You're welcome."),
        user_upload("here's another one"),
    ]
    assert request_has_image(Req(contents)) is True


def test_non_image_blobs_do_not_trigger_vision():
    contents = [
        types.Content(
            role="user",
            parts=[
                types.Part.from_bytes(data=b"%PDF-1.4 fake", mime_type="application/pdf"),
                types.Part.from_text(text="attached"),
            ],
        )
    ]
    assert request_has_image(Req(contents)) is False


def test_empty_conversation_is_safe():
    assert request_has_image(Req([])) is False
    assert request_has_image(Req(None)) is False
    assert _exchange_start(None) == 0


# ── The payload sent to Ollama ───────────────────────────────────────────────

def test_stale_images_are_not_re_uploaded_to_ollama():
    """Pushing the photo back through the tunnel every turn is the latency."""
    contents = [
        user_upload(),
        model_text("Saved 3 medicines."),
        user_text("when do I take them?"),
    ]
    messages = _messages_payload(Req(contents))
    assert not any("images" in m for m in messages), "stale image was re-sent"
    assert any("when do I take them?" in (m.get("content") or "") for m in messages)


def test_the_live_image_is_still_sent():
    messages = _messages_payload(Req([user_upload()]))
    assert any(m.get("images") for m in messages)


def test_history_text_is_preserved_even_when_its_image_is_dropped():
    contents = [
        user_upload("read this please"),
        model_text("Saved 3 medicines."),
        user_text("what was the dosage?"),
    ]
    joined = " ".join(m.get("content") or "" for m in _messages_payload(Req(contents)))
    assert "read this please" in joined
    assert "Saved 3 medicines." in joined


# ── End to end through RoutedLlm ─────────────────────────────────────────────

class Spy(BaseLlm):
    """Records that it was asked, and answers with its own name."""

    model: str = "spy"
    calls: int = 0

    async def generate_content_async(
        self, llm_request, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self.calls += 1
        yield LlmResponse(
            content=types.Content(
                role="model", parts=[types.Part.from_text(text=self.model)]
            )
        )


class Broken(BaseLlm):
    model: str = "broken"
    calls: int = 0

    async def generate_content_async(
        self, llm_request, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self.calls += 1
        raise RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")
        yield  # pragma: no cover - unreachable, keeps this an async generator


async def _first_text(llm, contents) -> str:
    async for response in llm.generate_content_async(Req(contents)):
        return "".join(p.text or "" for p in response.content.parts)
    return ""


def test_chat_turn_reaches_the_local_model():
    vision, agentic = Spy(model="gemini"), Spy(model="ollama")
    routed = RoutedLlm(vision=vision, agentic=agentic)
    assert asyncio.run(_first_text(routed, [user_text("hello")])) == "ollama"
    assert vision.calls == 0, "Gemini was contacted on a plain chat turn"


def test_upload_turn_reaches_the_vision_model():
    vision, agentic = Spy(model="gemini"), Spy(model="ollama")
    routed = RoutedLlm(vision=vision, agentic=agentic)
    assert asyncio.run(_first_text(routed, [user_upload()])) == "gemini"
    assert agentic.calls == 0


def test_post_upload_chat_never_touches_gemini():
    """The whole point of the fix, checked at the routing layer."""
    vision, agentic = Spy(model="gemini"), Spy(model="ollama")
    routed = RoutedLlm(vision=vision, agentic=agentic)
    contents = [
        user_upload(),
        model_text("Saved 3 medicines."),
        user_text("when should I take them?"),
    ]
    assert asyncio.run(_first_text(routed, contents)) == "ollama"
    assert vision.calls == 0


def test_post_upload_chat_works_while_gemini_is_rate_limited():
    """Previously this raised the 429 and the conversation was over."""
    vision, agentic = Broken(model="gemini"), Spy(model="ollama")
    routed = RoutedLlm(vision=vision, agentic=agentic)
    contents = [
        user_upload(),
        model_text("Saved 3 medicines."),
        user_text("am I taking anything for blood pressure?"),
    ]
    assert asyncio.run(_first_text(routed, contents)) == "ollama"
    assert vision.calls == 0


def test_a_dead_local_model_still_falls_back_to_gemini():
    vision, agentic = Spy(model="gemini"), Broken(model="ollama")
    routed = RoutedLlm(vision=vision, agentic=agentic)
    assert asyncio.run(_first_text(routed, [user_text("hello")])) == "gemini"


def test_a_failed_vision_turn_explains_itself_and_does_not_guess():
    """A text-only model must never be allowed to invent a prescription."""
    vision, agentic = Broken(model="gemini"), Spy(model="ollama")
    routed = RoutedLlm(vision=vision, agentic=agentic)
    try:
        asyncio.run(_first_text(routed, [user_upload()]))
    except RuntimeError as exc:
        assert "cannot see" in str(exc)
        assert agentic.calls == 0, "the local model was asked to read an image"
    else:
        raise AssertionError("a failed vision turn should raise")


# ── After a handoff, ADK rewrites the history ────────────────────────────────
#
# _present_other_agent_message turns every event authored by a *different*
# agent into role='user' content led by "For context:". So once the coordinator
# hands off, none of the earlier replies are role='model' any more. Reading the
# boundary out of the history has to cope with that shape, or it finds no
# boundary at all, falls back to scanning everything, and hits the old upload.

def relay(*texts: str) -> types.Content:
    parts = [types.Part.from_text(text="For context:")]
    parts += [types.Part.from_text(text=t) for t in texts]
    return types.Content(role="user", parts=parts)


def test_relayed_answer_closes_the_exchange():
    contents = [
        user_upload(),
        relay("[document_agent] said: I saved 3 medicines from that prescription."),
        user_text("what are the medicines for?"),
    ]
    assert request_has_image(Req(contents)) is False


def test_relayed_tool_call_does_not_close_the_exchange():
    """Mid-handoff, the image is still needed."""
    contents = [
        user_upload(),
        relay("[medassist_coordinator] called tool `transfer_to_agent` with parameters: {}"),
        tool_result("transfer_to_agent"),
    ]
    assert request_has_image(Req(contents)) is True


def test_the_failure_from_the_server_log():
    """A follow-up question after an upload, seen by a handed-off sub-agent.

    This is the exact history that sent five straight calls to Gemini.
    """
    contents = [
        user_upload(),
        relay("[medassist_coordinator] called tool `transfer_to_agent` with parameters: {}"),
        tool_result("transfer_to_agent"),
        relay("[document_agent] said: Saved Metformin, Amoxicillin and Vitamin D3."),
        user_text("what are the medicines for?"),
        relay("[medassist_coordinator] called tool `transfer_to_agent` with parameters: {}"),
        tool_result("transfer_to_agent"),
    ]
    assert request_has_image(Req(contents)) is False


# ── The stamp beats the history ──────────────────────────────────────────────

def with_stamp(value, fn):
    token = TURN_HAS_IMAGE.set(value)
    try:
        return fn()
    finally:
        TURN_HAS_IMAGE.reset(token)


def test_a_stamped_turn_ignores_stale_images_entirely():
    """Even the whole-history shape cannot force a vision route any more."""
    contents = [user_upload(), user_text("what are they for?")]
    assert with_stamp(False, lambda: request_has_image(Req(contents))) is False


def test_a_stamped_upload_routes_to_vision_however_buried():
    contents = [
        user_upload(),
        relay("[medassist_coordinator] called tool `transfer_to_agent` with parameters: {}"),
        tool_result("transfer_to_agent"),
    ]
    assert with_stamp(True, lambda: request_has_image(Req(contents))) is True


def test_a_stamped_chat_turn_reaches_the_local_model():
    vision, agentic = Spy(model="gemini"), Spy(model="ollama")
    routed = RoutedLlm(vision=vision, agentic=agentic)
    contents = [user_upload(), user_text("what are they for?")]
    served = with_stamp(False, lambda: asyncio.run(_first_text(routed, contents)))
    assert served == "ollama"
    assert vision.calls == 0


def test_stale_images_are_dropped_from_a_stamped_chat_payload():
    contents = [user_upload(), user_text("what are they for?")]
    messages = with_stamp(False, lambda: _messages_payload(Req(contents)))
    assert not any("images" in m for m in messages)


def test_content_has_image_reads_a_single_turn():
    assert content_has_image(user_upload()) is True
    assert content_has_image(user_text("hi")) is False
    assert content_has_image(types.Content(role="user", parts=[])) is False


# ── Script mode ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    passed = failed = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            passed += 1
            print(f"  PASS  {name}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  FAIL  {name}: {exc}")
    print(f"\n{passed}/{passed + failed} checks passed")
    raise SystemExit(1 if failed else 0)
