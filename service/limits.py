from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from service.config import Settings
from service.errors import PayloadTooLarge, ProcessingLimitExceeded


def json_size_bytes(payload: Any) -> int:
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8"))


def enforce_input_size(body: bytes, settings: Settings) -> None:
    if len(body) > settings.max_input_bytes:
        raise PayloadTooLarge(details=[{"limit": settings.max_input_bytes, "actual": len(body)}])


def check_depth(value: Any, max_depth: int, current: int = 0) -> None:
    if current > max_depth:
        raise PayloadTooLarge(details=[{"limit": max_depth, "dimension": "depth"}])
    if isinstance(value, Mapping):
        for nested in value.values():
            check_depth(nested, max_depth, current + 1)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for nested in value:
            check_depth(nested, max_depth, current + 1)


def ensure_product_and_column_limits(products: list[dict[str, Any]], settings: Settings) -> None:
    if len(products) > settings.max_products:
        raise PayloadTooLarge(details=[{"limit": settings.max_products, "actual": len(products), "dimension": "products"}])
    for index, product in enumerate(products):
        if len(product) > settings.max_columns:
            raise PayloadTooLarge(details=[{"limit": settings.max_columns, "actual": len(product), "location": f"item[{index}]"}])


def payload_from_model(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


def truncate_response_payload(payload: dict[str, Any], max_output_bytes: int) -> dict[str, Any]:
    if json_size_bytes(payload) <= max_output_bytes:
        return payload

    data = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
    data["truncated"] = True
    data.setdefault("limitations", []).append("Detalle truncado deterministicamente para respetar el limite de salida.")

    for item in data.get("items", []):
        item["errors"] = item.get("errors", [])[:2]
        item["warnings"] = item.get("warnings", [])[:1]
        item["conditional_unverifiable"] = item.get("conditional_unverifiable", [])[:1]
        for bucket in ("errors", "warnings", "conditional_unverifiable"):
            for finding in item[bucket]:
                finding["evidence"] = {"redacted": True}

    data["warnings"] = data.get("warnings", [])[:10]
    data["unknown_attributes"] = data.get("unknown_attributes", [])[:50]
    data["unsupported_features"] = data.get("unsupported_features", [])[:50]

    while json_size_bytes(data) > max_output_bytes and data.get("items"):
        keep = max(0, len(data["items"]) // 2)
        data["items"] = data["items"][:keep]

    if json_size_bytes(data) <= max_output_bytes:
        return data

    data["items"] = []
    data["warnings"] = []
    data["unknown_attributes"] = []
    data["unsupported_features"] = []
    if json_size_bytes(data) <= max_output_bytes:
        return data
    raise ProcessingLimitExceeded()
