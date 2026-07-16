from __future__ import annotations

import csv
import io
from typing import Any

from service.config import Settings
from service.errors import PayloadTooLarge
from service.formats.json_feed import FeedFormatError


def parse_tsv_feed(text: str, settings: Settings) -> list[dict[str, Any]]:
    first_line = text.splitlines()[0] if text.splitlines() else ""
    if "\t" not in first_line and "," in first_line:
        raise FeedFormatError("CSV separado por coma no es formato Merchant soportado en V1; use TSV.")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    if not reader.fieldnames:
        raise FeedFormatError("TSV sin headers.")
    if len(reader.fieldnames) > settings.max_columns:
        raise PayloadTooLarge(details=[{"limit": settings.max_columns, "actual": len(reader.fieldnames), "dimension": "columns"}])
    rows: list[dict[str, Any]] = []
    for row in reader:
        rows.append({str(key): value for key, value in row.items() if key is not None})
        if len(rows) > settings.max_products:
            raise PayloadTooLarge(details=[{"limit": settings.max_products, "actual": len(rows), "dimension": "products"}])
    return rows
