from __future__ import annotations

import hashlib
import re
from typing import Any

from service.catalogs import KNOWN_ATTRIBUTES
from service.models import IdentifierProfile, NormalizedProduct


def normalize_products(
    raw_products: list[dict[str, Any]],
    default_profile: IdentifierProfile,
    profiles_by_id: dict[str, IdentifierProfile],
) -> tuple[list[NormalizedProduct], list[str]]:
    normalized: list[NormalizedProduct] = []
    unknown_global: set[str] = set()
    for index, raw in enumerate(raw_products):
        attributes: dict[str, Any] = {}
        unknown: list[str] = []
        for key, value in raw.items():
            name = normalize_attribute_name(str(key))
            if name in KNOWN_ATTRIBUTES:
                attributes[name] = normalize_value(value)
            else:
                unknown.append(name)
                unknown_global.add(name)
        product_id = _string_or_none(attributes.get("id"))
        id_hash = short_id_hash(product_id, index)
        profile = profiles_by_id.get(product_id or "", default_profile)
        normalized.append(
            NormalizedProduct(
                index=index,
                id=product_id,
                id_hash=id_hash,
                attributes=attributes,
                unknown_attributes=sorted(set(unknown)),
                identifier_profile=profile,
            )
        )
    return normalized, sorted(unknown_global)


def normalize_attribute_name(name: str) -> str:
    stripped = name.strip()
    if stripped.startswith("g:"):
        stripped = stripped[2:]
    stripped = stripped.strip("[]")
    stripped = re.sub(r"[\s-]+", "_", stripped)
    return stripped.lower()


def normalize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return [normalize_value(item) for item in value]
    if isinstance(value, dict):
        return {normalize_attribute_name(str(key)): normalize_value(nested) for key, nested in value.items()}
    return str(value).strip()


def short_id_hash(product_id: str | None, index: int) -> str:
    stable = product_id if product_id is not None else f"item-index:{index}"
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()[:12]


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value != "":
        return value
    return None
