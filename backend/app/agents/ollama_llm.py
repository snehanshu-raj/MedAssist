"""Talk to a self-hosted Ollama server as an ADK model, and fail over to it.

Two classes:

``OllamaLlm``   speaks Ollama's ``/api/chat`` directly over httpx (already an
                ADK dependency) — no litellm, no extra packages. Translates
                between ADK's google-genai types and Ollama's JSON both ways,
                including tool calls and inline images.

``FallbackLlm`` wraps a primary model and a backup. When the primary fails in
                a way that retrying won't fix — quota exhausted, rate limited,
                key rejected — it transparently reruns the turn on the backup.
                That is the "Gemini ran out, keep working" path.
"""
from __future__ import annotations

import base64
import json
import logging
from collections.abc import AsyncGenerator
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

import httpx
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types

log = logging.getLogger(__name__)

# ngrok's free tier serves an interstitial to non-browser clients and 403s the
# rest, so a self-hosted box behind a free tunnel needs both of these.
_TUNNEL_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "ngrok-skip-browser-warning": "true",
}

# Substrings that mean "this request will never succeed as-is" — retrying the
# same provider is pointless, so hand off to the backup.
_FAILOVER_MARKERS = (
    "resource_exhausted",
    "rate limit",
    "ratelimit",
    "quota",
    "429",
    "too many requests",
    "permission_denied",
    "api key not valid",
    "api_key_invalid",
    "invalid api key",
    "unauthenticated",
    "401",
    "403",
    "503",
    "unavailable",
    "overloaded",
)


def is_failover_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(marker in text for marker in _FAILOVER_MARKERS)


def _is_slow_not_broken(exc: BaseException) -> bool:
    """Is this a timeout rather than a real failure?

    httpx timeout exceptions stringify to an empty message, so match on the
    type name — that empty string is exactly what made the original diagnosis
    so opaque.
    """
    name = type(exc).__name__.lower()
    return "timeout" in name or isinstance(exc, (TimeoutError, httpx.TimeoutException))


# ── What actually served the last turn ───────────────────────────────────────

# The settings endpoint reports configuration, which is a statement of intent.
# This is a record of fact. The two drift apart exactly when it matters most:
# with the self-hosted box unreachable, every token comes from Gemini while the
# UI keeps advertising "self-hosted", which is a privacy claim you do not want
# to be making by accident.
LAST_ROUTE: dict[str, Any] = {
    "served_by": None,
    "reason": None,
    "fell_back": False,
    "at": None,
}


# Every model call made during the current turn, in order. One turn is many
# calls — a handoff plus four tool round trips is five — and "the last one was
# local" says nothing about the four before it. Deliberately a plain list, not
# a ContextVar: this is a single-user local app, and concurrent turns would
# interleave here rather than corrupt anything.
LAST_TURN_MODELS: list[str] = []


def begin_turn(has_image: bool) -> None:
    """Stamp the turn's modality and reset the per-turn routing tally."""
    TURN_HAS_IMAGE.set(has_image)
    LAST_TURN_MODELS.clear()


def _note_route(served_by: str, reason: str, fell_back: bool = False) -> None:
    LAST_TURN_MODELS.append(served_by)
    LAST_ROUTE.update(
        served_by=served_by,
        reason=reason,
        fell_back=fell_back,
        at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


async def check_endpoint(base_url: str, model: str, timeout: float = 10.0) -> dict:
    """Is the self-hosted box reachable, and is ``model`` actually on it?

    Lists tags only. Never loads a model, so this is safe to call whenever.
    """
    url = f"{base_url.rstrip('/')}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(url, headers=_TUNNEL_HEADERS)
    except Exception as exc:  # noqa: BLE001 — this endpoint exists to report failure
        return {"reachable": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    if response.status_code >= 400:
        return {
            "reachable": False,
            "error": (
                f"{url} returned {response.status_code}. A live Ollama server answers "
                "this path with a model list, so the tunnel is probably down or "
                "pointing elsewhere."
            ),
        }
    try:
        names = [m.get("name") for m in (response.json().get("models") or [])]
    except ValueError:
        return {"reachable": False, "error": f"{url} did not return JSON."}

    return {
        "reachable": True,
        "models": names,
        "configured_model": model,
        "model_present": model in names,
    }


# ── Which images belong to the turn in progress ──────────────────────────────

# Stamped once per turn by the runner, which is the only place that genuinely
# knows whether the user attached anything. Everything else is inference over a
# history ADK is free to rewrite — and it does. The moment control moves to a
# sub-agent, every earlier agent's reply comes back as role='user' context (see
# _present_other_agent_message in google.adk.flows.llm_flows.contents), so there
# is no model-authored reply left to mark where the previous exchange ended.
# Reading the attachment off the turn itself sidesteps all of it.
TURN_HAS_IMAGE: ContextVar[bool | None] = ContextVar(
    "medassist_turn_has_image", default=None
)


def _part_image(part) -> bool:
    blob = getattr(part, "inline_data", None)
    if blob is None or not getattr(blob, "data", None):
        return False
    return (getattr(blob, "mime_type", "") or "").lower().startswith("image/")


def content_has_image(content) -> bool:
    """Does this one Content carry an image? Used to stamp the turn."""
    return any(_part_image(p) for p in getattr(content, "parts", None) or [])


# ADK's marker for a relayed message, from _present_other_agent_message.
_RELAY_PREFIX = "For context:"


def _relay_texts(content) -> list[str] | None:
    """The texts of an ADK rewrite of another agent's event, if it is one."""
    parts = getattr(content, "parts", None) or []
    if not parts:
        return None
    if (getattr(parts[0], "text", "") or "").strip() != _RELAY_PREFIX:
        return None
    return [(getattr(p, "text", "") or "") for p in parts[1:]]


def _exchange_start(contents) -> int:
    """Index of the first content in the exchange still in flight.

    Only a fallback, for callers that did not stamp the turn (direct ADK use,
    tests). An exchange runs from just after the last completed answer to the
    end of the conversation.

    An answer is a reply carrying text and no tool call. A tool call means the
    turn is still running, and the image behind it may still be needed — the
    coordinator routinely speaks and transfers in one content. Relayed replies
    from other agents count as answers too, because after a handoff that is the
    only shape those replies survive in.
    """
    contents = contents or []
    for idx in range(len(contents) - 1, -1, -1):
        content = contents[idx]
        relay = _relay_texts(content)
        if relay is not None:
            answered = any("] said:" in text for text in relay)
            still_working = any("] called tool" in text for text in relay)
        elif getattr(content, "role", None) == "model":
            parts = getattr(content, "parts", None) or []
            answered = any((getattr(p, "text", "") or "").strip() for p in parts)
            still_working = any(getattr(p, "function_call", None) for p in parts)
        else:
            continue
        if answered and not still_working:
            return idx + 1
    return 0


# ── ADK -> Ollama ────────────────────────────────────────────────────────────

def _tools_payload(llm_request) -> list[dict] | None:
    """Convert genai FunctionDeclarations into Ollama's OpenAI-style tools."""
    config = getattr(llm_request, "config", None)
    tools = getattr(config, "tools", None) if config else None
    if not tools:
        return None

    out: list[dict] = []
    for tool in tools:
        for decl in getattr(tool, "function_declarations", None) or []:
            # ADK emits parameters_json_schema; older paths use `parameters`.
            schema = getattr(decl, "parameters_json_schema", None)
            if schema is None and getattr(decl, "parameters", None) is not None:
                schema = decl.parameters.model_dump(exclude_none=True)
            out.append(
                {
                    "type": "function",
                    "function": {
                        "name": decl.name,
                        "description": (decl.description or "")[:1024],
                        "parameters": schema or {"type": "object", "properties": {}},
                    },
                }
            )
    return out or None


def _messages_payload(llm_request) -> list[dict]:
    """Flatten genai Contents into Ollama chat messages."""
    messages: list[dict] = []

    config = getattr(llm_request, "config", None)
    system = getattr(config, "system_instruction", None) if config else None
    if system:
        text = system if isinstance(system, str) else _content_text(system)
        if text:
            messages.append({"role": "system", "content": text})

    contents = llm_request.contents or []
    # Nothing attached this turn means every image in view is settled history.
    image_cutoff = (
        len(contents) if TURN_HAS_IMAGE.get() is False else _exchange_start(contents)
    )

    for idx, content in enumerate(contents):
        role = "assistant" if content.role == "model" else "user"
        text_parts: list[str] = []
        images: list[str] = []
        tool_calls: list[dict] = []

        for part in content.parts or []:
            if part.text:
                text_parts.append(part.text)
            elif part.function_call:
                tool_calls.append(
                    {
                        "function": {
                            "name": part.function_call.name,
                            "arguments": dict(part.function_call.args or {}),
                        }
                    }
                )
            elif part.function_response:
                # Ollama wants tool output as its own message.
                messages.append(
                    {
                        "role": "tool",
                        "content": json.dumps(
                            part.function_response.response, default=str
                        )[:8000],
                    }
                )
            elif part.inline_data and part.inline_data.data and idx >= image_cutoff:
                # Only the live exchange's images. A prescription photo stays in
                # session history forever, and pushing megabytes of base64 back
                # through the tunnel on every later turn is pure latency.
                # Vision models take bare base64, no data: prefix.
                images.append(base64.b64encode(part.inline_data.data).decode())

        if text_parts or images or tool_calls:
            message: dict[str, Any] = {"role": role, "content": "\n".join(text_parts)}
            if images:
                message["images"] = images
            if tool_calls:
                message["tool_calls"] = tool_calls
            messages.append(message)

    return messages


def _content_text(content) -> str:
    parts = getattr(content, "parts", None) or []
    return "\n".join(p.text for p in parts if getattr(p, "text", None))


# ── Ollama -> ADK ────────────────────────────────────────────────────────────

def _to_llm_response(message: dict) -> LlmResponse:
    parts: list[types.Part] = []

    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except (TypeError, ValueError):
                args = {}
        parts.append(
            types.Part.from_function_call(name=fn.get("name", ""), args=args or {})
        )

    text = (message.get("content") or "").strip()
    # Models often narrate around a tool call; keep the call, drop the chatter.
    if text and not parts:
        parts.append(types.Part.from_text(text=text))

    if not parts:
        parts.append(types.Part.from_text(text=""))

    return LlmResponse(content=types.Content(role="model", parts=parts))


# ── The model ────────────────────────────────────────────────────────────────

class OllamaLlm(BaseLlm):
    """An ADK model backed by an Ollama server."""

    model: str = "llama3.1"
    base_url: str = "http://localhost:11434"
    # A cold model load can take minutes on consumer hardware before a single
    # token is generated, so this is deliberately generous.
    timeout: float = 900.0
    temperature: float = 0.2
    num_ctx: int = 8192
    # Keep the model resident so only the first call pays the load cost.
    keep_alive: str = "30m"

    @staticmethod
    def supported_models() -> list[str]:
        return [r"ollama/.*"]

    async def generate_content_async(
        self, llm_request, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": _messages_payload(llm_request),
            "stream": False,  # ADK consumes whole turns; streaming adds nothing here
            "keep_alive": self.keep_alive,
            "options": {"temperature": self.temperature, "num_ctx": self.num_ctx},
        }
        tools = _tools_payload(llm_request)
        if tools:
            payload["tools"] = tools

        url = f"{self.base_url.rstrip('/')}/api/chat"
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            response = await client.post(url, json=payload, headers=_TUNNEL_HEADERS)

            if response.status_code >= 400:
                raise RuntimeError(
                    f"Ollama returned {response.status_code} for model "
                    f"'{self.model}': {response.text[:300] or '(empty body)'}"
                )
            try:
                data = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    f"Ollama returned non-JSON (is {url} really an Ollama server?): "
                    f"{response.text[:200]}"
                ) from exc

        if data.get("error"):
            raise RuntimeError(f"Ollama error: {data['error']}")

        yield _to_llm_response(data.get("message") or {})


async def _delegate(target, llm_request, stream: bool):
    """Run the turn on ``target``, stamping the request with its real model id.

    ADK sets ``llm_request.model`` from the agent's model object, which for a
    wrapper is the wrapper's own name. Gemini then asks the API for
    ``models/routed`` and gets a 404, so the delegate has to correct it before
    handing off.
    """
    name = getattr(target, "model", None)
    if isinstance(name, str) and name:
        llm_request.model = name
    async for response in target.generate_content_async(llm_request, stream):
        yield response


def request_has_image(llm_request) -> bool:
    """Does the turn in progress need a model that can actually see?

    Answered from the flag the runner stamped on this turn wherever possible.
    Reading it out of the conversation is the fallback, and a lossy one: an
    uploaded prescription lives in the session forever, so "is there an image
    anywhere in here" pinned every later turn to Gemini, and the boundary that
    was supposed to scope it disappears as soon as a handoff happens.
    """
    stamped = TURN_HAS_IMAGE.get()
    if stamped is not None:
        return stamped

    contents = getattr(llm_request, "contents", None) or []
    for content in contents[_exchange_start(contents):]:
        for part in getattr(content, "parts", None) or []:
            if _part_image(part):
                return True
    return False


class RoutedLlm(BaseLlm):
    """Send vision turns to one model and everything else to another.

    Reading a prescription is the one job that genuinely needs a strong vision
    model, so image-bearing turns always go to ``vision`` (Gemini). Plain
    reasoning and tool calling — the bulk of the traffic, and the part that
    burns quota — goes to ``agentic`` (the self-hosted box).

    Routing on the *request* rather than on the agent matters: the coordinator
    receives the uploaded image before it hands off to the document agent, so
    an agent-by-agent split would send that first turn to a text-only model.

    "Vision turn" means an image in the exchange still in flight, not an image
    anywhere in the transcript. See ``request_has_image``: the wider reading
    quietly sent every message after an upload to Gemini for the rest of that
    conversation.

    If the agentic model fails for any reason, the turn is retried on the
    vision model, which keeps the app working when the tunnel is down. The
    reverse does not hold, and that asymmetry is deliberate.
    """

    model: str = "routed"
    vision: Any = None       # Gemini
    agentic: Any = None      # self-hosted Ollama

    async def generate_content_async(
        self, llm_request, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        vision_name = getattr(self.vision, "model", "?")
        agentic_name = getattr(self.agentic, "model", "?")

        if self.agentic is None or request_has_image(llm_request):
            _note_route(
                vision_name,
                "no self-hosted model configured" if self.agentic is None
                else "an image in this exchange needs a vision model",
            )
            try:
                async for response in _delegate(self.vision, llm_request, stream):
                    yield response
            except Exception as exc:  # noqa: BLE001 — explain rather than leak
                if self.agentic is None:
                    raise
                # No fallback on this branch, on purpose. The self-hosted model
                # cannot see the page, so letting it "read" the prescription
                # would invent medicines and doses. An honest failure beats a
                # fabricated medical record.
                raise RuntimeError(
                    "Reading this document needs the vision model "
                    f"('{getattr(self.vision, 'model', '?')}'), which is not "
                    f"available right now: {str(exc)[:200] or type(exc).__name__}. "
                    "The self-hosted model cannot stand in, because it cannot see "
                    "the page. Chat and scheduling still work. Try the upload "
                    "again once the vision quota resets."
                ) from exc
            return

        _note_route(agentic_name, "text-only turn, served locally")

        produced = False
        local_error: BaseException | None = None
        try:
            async for response in _delegate(self.agentic, llm_request, stream):
                produced = True
                yield response
            return
        except Exception as exc:  # noqa: BLE001 — decide whether to fall back
            if produced:
                # Mid-stream failure: retrying now would duplicate output.
                raise
            # Python clears the `except` name at block exit, so keep a handle
            # for the both-backends-failed message below.
            local_error = exc
            if _is_slow_not_broken(exc):
                # A timeout means the model is loading or thinking, not that it
                # is unavailable. Falling back here spends a scarce Gemini
                # request and reports its quota error instead of the real
                # cause, which is deeply confusing. Say what actually happened.
                raise TimeoutError(
                    f"The self-hosted model '{getattr(self.agentic, 'model', '?')}' "
                    "did not respond in time. Cold-loading a large model can take "
                    "several minutes on the first request — try again once it is "
                    "resident, or switch OLLAMA_MODEL to a smaller one."
                ) from exc
            log.warning(
                "Self-hosted model (%s) failed, retrying on %s: %s",
                agentic_name,
                vision_name,
                str(exc)[:200] or type(exc).__name__,
            )
            _note_route(
                vision_name,
                f"{agentic_name} unavailable: {str(exc)[:120] or type(exc).__name__}",
                fell_back=True,
            )

        try:
            async for response in _delegate(self.vision, llm_request, stream):
                yield response
        except Exception as fallback_exc:  # noqa: BLE001
            # Both backends are down. The local one is the one the user chose,
            # so lead with its failure rather than Gemini's.
            detail = (
                str(local_error)[:160] or type(local_error).__name__
                if local_error is not None
                else "unknown error"
            )
            raise RuntimeError(
                f"Self-hosted model failed ({detail}); "
                f"Gemini fallback also failed ({str(fallback_exc)[:160]})"
            ) from fallback_exc


class FallbackLlm(BaseLlm):
    """Try ``primary``; on an unrecoverable error, rerun the turn on ``backup``.

    Kept for the quota-first arrangement (Gemini leading, local catching 429s).
    ``RoutedLlm`` is the default now that vision and reasoning are split.
    """

    model: str = "fallback"
    primary: Any = None
    backup: Any = None

    async def generate_content_async(
        self, llm_request, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        produced = False
        try:
            async for response in _delegate(self.primary, llm_request, stream):
                produced = True
                yield response
            return
        except Exception as exc:  # noqa: BLE001 — decide from the error text
            if produced:
                # Mid-stream failure: falling back now would duplicate output.
                raise
            if not is_failover_error(exc):
                raise
            log.warning(
                "Primary model (%s) unavailable, falling back to %s: %s",
                getattr(self.primary, "model", "?"),
                getattr(self.backup, "model", "?"),
                str(exc)[:200],
            )

        async for response in _delegate(self.backup, llm_request, stream):
            yield response
