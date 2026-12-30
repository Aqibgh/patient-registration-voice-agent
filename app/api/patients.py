"""REST API for patient records."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BeforeValidator
from sqlalchemy.orm import Session

from app.api.responses import ok
from app.api.security import require_api_key
from app.db import get_session
from app.models import Patient
from app.schemas import PatientCreate, PatientOut, PatientUpdate, Phone, UsDate, clean
from app.services import patients

router = APIRouter(prefix="/patients", tags=["patients"], dependencies=[Depends(require_api_key)])
Db = Annotated[Session, Depends(get_session)]
Blank = BeforeValidator(clean)


def out(patient: Patient) -> dict:
    return PatientOut.model_validate(patient).model_dump(mode="json")


def find_or_404(session: Session, patient_id: uuid.UUID) -> Patient:
    patient = patients.get_patient(session, patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found.")
    return patient


@router.get("")
def list_all(
    session: Db,
    last_name: Annotated[str | None, Blank] = None,
    date_of_birth: Annotated[UsDate | None, Blank, Query(description="MM/DD/YYYY or YYYY-MM-DD")] = None,
    phone_number: Annotated[Phone | None, Blank] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    found = patients.list_patients(session, last_name, date_of_birth, phone_number, limit, offset)
    return ok([out(p) for p in found])


@router.get("/{patient_id}")
def get_one(patient_id: uuid.UUID, session: Db):
    return ok(out(find_or_404(session, patient_id)))


@router.post("", status_code=201)
def create(body: PatientCreate, session: Db):
    patient = patients.add_patient(session, body)
    session.commit()
    return ok(out(patient))


@router.put("/{patient_id}")
def update(patient_id: uuid.UUID, body: PatientUpdate, session: Db):
    patient = patients.change_patient(session, find_or_404(session, patient_id), body)
    session.commit()
    return ok(out(patient))


@router.delete("/{patient_id}")
def delete(patient_id: uuid.UUID, session: Db):
    patient = patients.soft_delete(session, find_or_404(session, patient_id))
    session.commit()
    return ok({"patient_id": str(patient.patient_id), "deleted_at": patient.deleted_at.isoformat()})
