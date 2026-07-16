from __future__ import annotations

import hmac
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from service.config import Settings
from service.errors import error_envelope, request_id_from


RAPIDAPI_PROXY_HEADER = "-".join(("X", "RapidAPI", "Proxy", "Secret"))


def is_protected_path(path: str) -> bool:
    return path.startswith("/v1/")


def guard_rapidapi(request: Request, settings: Settings) -> JSONResponse | None:
    if not is_protected_path(request.url.path):
        return None
    expected = settings.rapidapi_proxy_secret
    if expected == "":
        return None
    provided = request.headers.get(RAPIDAPI_PROXY_HEADER)
    if provided is None:
        return _forbidden_response(request)
    if not hmac.compare_digest(str(provided), str(expected)):
        return _forbidden_response(request)
    return None


def _forbidden_response(request: Request) -> JSONResponse:
    request_id = request_id_from(request)
    return JSONResponse(
        status_code=403,
        content=error_envelope("FORBIDDEN", "Acceso no autorizado.", [], request_id),
    )


def absent_billing_header(headers: dict[str, Any]) -> bool:
    return "X-RapidAPI-Billing" not in headers and "x-rapidapi-billing" not in {key.lower() for key in headers}
