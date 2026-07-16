from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException


logger = logging.getLogger("merchant_feed_compliance.errors")
ExceptionHandler = Callable[[Request, Exception], Response | Awaitable[Response]]


class ApiError(Exception):
    status_code = 500
    code = "INTERNAL_ERROR"
    message = "Fallo inesperado."

    def __init__(self, message: str | None = None, details: list[dict[str, Any]] | None = None) -> None:
        self.message = message or self.message
        self.details = details or []


class InvalidInput(ApiError):
    status_code = 422
    code = "INVALID_INPUT"
    message = "No se pudo procesar la entrada."


class Forbidden(ApiError):
    status_code = 403
    code = "FORBIDDEN"
    message = "Acceso no autorizado."


class PayloadTooLarge(ApiError):
    status_code = 413
    code = "PAYLOAD_TOO_LARGE"
    message = "La entrada supera los limites permitidos."


class UnsupportedMediaType(ApiError):
    status_code = 415
    code = "UNSUPPORTED_MEDIA_TYPE"
    message = "Content-Type no soportado."


class LimitExceeded(ApiError):
    status_code = 413
    code = "LIMIT_EXCEEDED"
    message = "La cardinalidad supera los limites permitidos."


class ProcessingLimitExceeded(ApiError):
    status_code = 503
    code = "PROCESSING_LIMIT_EXCEEDED"
    message = "El procesamiento excedio el presupuesto local."


def request_id_from(request: Request) -> str:
    current = getattr(request.state, "request_id", None)
    if current:
        return str(current)
    generated = str(uuid4())
    request.state.request_id = generated
    return generated


def error_envelope(code: str, message: str, details: list[dict[str, Any]], request_id: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details, "request_id": request_id}}


def sanitized_validation_details(exc: RequestValidationError | ValidationError) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for item in exc.errors():
        details.append(
            {
                "loc": [str(part) for part in item.get("loc", [])],
                "msg": str(item.get("msg", "invalid input")),
                "type": str(item.get("type", "value_error")),
            }
        )
    return details


async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    request_id = request_id_from(request)
    return JSONResponse(
        status_code=exc.status_code,
        content=error_envelope(exc.code, exc.message, exc.details, request_id),
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    request_id = request_id_from(request)
    return JSONResponse(
        status_code=422,
        content=error_envelope("INVALID_INPUT", "No se pudo procesar la entrada.", sanitized_validation_details(exc), request_id),
    )


async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    request_id = request_id_from(request)
    code = "INVALID_INPUT" if exc.status_code == 404 else "INTERNAL_ERROR"
    status = 404 if exc.status_code == 404 else 500
    return JSONResponse(
        status_code=status,
        content=error_envelope(code, "No se pudo procesar la entrada.", [], request_id),
    )


async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = request_id_from(request)
    logger.exception("unexpected_error", extra={"request_id": request_id})
    return JSONResponse(
        status_code=500,
        content=error_envelope("INTERNAL_ERROR", "Fallo inesperado.", [], request_id),
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, cast(ExceptionHandler, api_error_handler))
    app.add_exception_handler(RequestValidationError, cast(ExceptionHandler, validation_error_handler))
    app.add_exception_handler(StarletteHTTPException, cast(ExceptionHandler, http_error_handler))
    app.add_exception_handler(Exception, unexpected_error_handler)
