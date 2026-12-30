"""A small read-only page showing patients and calls."""
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.security import require_api_key
from app.db import get_session
from app.models import Appointment, Call
from app.services import patients

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")


@router.get("/")
def home():
    return RedirectResponse("/dashboard")


@router.get("/dashboard", response_class=HTMLResponse, dependencies=[Depends(require_api_key)])
def dashboard(request: Request, session: Annotated[Session, Depends(get_session)], last_name: str = ""):
    calls = session.scalars(select(Call).order_by(Call.created_at.desc()).limit(25)).all()
    visits = {a.patient_id: a.starts_at for a in session.scalars(select(Appointment))}
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {"patients": patients.list_patients(session, last_name=last_name.strip()), "calls": calls, "visits": visits,
         "last_name": last_name},
    )
