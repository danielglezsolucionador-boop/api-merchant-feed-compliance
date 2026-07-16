from __future__ import annotations

import json
from pathlib import Path
from typing import Any


DATA_DIR = Path(__file__).resolve().parent / "data"


def load_json_artifact(filename: str) -> dict[str, Any]:
    return json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))


ATTRIBUTE_CATALOG = load_json_artifact("attribute_catalog_2026_04.json")
KNOWN_ATTRIBUTES = frozenset(ATTRIBUTE_CATALOG["known_attributes"])
AVAILABILITY_VALUES = frozenset(ATTRIBUTE_CATALOG["availability_values"])
CONDITION_VALUES = frozenset(ATTRIBUTE_CATALOG["condition_values"])
VARIANT_DIFFERENTIATORS = tuple(ATTRIBUTE_CATALOG["variant_differentiators"])
ISO4217_CODES = frozenset(load_json_artifact("iso4217.json")["alphabetic_codes"])
SHIPPING_COUNTRIES = frozenset(
    item["code"] for item in load_json_artifact("shipping_countries_2026_04.json")["required_shipping_countries"]
)
