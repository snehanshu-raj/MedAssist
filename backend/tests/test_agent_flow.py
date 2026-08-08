"""Drive the real ADK agent tree with a scripted stub model — no API key needed.

Proves that:
  - the coordinator's ``transfer_to_agent`` call actually moves control,
  - the delegate's tool call executes against the real database,
  - ``runner.iter_turn`` maps ADK events onto the UI's SSE contract.

Run with:

    .venv\\Scripts\\python tests/test_agent_flow.py
"""
from __future__ import annotations

import asyncio
import sys
import uuid
import warnings
from collections.abc import AsyncGenerator
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google.adk.models.base_llm import BaseLlm  # noqa: E402
from google.adk.models.llm_response import LlmResponse  # noqa: E402
from google.genai import types  # noqa: E402


class ScriptedLlm(BaseLlm):
    """Replays fixed model turns, keyed by which agent is asking."""

    model: str = "scripted-stub"

    async def generate_content_async(
        self, llm_request, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        # Each agent's system instruction names its role, so we can tell who is calling.
        si = (llm_request.config.system_instruction or "") if llm_request.config else ""
        tool_names = set(llm_request.tools_dict or {})

        already_called = {
            part.function_response.name
            for content in llm_request.contents or []
            for part in content.parts or []
            if part.function_response
        }

        def call(name, args):
            return LlmResponse(
                content=types.Content(
                    role="model", parts=[types.Part.from_function_call(name=name, args=args)]
                )
            )

        def say(text):
            return LlmResponse(
                content=types.Content(role="model", parts=[types.Part.from_text(text=text)])
            )

        if "Coordinator" in si and "transfer_to_agent" not in already_called:
            yield call("transfer_to_agent", {"agent_name": "assistant_agent"})
            return

        if "Assistant Agent" in si:
            if "get_active_medications" in tool_names and "get_active_medications" not in already_called:
                yield call("get_active_medications", {})
                return
            yield say("You're currently taking your prescribed medicines.")
            return

        yield say("(stub fallback)")


async def run_turn_with_stub() -> list[dict]:
    from app.agents import agents as A
    from app.agents import runner as R

    original_resolve = A.resolve_model
    A.resolve_model = lambda: ScriptedLlm()
    R.reset_runner()

    events: list[dict] = []
    try:
        # A fresh session each run: ADK persists sessions and resumes whichever
        # agent was last transferred to, so a reused id would skip the handoff.
        session_id = f"stub-test-{uuid.uuid4().hex[:8]}"
        message = R.build_message("What medicines am I currently taking?")
        async for event in R.iter_turn(message, session_id=session_id):
            events.append(event)
    finally:
        A.resolve_model = original_resolve
        R.reset_runner()
    return events


def main() -> int:
    from app.database import init_db

    init_db()
    events = asyncio.run(run_turn_with_stub())

    transfers = [e for e in events if e["type"] == "transfer"]
    tools = [e for e in events if e["type"] == "tool"]
    results = [e for e in events if e["type"] == "tool_result"]
    texts = [e for e in events if e["type"] == "text"]

    checks = [
        (
            "coordinator transfers to assistant_agent",
            any(
                t["to"] == "assistant_agent" and t["from"] == "medassist_coordinator"
                for t in transfers
            ),
        ),
        (
            "transfer label is human readable",
            any("Coordinator" in t["label"] and "Assistant Agent" in t["label"] for t in transfers),
        ),
        ("delegate invokes a real tool", any(t["name"] == "get_active_medications" for t in tools)),
        (
            "tool name is humanised for the UI",
            any(t["label"] == "Looking up active medicines" for t in tools),
        ),
        ("tool reached the database", bool(results) and all(r["ok"] for r in results)),
        ("exactly one final text event", len(texts) == 1),
        (
            "final text is attributed to the delegate",
            bool(texts) and texts[0]["agent"] == "assistant_agent",
        ),
        (
            "transfer_to_agent is not leaked as a tool step",
            not any(t["name"] == "transfer_to_agent" for t in tools),
        ),
    ]

    failed = 0
    for label, passed in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {label}")
        failed += 0 if passed else 1

    print(f"\n{len(checks) - failed}/{len(checks)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
