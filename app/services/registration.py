"""What the voice agent can do during a call.

Saving takes two steps on purpose:
  1. review_details checks everything and stores a draft. The read-back text is
     written here, from the draft, not by the language model.
  2. save_details takes no patient data. It saves the stored draft.
So the caller hears exactly what will be saved, and the model cannot change a
detail between the caller's "yes" and the database.
"""
import json
import logging
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.models import Call, Patient, utcnow
from app.schemas import (
    STATES, PatientCreate, PatientUpdate, check_phone, field_errors, parse_date,
)
from app.services import patients

log = logging.getLogger("registration")
STATE_NAMES = {code: name.title() for name, code in STATES.items() if name != "washington dc"}

LABELS = {
    "first_name": "first name", "last_name": "last name", "date_of_birth": "date of birth",
    "sex": "sex", "phone_number": "phone number", "email": "email",
    "address_line_1": "street address", "address_line_2": "apartment or unit", "city": "city",
    "state": "state", "zip_code": "ZIP code", "insurance_provider": "insurance provider",
    "insurance_member_id": "insurance member ID", "preferred_language": "preferred language",
    "emergency_contact_name": "emergency contact", "emergency_contact_phone": "emergency contact phone",
}


def get_call(session: Session, call_id: str) -> Call:
    call = session.get(Call, call_id)
    if call is None:
        call = Call(call_id=call_id, draft_state="none", outcome="in_progress")
        session.add(call)
        session.flush()
    return call


# --- Tools the agent calls -------------------------------------------------


def find_patient(session: Session, call_id: str, args: dict[str, Any]) -> dict[str, Any]:
    """Is this phone number already registered? Shares names only, nothing else."""
    try:
        phone = check_phone(str(args.get("phone_number") or ""))
    except ValueError as error:
        return invalid([{"field": "phone_number", "message": str(error)}])
    found = patients.list_patients(session, phone_number=phone, limit=5)
    if not found:
        return {"status": "not_found", "next": "Carry on with a new registration."}
    return {
        "status": "found",
        "names": [f"{p.first_name} {p.last_name}" for p in found],
        "next": "Say we may already have a record for that name and ask if they want to update it. "
                "If yes, ask for the date of birth on file. If it is a different person, register them as new.",
    }


def review_details(session: Session, call_id: str, args: dict[str, Any]) -> dict[str, Any]:
    """Check the details, store them as a draft and return the text to read back."""
    details = {k: v for k, v in args.items() if v not in (None, "")}
    existing_phone = details.pop("existing_phone_number", None)
    existing_birth_date = details.pop("existing_date_of_birth", None)
    offered = details.pop("optional_details_offered", True)
    patient = None

    if existing_phone or existing_birth_date:
        matches = match_existing(session, existing_phone, existing_birth_date)
        if len(matches) != 1:
            log_event("existing_patient_not_matched", call_id, matches=len(matches))
            return {
                "status": "not_verified",
                "next": "Say those details do not match one record, without saying which part is wrong. "
                        "Ask for the phone number and date of birth on file once more. "
                        "If it fails again, offer a new registration.",
            }
        patient = matches[0]
        if "address_line_1" in details:  # a new street address must not keep the old unit number
            details.setdefault("address_line_2", None)

    try:
        model = PatientUpdate(**details) if patient else PatientCreate(**details)
    except ValidationError as error:
        problems = field_errors(error.errors())
        log_event("details_rejected", call_id, fields=[p["field"] for p in problems])
        return invalid(problems)

    if patient is None and offered is False:
        return {
            "status": "offer_optional_details",
            "next": "The required details are fine. Offer insurance information, emergency contact and preferred "
                    "language now, then call review_details again with everything.",
        }

    call = get_call(session, call_id)
    draft = model.model_dump(mode="json", exclude_unset=patient is not None)
    patient_id = patient.patient_id if patient else None
    corrected = {}
    if call.draft_state == "pending" and call.draft_patient_id == patient_id:
        corrected = corrections(call.draft, draft)
    call.draft = draft
    call.draft_patient_id = patient_id
    call.draft_state = "pending"
    session.commit()
    if corrected:
        return {
            "status": "ready_to_confirm",
            "read_back": read_back(corrected),
            "next": "The caller already heard the rest. Read back only this correction, then ask if everything is "
                    "correct now. Only a clear yes means save_details.",
        }
    return {
        "status": "ready_to_confirm",
        "read_back": read_back(call.draft),
        "next": "Read all of read_back to the caller, then ask if everything is correct. "
                "Only a clear yes means save_details. For any change, call review_details again.",
    }


def save_details(session: Session, call_id: str, args: dict[str, Any]) -> dict[str, Any]:
    """Save the draft the caller confirmed. Safe to call twice."""
    call = get_call(session, call_id)
    if call.draft_state == "none" or call.draft is None:
        return {"status": "nothing_to_save", "next": "Call review_details first and read the details back."}

    if call.draft_state == "saved":
        patient = session.get(Patient, call.patient_id)
        return saved(patient)

    if call.draft_patient_id:
        patient = patients.get_patient(session, call.draft_patient_id)
        if patient is None:
            return {"status": "failed", "next": "Say the record is no longer available and offer a new registration."}
        patients.change_patient(session, patient, PatientUpdate(**call.draft))
        call.outcome = "updated"
    else:
        patient = patients.add_patient(session, PatientCreate(**call.draft))
        call.outcome = "registered"
    call.patient_id = patient.patient_id
    call.draft_state = "saved"
    session.commit()  # patient and call are saved together, or not at all
    log_event("patient_saved", call_id, outcome=call.outcome, patient_id=str(patient.patient_id), data=call.draft)
    return saved(patient)


TOOLS = {"find_patient": find_patient, "review_details": review_details, "save_details": save_details}


# --- End of call -----------------------------------------------------------


def finish_call(
    session: Session, call_id: str, ended_reason: str | None, transcript: str | None, ended_at: datetime | None
) -> None:
    """Store the transcript, and mark calls that dropped before the caller confirmed."""
    call = get_call(session, call_id)
    call.ended_reason = (ended_reason or "")[:150] or None
    call.transcript = transcript
    call.ended_at = ended_at or utcnow()
    if call.draft_state == "pending":
        call.outcome = "dropped_before_confirmation"
    elif call.outcome == "in_progress":
        call.outcome = "not_completed"
    session.commit()
    log_event("call_ended", call_id, outcome=call.outcome, reason=call.ended_reason)


# --- Helpers ---------------------------------------------------------------


def match_existing(session: Session, phone: Any, birth_date: Any) -> list[Patient]:
    try:
        return patients.list_patients(
            session, phone_number=check_phone(str(phone or "")), date_of_birth=parse_date(str(birth_date or ""))
        )
    except ValueError:
        return []


def invalid(problems: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "status": "needs_correction",
        "problems": [f"{LABELS.get(p['field'], p['field'])} {p['message']}" for p in problems],
        "next": "Ask the caller again for only these details. Keep everything else.",
    }


def saved(patient: Patient) -> dict[str, Any]:
    return {
        "status": "saved",
        "first_name": patient.first_name,
        "next": "Tell the caller by first name that they are all set, say goodbye, then end the call.",
    }


def digits(value: str) -> str:
    return " ".join(value)


def spoken_phone(value: str) -> str:
    return f"{digits(value[:3])}, {digits(value[3:6])}, {digits(value[6:])}"


def spoken(name: str, value: str) -> str:
    """Write a value the way a person would say it."""
    if name == "last_name":
        return f"{value}, spelled {'-'.join(c for c in value.upper() if c != ' ')}"
    if name in ("phone_number", "emergency_contact_phone"):
        return spoken_phone(value)
    if name == "date_of_birth":
        day = datetime.strptime(value, "%m/%d/%Y")
        return f"{day:%B} {day.day}, {day.year}"
    if name == "zip_code":
        return digits(value.replace("-", ""))
    if name == "state":
        return STATE_NAMES[value]
    if name == "insurance_member_id":
        return digits(value)
    if name == "email":
        return value.replace("@", " at ").replace(".", " dot ")
    return value


def corrections(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """The changed details, if there are only a few. Otherwise nothing, and everything is read again."""
    changed = {name: value for name, value in after.items() if value != before.get(name)}
    removed = any(before[name] and not after.get(name) for name in before)
    return changed if len(changed) <= 3 and not removed else {}


def read_back(draft: dict[str, Any]) -> str:
    return ". ".join(f"{LABELS[name]}: {spoken(name, value)}" for name, value in draft.items() if value) + "."


def log_event(event: str, call_id: str, **details: Any) -> None:
    log.info(json.dumps({"event": event, "call_id": call_id, **details}, ensure_ascii=False))
