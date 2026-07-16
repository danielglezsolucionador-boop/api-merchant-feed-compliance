from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from pydantic import ValidationError

from service.config import Settings
from service.errors import InvalidInput, UnsupportedMediaType
from service.limits import check_depth, enforce_input_size
from service.models import MerchantFeedRequest, MerchantValidationOptions


SUPPORTED_RAW_CONTENT_TYPES = {
    "text/tab-separated-values": "tsv",
    "application/xml": "rss",
    "text/xml": "rss",
}


class DuplicateKeyError(ValueError):
    """Raised when a JSON object repeats a key before Pydantic validation."""


@dataclass(frozen=True)
class InputDocument:
    format: str
    payload: Any
    options: MerchantValidationOptions
    approx_bytes: int


async def read_input_document(request: Request, settings: Settings) -> InputDocument:
    body = await request.body()
    enforce_input_size(body, settings)
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if content_type == "application/json":
        return _read_json(body, settings)
    if content_type in SUPPORTED_RAW_CONTENT_TYPES:
        return _read_raw(request, body, content_type)
    raise UnsupportedMediaType(details=[{"content_type": content_type or "missing"}])


def _read_json(body: bytes, settings: Settings) -> InputDocument:
    try:
        decoded = body.decode("utf-8-sig")
        payload = json.loads(decoded, object_pairs_hook=_reject_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, DuplicateKeyError) as exc:
        raise InvalidInput(details=[{"msg": "JSON request body is invalid"}]) from exc
    check_depth(payload, settings.max_json_depth)
    try:
        feed_request = MerchantFeedRequest.model_validate(payload)
    except ValidationError as exc:
        raise InvalidInput(details=_validation_details(exc)) from exc
    selected_format = feed_request.format.strip().lower()
    options = MerchantValidationOptions.model_validate(
        feed_request.model_dump(
            include={
                "target_country",
                "content_language",
                "spec_version",
                "account_shipping_configured",
                "default_identifier_profile",
                "identifier_profiles_by_item_id",
            }
        )
    )
    document_payload: Any = feed_request.products if feed_request.products is not None else feed_request.feed_text
    if isinstance(document_payload, str) and document_payload.strip().lower().startswith(("http://", "https://")):
        raise InvalidInput(details=[{"msg": "feed_text must contain feed contents, not a URL"}])
    return InputDocument(format=selected_format, payload=document_payload, options=options, approx_bytes=len(body))


def _read_raw(request: Request, body: bytes, content_type: str) -> InputDocument:
    query = dict(request.query_params)
    try:
        account_shipping_configured = _bool_query(query.get("account_shipping_configured", "false"))
    except ValueError as exc:
        raise InvalidInput(details=[{"loc": ["account_shipping_configured"], "msg": "boolean query value expected"}]) from exc
    try:
        options = MerchantValidationOptions.model_validate(
            {
                "target_country": query.get("target_country"),
                "content_language": query.get("content_language"),
                "spec_version": query.get("spec_version"),
                "account_shipping_configured": account_shipping_configured,
                "default_identifier_profile": query.get("default_identifier_profile", "unknown"),
                "identifier_profiles_by_item_id": {},
            }
        )
    except ValidationError as exc:
        raise InvalidInput(details=_validation_details(exc)) from exc
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidInput(details=[{"msg": "Raw feed must be UTF-8 or UTF-8-SIG"}]) from exc
    return InputDocument(
        format=SUPPORTED_RAW_CONTENT_TYPES[content_type],
        payload=text,
        options=options,
        approx_bytes=len(body),
    )


def _bool_query(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes"}:
        return True
    if normalized in {"0", "false", "no"}:
        return False
    raise ValueError("boolean query value expected")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _validation_details(exc: ValidationError) -> list[dict[str, Any]]:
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
