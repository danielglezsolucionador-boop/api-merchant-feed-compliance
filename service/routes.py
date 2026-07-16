from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from service.deadline import DeadlineBudget
from service.input_reader import read_input_document
from service.limits import payload_from_model, truncate_response_payload
from service.models import ErrorEnvelope, MerchantValidationResponse
from service.validation import validate_document


router = APIRouter()


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    403: {"model": ErrorEnvelope},
    413: {"model": ErrorEnvelope},
    415: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
    500: {"model": ErrorEnvelope},
    503: {"model": ErrorEnvelope},
}


@router.get("/")
async def root(request: Request) -> dict[str, object]:
    settings = request.app.state.settings
    return {
        "name": "Merchant Feed Compliance API",
        "version": settings.api_version,
        "status": "ok",
        "links": {
            "health": "/health",
            "docs": "/docs",
            "openapi": "/openapi.json",
            "validate": "/v1/merchant-feed/validate",
        },
    }


@router.get("/health")
async def health(request: Request) -> dict[str, str]:
    settings = request.app.state.settings
    return {"status": "ok", "api_version": settings.api_version, "rules_version": settings.rules_version}


@router.post(
    "/v1/merchant-feed/validate",
    response_model=MerchantValidationResponse,
    responses=ERROR_RESPONSES,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/MerchantFeedRequest"}},
                "text/tab-separated-values; charset=utf-8": {"schema": {"type": "string"}},
                "application/xml": {"schema": {"type": "string"}},
                "text/xml": {"schema": {"type": "string"}},
            },
        }
    },
)
async def validate_merchant_feed(request: Request) -> JSONResponse:
    started = time.perf_counter()
    settings = request.app.state.settings
    request_id = request.state.request_id
    document = await read_input_document(request, settings)
    request.state.approx_bytes = document.approx_bytes
    budget = DeadlineBudget(settings.deadline_seconds)
    response = validate_document(document, settings, budget, request_id)
    response.meta.processing_ms = round((time.perf_counter() - started) * 1000, 3)
    payload = truncate_response_payload(payload_from_model(response), settings.max_output_bytes)
    request.state.products_total = payload.get("products_total", 0)
    request.state.rule_codes = sorted(payload.get("errors_by_rule", {}).keys())
    return JSONResponse(status_code=200, content=payload)
