"""Verify prescription upload through chat, without spending Gemini quota.

Drives the real FastAPI routes with a scripted model standing in for Gemini,
so it exercises the actual chat endpoint: attachment reaches the agents, the
document agent's tool writes to the database, and the stream reports the
finished prescription back to the UI.
"""
from __future__ import annotations

import json
import sys
import uuid
import warnings
from collections.abc import AsyncGenerator
from pathlib import Path

warnings.filterwarnings("ignore")
BACKEND = Path(__file__).resolve().parent.parent
SAMPLES = BACKEND.parent / "samples"
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402
from google.adk.models.base_llm import BaseLlm  # noqa: E402
from google.adk.models.llm_response import LlmResponse  # noqa: E402
from google.genai import types  # noqa: E402

SAW_IMAGE = {"value": False}

MEDS = json.dumps([
    {"name": "Amoxicillin", "dosage": "500 mg", "frequency": "TDS",
     "duration": "5 days", "instructions": "after food"},
    {"name": "Pantoprazole", "dosage": "40 mg", "frequency": "OD",
     "duration": "10 days", "instructions": "before breakfast"},
])


class ScriptedLlm(BaseLlm):
    """Pretends to be the vision model, then the medication agent."""

    model: str = "scripted-stub"

    async def generate_content_async(
        self, llm_request, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        si = (llm_request.config.system_instruction or "") if llm_request.config else ""
        tools = set(llm_request.tools_dict or {})

        # Did the picture actually reach the model?
        for content in llm_request.contents or []:
            for part in content.parts or []:
                blob = getattr(part, "inline_data", None)
                if blob is not None and getattr(blob, "data", None):
                    SAW_IMAGE["value"] = True

        called = {
            p.function_response.name
            for c in llm_request.contents or []
            for p in c.parts or []
            if p.function_response
        }
        # prescription_id is injected into the prompt by the chat route
        pid = 1
        for c in llm_request.contents or []:
            for p in c.parts or []:
                if p.text and "prescription_id:" in p.text:
                    pid = int(p.text.split("prescription_id:")[1].split(".")[0].strip())

        def call(name, args):
            return LlmResponse(content=types.Content(
                role="model", parts=[types.Part.from_function_call(name=name, args=args)]))

        def say(text):
            return LlmResponse(content=types.Content(
                role="model", parts=[types.Part.from_text(text=text)]))

        if "Coordinator" in si:
            yield call("transfer_to_agent", {"agent_name": "document_agent"})
            return

        if "Document Agent" in si:
            if "save_prescription_details" not in called:
                yield call("save_prescription_details", {
                    "prescription_id": pid, "medications_json": MEDS,
                    "doctor_name": "Dr. Imran Qureshi",
                    "hospital": "Northfield General Hospital",
                    "patient_name": "Priya Deshmukh",
                    "prescription_date": "2026-08-05",
                    "diagnosis": "Acute bacterial tonsillitis",
                    "summary": "Antibiotic course with stomach protection.",
                })
                return
            yield call("transfer_to_agent", {"agent_name": "medication_agent"})
            return

        if "Medication Agent" in si:
            if "build_schedule_for_prescription" not in called and "build_schedule_for_prescription" in tools:
                yield call("build_schedule_for_prescription", {"prescription_id": pid})
                return
            yield say("Amoxicillin 500 mg three times a day for 5 days, and Pantoprazole "
                      "40 mg once daily for 10 days. Want reminders?")
            return

        yield say("(stub)")


def main() -> int:
    from app.agents import agents as A
    from app.agents import runner as R
    from app.database import init_db
    from app.main import app

    init_db()
    A.resolve_model = lambda: ScriptedLlm()
    R.reset_runner()

    client = TestClient(app)
    session = f"chatup-{uuid.uuid4().hex[:6]}"

    # 1. the composer uploads the file
    img = (SAMPLES / "02_hospital_tabular.png").read_bytes()
    up = client.post("/api/prescriptions/upload",
                     files={"file": ("rx.png", img, "image/png")})
    assert up.status_code == 201, up.text
    pid = up.json()["id"]

    # 2. it is sent as part of a chat turn
    events = []
    with client.stream("GET", "/api/chat/stream", params={
        "message": "Please read this and set up my schedule",
        "session_id": session, "prescription_id": pid,
    }) as resp:
        for line in resp.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))

    kinds = [e["type"] for e in events]
    transfers = [e for e in events if e["type"] == "transfer"]
    tools = [e["name"] for e in events if e["type"] == "tool"]
    texts = [e for e in events if e["type"] == "text"]
    done = next((e for e in events if e["type"] == "done"), {})
    rx = done.get("prescription") or {}

    for e in events:
        if e["type"] == "transfer":
            print(f"  TRANSFER  {e['label']}")
        elif e["type"] == "tool":
            print(f"  TOOL      {e['name']}")
        elif e["type"] == "text":
            print(f"  ANSWER    {e['content'][:90]}")

    # 3. history should remember the attachment
    hist = client.get("/api/chat/history", params={"session_id": session}).json()
    user_row = next((m for m in hist if m["role"] == "user"), {})
    has_clip = any(t.get("type") == "attachment" for t in (user_row.get("trace") or []))

    checks = [
        ("the image reached the model", SAW_IMAGE["value"]),
        ("coordinator handed off to the document agent",
         any(t["to"] == "document_agent" for t in transfers)),
        ("document agent handed off to the medication agent",
         any(t["to"] == "medication_agent" for t in transfers)),
        ("prescription details were saved", "save_prescription_details" in tools),
        ("schedule was built", "build_schedule_for_prescription" in tools),
        ("the user got an answer", bool(texts)),
        ("prescription came back marked completed", rx.get("status") == "completed"),
        ("medicines were extracted", len(rx.get("medications", [])) == 2),
        ("dose times were computed",
         all(m.get("times") for m in rx.get("medications", []))),
        ("history records the attachment", has_clip),
        ("no error event", "error" not in kinds),
    ]
    print()
    failed = 0
    for label, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
        failed += 0 if ok else 1

    if rx.get("medications"):
        print("\n  extracted:")
        for m in rx["medications"]:
            print(f"    {m['name']:14s} {m['dosage'] or '':8s} {m['times']}  ends {m['end_date']}")

    print(f"\n{len(checks) - failed}/{len(checks)} checks passed")

    # tidy up the row this test created
    client.delete(f"/api/prescriptions/{pid}")
    R.reset_runner()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
