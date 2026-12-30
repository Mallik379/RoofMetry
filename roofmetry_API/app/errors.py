"""The one error shape: {"code": "...", "message": "A sentence a person can act on."}."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.db import DatabaseUnavailable
from app.uploads import UploadRefused

log = logging.getLogger(__name__)

DATABASE_DOWN_MESSAGE = "The database cannot be reached right now. Try again in a moment."


class ApiError(Exception):
    """Raise this anywhere in a request to answer with the shared error shape."""

    def __init__(self, status: int, code: str, message: str, details: dict | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        # Extra facts next to code and message, such as the blockers of not_ready.
        self.details = details or {}


def error_response(
    status: int, code: str, message: str, details: dict | None = None
) -> JSONResponse:
    content = {"code": code, "message": message} | (details or {})
    wait = (details or {}).get("retry_after_s")
    headers = {"Retry-After": str(wait)} if wait else None
    return JSONResponse(status_code=status, content=content, headers=headers)


_HTTP_CODES = {
    400: ("bad_request", "The request could not be read."),
    401: ("not_signed_in", "Sign in first."),
    403: ("forbidden", "You are not allowed to do this."),
    404: ("not_found", "There is nothing at this address."),
    405: ("method_not_allowed", "This address does not accept this kind of request."),
}


def _field_name(loc: tuple) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path", "header", "cookie")]
    return ".".join(parts)


def _validation_message(error: RequestValidationError) -> str:
    problems = []
    for item in error.errors():
        field = _field_name(tuple(item.get("loc", ())))
        text = str(item.get("msg", "is not valid")).rstrip(".")
        if item.get("type") == "json_invalid":
            problems.append("The request body is not valid JSON")
        elif field:
            problems.append(f"'{field}': {text}")
        else:
            problems.append(text)
    if not problems:
        return "The request is not valid."
    return "Please check the request. " + "; ".join(problems) + "."


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return error_response(exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(UploadRefused)
    async def _upload(_: Request, exc: UploadRefused) -> JSONResponse:
        return error_response(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(422, "invalid_request", _validation_message(exc))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code, message = _HTTP_CODES.get(exc.status_code, ("http_error", "The request failed."))
        if isinstance(exc.detail, str) and exc.status_code not in _HTTP_CODES:
            message = exc.detail
        return error_response(exc.status_code, code, message)

    @app.exception_handler(DatabaseUnavailable)
    @app.exception_handler(OperationalError)
    async def _database_down(_: Request, exc: Exception) -> JSONResponse:
        log.error("database unavailable: %s", exc)
        return error_response(503, "database_down", DATABASE_DOWN_MESSAGE)

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unexpected error", exc_info=exc)
        return error_response(
            500, "internal_error", "Something went wrong on our side. Please try again."
        )
