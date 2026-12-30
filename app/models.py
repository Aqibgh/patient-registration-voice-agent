"""Tables. The constraints repeat the key rules in schemas.py, so bad data is
rejected even if something writes to the database directly."""
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON, CheckConstraint, Date, DateTime, ForeignKey, Index, String, Text, TypeDecorator, Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class UTCDateTime(TypeDecorator):
    """Always hands back timezone-aware UTC (SQLite drops the timezone)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (
        CheckConstraint("sex IN ('Male', 'Female', 'Other', 'Decline to Answer')", name="ck_patient_sex"),
        CheckConstraint("length(first_name) BETWEEN 1 AND 50", name="ck_patient_first_name"),
        CheckConstraint("length(last_name) BETWEEN 1 AND 50", name="ck_patient_last_name"),
        CheckConstraint("length(phone_number) = 10", name="ck_patient_phone"),
        CheckConstraint("length(state) = 2", name="ck_patient_state"),
        CheckConstraint("length(zip_code) IN (5, 10)", name="ck_patient_zip"),
        Index("ix_patients_phone_number", "phone_number"),
        Index("ix_patients_last_name", "last_name"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    first_name: Mapped[str] = mapped_column(String(50))
    last_name: Mapped[str] = mapped_column(String(50))
    date_of_birth: Mapped[date] = mapped_column(Date)
    sex: Mapped[str] = mapped_column(String(20))
    # Not unique: families often share one phone number.
    phone_number: Mapped[str] = mapped_column(String(10))
    email: Mapped[str | None] = mapped_column(String(254))
    address_line_1: Mapped[str] = mapped_column(String(200))
    address_line_2: Mapped[str | None] = mapped_column(String(100))
    city: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(2))
    zip_code: Mapped[str] = mapped_column(String(10))
    insurance_provider: Mapped[str | None] = mapped_column(String(100))
    insurance_member_id: Mapped[str | None] = mapped_column(String(50))
    preferred_language: Mapped[str] = mapped_column(String(50), default="English")
    emergency_contact_name: Mapped[str | None] = mapped_column(String(100))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Call(Base):
    """One phone call: the details waiting for the caller's yes, then the transcript."""

    __tablename__ = "calls"

    call_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("patients.patient_id"))
    # draft_state: none -> pending (read back, not yet confirmed) -> saved
    draft_state: Mapped[str] = mapped_column(String(10), default="none")
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Set when the draft updates an existing patient instead of creating one.
    draft_patient_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # in_progress, registered, updated, dropped_before_confirmation, not_completed
    outcome: Mapped[str] = mapped_column(String(40), default="in_progress")
    # Wrong phone and date-of-birth pairs given in this call.
    failed_identity_checks: Mapped[int] = mapped_column(default=0, server_default="0")
    ended_reason: Mapped[str | None] = mapped_column(String(150))
    transcript: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Appointment(Base):
    """A first visit. One per patient, and one patient per time."""

    __tablename__ = "appointments"

    appointment_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.patient_id"), unique=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, unique=True)  # clinic local time
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
