from __future__ import annotations

import json
from typing import Any

from service.errors import InvalidInput


class FeedFormatError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def parse_json_feed(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise FeedFormatError("JSON normalizado invalido.") from exc
    if isinstance(value, list):
        products = value
    elif isinstance(value, dict) and isinstance(value.get("products"), list):
        products = value["products"]
    else:
        raise InvalidInput(details=[{"msg": "JSON must be an array or an object with products"}])
    if not all(isinstance(item, dict) for item in products):
        raise InvalidInput(details=[{"msg": "Each product must be an object"}])
    return products
