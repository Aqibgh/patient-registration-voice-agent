"""Application entry point."""
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api import dashboard, patients, vapi
from app.api.responses import add_error_handlers, ok
from app.db import create_tables, get_session

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_tables()
    yield


app = FastAPI(title="Patient Registration", version="1.0.0", lifespan=lifespan)
add_error_handlers(app)
app.include_router(patients.router)
app.include_router(vapi.router)
app.include_router(dashboard.router)


@app.get("/health", tags=["health"])
def health(session: Session = Depends(get_session)):
    session.execute(text("SELECT 1"))
    return ok({"status": "ok"})
