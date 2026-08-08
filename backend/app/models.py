"""SQLAlchemy ORM models — the persistent medical record."""
from __future__ import annotations

import enum
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    """Naive *local* wall-clock time.

    SQLite's DateTime column silently drops tzinfo, so storing aware UTC left
    naive UTC in the database, which the browser then parsed as local — every
    "uploaded 3 hours ago" was off by the UTC offset. The rest of the app is
    local-calendar based (``date.today()``), so local time is the consistent
    choice for this single-user app.
    """
    return datetime.now()


class MedicationStatus(str, enum.Enum):
    active = "active"
    completed = "completed"
    stopped = "stopped"


class ProcessingStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"


class Prescription(Base):
    __tablename__ = "prescriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(100))
    file_size: Mapped[int] = mapped_column(Integer, default=0)

    doctor_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    doctor_specialty: Mapped[str | None] = mapped_column(String(200), nullable=True)
    hospital: Mapped[str | None] = mapped_column(String(255), nullable=True)
    patient_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prescription_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    diagnosis: Mapped[str | None] = mapped_column(Text, nullable=True)

    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_engine: Mapped[str | None] = mapped_column(String(50), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)

    status: Mapped[ProcessingStatus] = mapped_column(
        Enum(ProcessingStatus), default=ProcessingStatus.pending
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    medications: Mapped[list["Medication"]] = relationship(
        back_populates="prescription",
        cascade="all, delete-orphan",
        order_by="Medication.id",
    )


class Medication(Base):
    __tablename__ = "medications"

    id: Mapped[int] = mapped_column(primary_key=True)
    prescription_id: Mapped[int] = mapped_column(
        ForeignKey("prescriptions.id", ondelete="CASCADE")
    )

    name: Mapped[str] = mapped_column(String(200))
    generic_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dosage: Mapped[str | None] = mapped_column(String(120), nullable=True)
    form: Mapped[str | None] = mapped_column(String(80), nullable=True)  # tablet / syrup / ...
    frequency: Mapped[str | None] = mapped_column(String(160), nullable=True)  # "twice daily"
    frequency_per_day: Mapped[int] = mapped_column(Integer, default=1)
    # JSON-encoded list of "HH:MM" strings
    times: Mapped[str] = mapped_column(Text, default="[]")
    duration_text: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duration_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # weekly meds: JSON list of ints, Monday=0 .. Sunday=6. Empty = every day.
    days_of_week: Mapped[str] = mapped_column(Text, default="[]")

    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    food_relation: Mapped[str | None] = mapped_column(String(60), nullable=True)

    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[MedicationStatus] = mapped_column(
        Enum(MedicationStatus), default=MedicationStatus.active
    )

    calendar_event_ids: Mapped[str] = mapped_column(Text, default="[]")
    email_reminders: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    prescription: Mapped["Prescription"] = relationship(back_populates="medications")
    doses: Mapped[list["DoseLog"]] = relationship(
        back_populates="medication", cascade="all, delete-orphan"
    )
    reminder_logs: Mapped[list["ReminderLog"]] = relationship(
        back_populates="medication", cascade="all, delete-orphan"
    )


class DoseLog(Base):
    """One row per taken/skipped dose — powers the adherence chart."""

    __tablename__ = "dose_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    medication_id: Mapped[int] = mapped_column(
        ForeignKey("medications.id", ondelete="CASCADE")
    )
    scheduled_date: Mapped[date] = mapped_column(Date)
    scheduled_time: Mapped[str] = mapped_column(String(5))  # "HH:MM"
    taken: Mapped[bool] = mapped_column(Boolean, default=True)
    logged_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    medication: Mapped["Medication"] = relationship(back_populates="doses")


class ReminderLog(Base):
    """Dedupe guard so the scheduler never double-sends a reminder email.

    The relationship exists purely so ORM deletes cascade. Without it the rows
    outlived their medication, and because SQLite reuses rowids a new medicine
    could inherit an old "already sent" record and go silently unreminded.
    """

    __tablename__ = "reminder_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    medication_id: Mapped[int] = mapped_column(
        ForeignKey("medications.id", ondelete="CASCADE")
    )
    scheduled_date: Mapped[date] = mapped_column(Date)
    scheduled_time: Mapped[str] = mapped_column(String(5))
    channel: Mapped[str] = mapped_column(String(20), default="email")
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    medication: Mapped["Medication"] = relationship(back_populates="reminder_logs")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(String(80), default="default", index=True)
    role: Mapped[str] = mapped_column(String(20))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    # Which ADK agent produced this turn, e.g. "assistant_agent"
    agent: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # JSON: [{"type":"transfer","to":"medication_agent"}, {"type":"tool","name":"..."}]
    trace: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SymptomNote(Base):
    __tablename__ = "symptom_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    note: Mapped[str] = mapped_column(Text)
    severity: Mapped[int] = mapped_column(Integer, default=3)  # 1..5
    noted_on: Mapped[date] = mapped_column(Date, default=lambda: date.today())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppSetting(Base):
    """Tiny key/value store for user-editable settings (email, timezone…)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
