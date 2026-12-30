"""First appointments, on a made-up clinic schedule.

Times are the clinic's local time. A unique constraint on the start time means
two callers can never hold the same slot.
"""
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Appointment, Patient, utcnow

TIMES = (time(9, 0), time(11, 30), time(14, 30))
HOLIDAYS = {(1, 1), (7, 4), (12, 25)}
DAYS_AHEAD = 14


def working_days(today: date) -> list[date]:
    days = (today + timedelta(days=n) for n in range(1, DAYS_AHEAD + 1))
    return [d for d in days if d.weekday() < 5 and (d.month, d.day) not in HOLIDAYS]


def open_slots(session: Session) -> list[datetime]:
    """Up to three free times, each on a different day and time of day where possible."""
    days = working_days(utcnow().date())
    taken = set(session.scalars(select(Appointment.starts_at).where(Appointment.starts_at >= datetime.combine(days[0], time()))))
    slots = []
    for day in days:
        first = len(slots)
        for hour in TIMES[first:] + TIMES[:first]:
            if datetime.combine(day, hour) not in taken:
                slots.append(datetime.combine(day, hour))
                break
        if len(slots) == len(TIMES):
            break
    return slots


def book(session: Session, patient: Patient, slot_id: str) -> Appointment | None:
    """Book a time, or move the patient's existing booking to it. None if the time is not available."""
    try:
        starts_at = datetime.strptime(slot_id, "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    if starts_at.date() not in working_days(utcnow().date()) or starts_at.time() not in TIMES:
        return None
    appointment = session.scalar(select(Appointment).where(Appointment.patient_id == patient.patient_id))
    if appointment is None:
        appointment = Appointment(patient_id=patient.patient_id)
        session.add(appointment)
    appointment.starts_at = starts_at
    try:
        session.commit()
    except IntegrityError:  # someone else has it
        session.rollback()
        return None
    return appointment


def as_options(slots: list[datetime]) -> list[dict[str, Any]]:
    return [{"slot_id": f"{slot:%Y-%m-%dT%H:%M}", "say": spoken_time(slot)} for slot in slots]


def spoken_time(moment: datetime) -> str:
    return f"{moment:%A, %B} {moment.day} at {moment.hour % 12 or 12}:{moment:%M %p}"
