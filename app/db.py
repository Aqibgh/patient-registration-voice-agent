"""Database engine and per-request session."""
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import DeclarativeBase, Session

from app.config import get_settings


class Base(DeclarativeBase):
    pass


@lru_cache
def get_engine() -> Engine:
    url = get_settings().sqlalchemy_url
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    # prepare_threshold=None: prepared statements break behind transaction poolers.
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=3,
        connect_args={"connect_timeout": 10, "prepare_threshold": None},
    )


def create_tables() -> None:
    from app import models  # noqa: F401 - registers the tables

    try:
        Base.metadata.create_all(get_engine())
    except (IntegrityError, ProgrammingError):
        # Two instances started together and the other one created a table first.
        Base.metadata.create_all(get_engine())


def get_session() -> Iterator[Session]:
    with Session(get_engine(), expire_on_commit=False) as session:
        yield session
