# 💊 MedAssist AI

An agentic prescription and medication assistant. Photograph a prescription and
a **Google ADK multi-agent system** reads it, extracts every medicine, builds a
dosing schedule, sets up calendar and email reminders, and answers questions
grounded in your medical record.

The point of the project is the part you can watch: agents decide at runtime to
hand work to each other, and the UI streams every transfer and tool call as it
happens.

---

## Before you start

This repository ships **no credentials and no data**. `backend/.env`, the OAuth
files in `backend/credentials/`, both SQLite databases and `backend/uploads/`
are all gitignored, because between them they hold API keys, a Google refresh
token and a real medical record.

To run it you need to create `backend/.env` from the template. Everything in it
is optional except a model key, and the app tells you in the UI what is not
configured rather than failing.

If you have no key at all, skip to [Try it with no key](#try-it-with-no-key).

---

## Quick start

**Requirements:** Python 3.10 or newer, Node 18 or newer.

### Windows

```bat
start.cmd -Setup
```

That creates the virtualenv, installs both dependency sets, copies
`.env.example` to `.env` if it is missing, frees ports 8000 and 5173, and opens
each server in its own window. After the first run, plain `start.cmd` is enough.

```bat
stop.cmd
```

> `start.cmd` and `stop.cmd` are thin wrappers around the matching `.ps1`
> files. They exist because Windows blocks unsigned `.ps1` scripts by default,
> so `.\start.ps1` fails on a clean machine with an execution policy error. The
> wrappers pass `-ExecutionPolicy Bypass` for that one invocation, which avoids
> asking you to weaken the machine's policy.

### macOS / Linux

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
cp .env.example .env    # then add a GEMINI_API_KEY
```

```bash
.venv/bin/python -m uvicorn app.main:app --port 8000
```

```bash
cd frontend && npm install && npm run dev
```

Open **http://localhost:5173**. The API is on **http://localhost:8000**, with
interactive docs at `/docs`.

Get a free Gemini key at
[aistudio.google.com/apikey](https://aistudio.google.com/apikey).

> **OneDrive note:** if this folder is OneDrive-synced, filesystem watching is
> unreliable and `--reload` may not notice edits. Restart the server if a change
> seems to have no effect. The start scripts deliberately omit `--reload`.

### Try it with no key

```bash
cd backend && .venv/bin/python -m app.seed_demo
```

Loads a realistic prescription, schedule and dose history so every screen is
populated. `--clear` wipes it again. Chat and uploads still need a model, but
the dashboard, schedule, records and report are all fully explorable.

---

## Evaluating the extraction

`samples/` holds five rendered prescriptions plus `ground_truth.json` stating
what each one should extract to, so accuracy can be measured rather than
eyeballed.

| File | What it exercises |
| --- | --- |
| `01_clinic_typed.png` | `1-0-1`, `OD`, weekly Sunday dosing, and a "Review on **Monday**" trap |
| `02_hospital_tabular.png` | Table layout, `TDS` / `OD` / `BD` / `SOS`, empty-stomach timing |
| `03_handwritten.png` | Handwriting, the hardest OCR of the set, `0-0-1`, `HS` |
| `04_paediatric_syrup.png` | `every 8 hours` even spacing, `QID`, syrups, ongoing medicines |
| `05_chronic_repeat.png` | `continue` with no end date, 3-month courses, 5 medicines |

The "Review on Monday" trap is deliberate. An appointment weekday appearing
anywhere on the page must not become the dosing schedule, which is a bug this
codebase had and fixes in `_dosing_weekdays`.

Every prescriber, clinic and registration number is invented, each page is
watermarked SPECIMEN, and nothing controlled is prescribed. These are test
fixtures, not usable scripts.

---

## The agent system

Three specialists behind a coordinator, built with
[Google ADK](https://github.com/google/adk-python) (`google-adk` 2.x):

```
                    ┌──────────────────────────┐
                    │  medassist_coordinator   │   root, routes each request
                    └────────────┬─────────────┘
          ┌──────────────────────┼──────────────────────┐
          ▼                      ▼                      ▼
   ┌──────────────┐      ┌────────────────┐     ┌────────────────┐
   │document_agent│◄────►│medication_agent│◄───►│ assistant_agent│
   └──────────────┘      └────────────────┘     └────────────────┘
```

| Agent | Owns | Tools |
| --- | --- | --- |
| **Document Agent** | Reading scans, extraction via Gemini vision | 4 |
| **Medication Agent** | Schedules, end dates, Google Calendar, email reminders | 11 |
| **Assistant Agent** | Q&A grounded in the record, symptom log, doctor report | 12 |

### Transfers are decided at runtime

Agents are not chained by application logic. ADK gives each one a
`transfer_to_agent` tool and each **decides** when to hand off, based on what it
found and what was asked.

Sub-agents default to `mode='chat'`, and `disallow_transfer_to_parent` and
`disallow_transfer_to_peers` are left at their default `False`, so the four
agents form a full mesh. A document upload flows Coordinator to Document Agent
to Medication Agent with each hop chosen at runtime; ask "what is Metformin
for?" next and the Medication Agent transfers you straight to the Assistant
Agent without going back through the coordinator.

The agent tree is rebuilt per call rather than held as a module singleton,
because `sub_agents` mutates `parent_agent` on the children.

**Chat is the one-stop surface.** Attach a prescription to a chat message and
the whole pipeline runs inside the conversation, streamed over SSE, so the
handoffs are visible instead of hidden behind a spinner.

---

## Model routing

Set `OLLAMA_BASE_URL` and `OLLAMA_MODEL` and traffic splits by what the turn
actually needs:

- **The turn you attach a prescription to** goes to Gemini, which has the
  stronger vision. That includes the Document Agent's extraction calls, which
  happen later in the same turn.
- **Everything else**, routing, tool calls, chat and scheduling, goes to your
  own server. That is the bulk of the requests and most of the quota.

The decision is stamped once per turn by the runner, from whether the incoming
message actually carries an image. It is deliberately **not** inferred from
conversation history: once control moves to a sub-agent, ADK replays earlier
agents' replies as `role='user'` context
(`_present_other_agent_message` in `google.adk.flows.llm_flows.contents`), which
destroys any boundary you might try to read out of the history. An earlier
version of this code did infer it, and one upload pinned the whole rest of that
conversation to Gemini.

Two asymmetries are intentional:

- A **broken** local model falls back to Gemini. A **slow** one does not, because
  a cold model load looks exactly like a timeout, and converting that into a
  Gemini quota error hides the real cause.
- A failed **vision** turn does not fall back to the local model. A text-only
  model cannot see the page, so it would invent medicine names and doses. An
  honest failure beats a fabricated medical record.

Check what is really happening, at any time:

```bash
curl -s http://localhost:8000/api/llm/check
```

That reports whether your server answers, whether the configured model is on it,
and which models served the last turn. `/api/health` carries the same
`llm_last_turn` block. This matters because the model name shown in Settings
describes *configuration*: with the local box unreachable, every token comes
from Gemini while the UI still says "self-hosted".

> Behind an ngrok free tunnel, Ollama rejects the tunnel's `Host` header. Start
> it as `ngrok http 11434 --host-header="localhost:11434"`, or set
> `OLLAMA_HOST=0.0.0.0:11434` and `OLLAMA_ORIGINS=*`.

---

## How scheduling and reminders work

**Frequency parsing is deterministic Python, not the LLM.** The Document Agent
captures frequency and duration verbatim ("1-0-1", "x 5 days") and
`schedule_logic.py` turns those into concrete times and end dates. `1-0-1`,
`BD`, `TDS`, `QID`, `q6h`, `every 8 hours`, `twice daily`, `every Sunday` and
`8am and 8pm` all resolve, and `every 8 hours` spaces doses evenly, which
matters for antibiotics. LLMs are unreliable at date arithmetic; they are good
at reading messy handwriting. Each does the half it is good at.

**Reminders come in two independent forms:**

- *Google Calendar*: real recurring events on Google's servers, so they fire
  whether or not MedAssist is running. Optional. Without OAuth, the Schedule
  page exports an `.ics` file carrying the same events and alarms, which imports
  into Google Calendar, Apple Calendar or Outlook.
- *Email*: an APScheduler `BackgroundScheduler` inside the FastAPI process, not
  OS cron. It polls every minute asking which doses are due, with a 20 minute
  grace window so a brief restart does not lose a reminder, and
  send-once-per-slot deduplication. A second job at 00:05 retires finished
  courses and prunes old rows. **Email reminders only fire while the backend is
  running.**

---

## Configuration

Everything is optional except a model key. The app degrades gracefully and
reports in the UI what is not set up.

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | **Required** for uploads and, unless Ollama is configured, for chat. |
| `GEMINI_MODEL` | Defaults to `gemini-2.5-flash`. |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | Self-hosted model. Takes reasoning and tool calling; Gemini keeps vision. |
| `LLM_PROVIDER_MODE` | `auto` (split, default), `gemini`, or `ollama`. |
| `OPENAI_API_KEY` | Only used when `GEMINI_API_KEY` is empty. Needs `pip install 'google-adk[litellm]'`. |
| `SMTP_USER` / `SMTP_PASSWORD` | Reminder emails. Gmail needs an [App Password](https://myaccount.google.com/apppasswords). |
| `REMINDER_EMAIL` | Where reminders go. Also editable in Settings. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Google Calendar OAuth. Or drop `client_secret.json` into `backend/credentials/`. |
| `GOOGLE_REDIRECT_URI` | Defaults to `http://localhost:8000/api/google/callback`. Add this exact value as an authorised **redirect URI**, not a JavaScript origin. |
| `TIMEZONE` | IANA name, for example `Asia/Kolkata`. |

Two helper scripts verify integrations without going through the UI:

```bash
cd backend && .venv/bin/python check_llm.py
```

Checks reachability, lists the models on your Ollama server, and tests **tool
calling** specifically, since MedAssist routes everything through function calls
and a model that cannot emit them cannot run the agents however well it writes.
Add `--all` to probe every installed model rather than just the configured one.

```bash
cd backend && .venv/bin/python check_email.py
```

Reads `.env` directly and verifies the SMTP login. Add `--send` to actually
deliver a test message.

---

## Tests

All four run offline. No API key, no network. `pytest` is not in
`requirements.txt`, so each file also runs standalone:

```bash
cd backend && .venv/bin/python tests/test_schedule_logic.py
```

| File | Checks | Covers |
| --- | --- | --- |
| `test_schedule_logic.py` | 16 | Frequency and duration parsing, the logic that decides when you take medicine |
| `test_chat_upload.py` | 11 | The upload path end to end, against a stubbed model |
| `test_agent_flow.py` | 8 | Drives the real ADK tree with a scripted stub: asserts the coordinator actually transfers, the delegate's tool hits the database, and events reach the UI in the shape the frontend expects |
| `test_llm_routing.py` | 27 | Which model serves a turn, including the post-handoff history shape ADK produces |

62 checks total.

---

## API surface

41 endpoints, all under `/api`. Full interactive docs at
http://localhost:8000/docs.

| Area | Endpoints |
| --- | --- |
| **Chat** | `POST /chat`, `GET /chat/stream` (SSE), `GET`/`DELETE /chat/history`, `GET /chat/agents` |
| **Prescriptions** | `POST /prescriptions/upload`, `GET /prescriptions`, `GET`/`DELETE /prescriptions/{id}`, `GET /prescriptions/{id}/process`, `/file`, `/preview` |
| **Medications** | `GET /medications`, `PATCH`/`DELETE /medications/{id}`, `POST`/`DELETE /medications/{id}/calendar`, `POST /calendar/sync` |
| **Schedule** | `GET /schedule`, `GET /schedule/next`, `GET /schedule/export.ics`, `POST /doses` |
| **Record** | `GET /dashboard`, `GET /timeline`, `GET`/`POST /notes`, `DELETE /notes/{id}` |
| **Report** | `GET /report`, `GET /report/download`, `POST /report/email` |
| **System** | `GET /health`, `GET /llm/check`, `GET`/`PUT /settings`, `POST /settings/test-email`, `POST /reminders/run-now` |
| **Google OAuth** | `GET /google/status`, `/google/auth-url`, `/google/callback`, `POST /google/disconnect` |

---

## Project layout

```
backend/
  app/
    agents/
      agents.py            agent definitions, instructions, transfer mesh
      runner.py            ADK Runner; maps events onto the UI's SSE contract
      ollama_llm.py        self-hosted model as an ADK BaseLlm, plus routing
      schedule_logic.py    pure frequency/duration parsing, no LLM
      tools_document.py    ─┐
      tools_medication.py   ├─ 27 FunctionTools over the medical record
      tools_assistant.py   ─┘
    routers/               chat+SSE, prescriptions, medications, reports, system
    services/              calendar, email, reminder scheduler, reports, documents
    models.py              SQLAlchemy schema
    seed_demo.py           offline demo data
  tests/                   62 offline checks
  check_llm.py             Ollama reachability + tool-calling probe
  check_email.py           SMTP probe
frontend/
  src/
    components/AgentTrace.jsx   the multi-agent visualisation
    pages/                      Dashboard, Upload, Prescriptions, Schedule,
                                Chat, Report, Settings
samples/                   five specimen prescriptions + ground_truth.json
Deliverables/              written report, slide deck, walkthrough recording
```

Two SQLite files are created on first run: `medassist.db` (the medical record)
and `adk_sessions.db` (ADK conversation state, so chat context and the current
agent survive a restart).

---

## Where to look first

If you are evaluating this, these are the parts worth reading:

| Question | File |
| --- | --- |
| How is the multi-agent system actually wired? | `backend/app/agents/agents.py` |
| Are the handoffs real or staged? | `backend/app/agents/runner.py`, then `tests/test_agent_flow.py` |
| How is a self-hosted model integrated without LiteLLM? | `backend/app/agents/ollama_llm.py` |
| Is the scheduling trustworthy? | `backend/app/agents/schedule_logic.py`, `tests/test_schedule_logic.py` |
| How does a tool failure reach the model? | `backend/app/agents/_common.py` |

---

## Design notes

**Errors are values.** Every tool returns `{"status": "success"|"error",
"message": ...}` rather than raising, so a failure becomes something the agent
can read, explain and recover from instead of killing the turn.

**JSON-string tool arguments.** `save_prescription_details` takes
`medications_json` as a string rather than a nested array. Deeply nested schemas
are a common source of function-calling failures across models; a JSON string
round-trips reliably, is validated on arrival, and parse errors go back to the
agent so it can correct itself.

**No OCR library.** PDFs are rasterised page by page at 200 dpi with PyMuPDF and
handed to the vision model directly, because scanned prescriptions rarely carry
a text layer and a classical OCR pass mostly adds a lossy step.

---

## Known limits

- Single user, no authentication. It is designed to run on your own machine.
- Email reminders require the backend to be running. Calendar reminders do not.
- The Gemini free tier allows a limited number of requests per day. Uploads stop
  working when it is exhausted; configuring a local model keeps chat alive.
- Extraction quality on handwriting varies. `samples/03_handwritten.png` is
  included precisely so this is measurable rather than assumed.

---

## ⚠️ Medical disclaimer

MedAssist AI is a personal organisation tool, not a medical device. It can
misread a prescription. Always verify against the original document and follow
your doctor's and pharmacist's instructions. Nothing here is medical advice.
