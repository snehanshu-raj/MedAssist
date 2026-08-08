"""MedAssist AI — FastAPI application entrypoint."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .database import init_db
from .routers import chat, medications, prescriptions, reports, system
from .services import reminder_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("medassist")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    reminder_scheduler.start()
    log.info("MedAssist AI ready — LLM provider: %s", settings.llm_provider)
    if settings.llm_provider == "none":
        log.warning(
            "No GEMINI_API_KEY set. Upload and chat will return a clear error until "
            "you add one to backend/.env (free key: https://aistudio.google.com/apikey)."
        )
    yield
    reminder_scheduler.stop()


app = FastAPI(
    title="MedAssist AI",
    description=(
        "Agentic prescription and medication management. A Google ADK multi-agent "
        "system (Document → Medication → Assistant) reads prescriptions, builds "
        "schedules, sets reminders and answers questions."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(prescriptions.router)
app.include_router(medications.router)
app.include_router(chat.router)
app.include_router(reports.router)
app.include_router(system.router)


@app.get("/")
def root() -> dict:
    return {
        "name": "MedAssist AI",
        "docs": "/docs",
        "agents": ["document_agent", "medication_agent", "assistant_agent"],
    }
