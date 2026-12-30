"""One response shape for the whole API: {"data": ..., "error": ...}."""
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.schemas import field_errors

log = logging.getLogger("api")


def ok(data: Any) -> dict[str, Any]:
    return {"data": data, "error": None}


def failure(status: int, message: str, fields: list[dict] | None = None, headers: dict | None = None) -> JSONResponse:
    error: dict[str, Any] = {"message": message}
    if fields:
        error["fields"] = fields
    return JSONResponse({"data": None, "error": error}, status_code=status, headers=headers)


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(_: Request, error: HTTPException) -> JSONResponse:
        return failure(error.status_code, str(error.detail), headers=error.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
        errors = error.errors()
        if any(e["type"] == "json_invalid" for e in errors):
            return failure(400, "The request body is not valid JSON.")
        return failure(422, "Some fields are not valid.", field_errors(errors))

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_: Request, error: SQLAlchemyError) -> JSONResponse:
        log.error("database error: %s", type(error).__name__)
        return failure(500, "The database is not available. Please try again.")

    @app.exception_handler(Exception)
    async def unexpected_error(_: Request, error: Exception) -> JSONResponse:
        return failure(500, "Something went wrong on our side.")
