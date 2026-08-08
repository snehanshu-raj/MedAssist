"""Pydantic response/request schemas for the HTTP layer."""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _loads(v: Any) -> list:
    if isinstance(v, str):
        try:
            parsed = json.loads(v or "[]")
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return v or []


class MedicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    prescription_id: int
    name: str
    generic_name: str | None = None
    dosage: str | None = None
    form: str | None = None
    frequency: str | None = None
    frequency_per_day: int = 1
    times: list[str] = []
    duration_text: str | None = None
    duration_days: int | None = None
    days_of_week: list[int] = []
    instructions: str | None = None
    purpose: str | None = None
    food_relation: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    status: str
    calendar_event_ids: list[str] = []
    email_reminders: bool = False

    _p_times = field_validator("times", "days_of_week", "calendar_event_ids", mode="before")(_loads)

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, v: Any) -> str:
        return getattr(v, "value", v)


class PrescriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    stored_name: str
    mime_type: str
    file_size: int = 0
    doctor_name: str | None = None
    doctor_specialty: str | None = None
    hospital: str | None = None
    patient_name: str | None = None
    prescription_date: date | None = None
    diagnosis: str | None = None
    summary: str | None = None
    ocr_engine: str | None = None
    confidence: float = 0.0
    status: str
    error: str | None = None
    uploaded_at: datetime
    medications: list[MedicationOut] = []

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, v: Any) -> str:
        return getattr(v, "value", v)


class PrescriptionListOut(PrescriptionOut):
    """Same shape minus the heavy raw text — medications still included."""


class MedicationUpdate(BaseModel):
    name: str | None = None
    dosage: str | None = None
    frequency: str | None = None
    frequency_per_day: int | None = None
    times: list[str] | None = None
    days_of_week: list[int] | None = None
    duration_days: int | None = None
    instructions: str | None = None
    purpose: str | None = None
    food_relation: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    status: str | None = None
    email_reminders: bool | None = None


class ScheduleSlot(BaseModel):
    time: str
    medication_id: int
    medication: str
    dosage: str | None = None
    food_relation: str | None = None
    instructions: str | None = None
    taken: bool = False
    dose_log_id: int | None = None


class DaySchedule(BaseModel):
    day: date
    slots: list[ScheduleSlot]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str = "default"


class TraceStep(BaseModel):
    type: str            # transfer | tool | agent
    name: str
    detail: str | None = None


class ChatResponse(BaseModel):
    reply: str
    agent: str | None = None
    trace: list[TraceStep] = []
    session_id: str = "default"


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    agent: str | None = None
    trace: list[dict] = []
    created_at: datetime

    @field_validator("trace", mode="before")
    @classmethod
    def _trace(cls, v: Any) -> list:
        return _loads(v)


class SymptomNoteIn(BaseModel):
    note: str = Field(min_length=1)
    severity: int = Field(default=3, ge=1, le=5)
    noted_on: date | None = None


class SymptomNoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    note: str
    severity: int
    noted_on: date
    created_at: datetime


class DoseLogIn(BaseModel):
    medication_id: int
    scheduled_date: date
    scheduled_time: str
    taken: bool = True


class DashboardStats(BaseModel):
    total_prescriptions: int
    active_medications: int
    completed_medications: int
    doses_today: int
    doses_taken_today: int
    adherence_7d: float
    next_dose: ScheduleSlot | None = None
    ending_soon: list[MedicationOut] = []
    recent_uploads: list[PrescriptionListOut] = []
    adherence_series: list[dict] = []


class SettingsOut(BaseModel):
    reminder_email: str = ""
    timezone: str = "Asia/Kolkata"
    llm_provider: str = "none"
    llm_model: str = ""
    email_configured: bool = False
    google_calendar_connected: bool = False
    google_configured: bool = False


class SettingsIn(BaseModel):
    reminder_email: str | None = None
    timezone: str | None = None


class ReportOut(BaseModel):
    generated_at: datetime
    markdown: str
    patient_name: str | None = None
    active_medications: list[MedicationOut] = []
    completed_medications: list[MedicationOut] = []
    prescriptions: list[PrescriptionListOut] = []
    symptom_notes: list[SymptomNoteOut] = []
    adherence_7d: float = 0.0
