"""Patient records: the only code that reads or writes the patients table.
The REST API and the voice agent both go through here."""
import uuid
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Patient, utcnow
from app.schemas import PatientCreate, PatientUpdate


def list_patients(
    session: Session,
    last_name: str | None = None,
    date_of_birth: date | None = None,
    phone_number: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Patient]:
    query = select(Patient).where(Patient.deleted_at.is_(None))
    if last_name:
        query = query.where(func.lower(Patient.last_name) == last_name.lower())
    if date_of_birth:
        query = query.where(Patient.date_of_birth == date_of_birth)
    if phone_number:
        query = query.where(Patient.phone_number == phone_number)
    query = query.order_by(Patient.created_at.desc(), Patient.patient_id).limit(limit).offset(offset)
    return list(session.scalars(query))


def get_patient(session: Session, patient_id: uuid.UUID) -> Patient | None:
    patient = session.get(Patient, patient_id)
    return patient if patient and patient.deleted_at is None else None


def add_patient(session: Session, data: PatientCreate) -> Patient:
    """Adds without committing, so a caller can save other rows in the same step."""
    patient = Patient(**data.model_dump(mode="python"))
    session.add(patient)
    session.flush()
    return patient


def change_patient(session: Session, patient: Patient, data: PatientUpdate) -> Patient:
    changes: dict[str, Any] = data.model_dump(mode="python", exclude_unset=True)
    for name, value in changes.items():
        setattr(patient, name, value)
    session.flush()
    return patient


def soft_delete(session: Session, patient: Patient) -> Patient:
    patient.deleted_at = utcnow()
    session.flush()
    return patient
