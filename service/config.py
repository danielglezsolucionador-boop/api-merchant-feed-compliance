from __future__ import annotations

import os
from dataclasses import dataclass


API_VERSION = "1.0.0"
RULES_VERSION = "merchant-rules-2026-04.1"
RULES_LAST_REVIEWED = "2026-07-14"
SPEC_VERSION = "2026-04"
PROFILE_NAME = "google-merchant-primary"


@dataclass(frozen=True)
class Settings:
    api_version: str = API_VERSION
    rules_version: str = RULES_VERSION
    rules_last_reviewed: str = RULES_LAST_REVIEWED
    spec_version: str = SPEC_VERSION
    profile_name: str = PROFILE_NAME
    max_input_bytes: int = 3 * 1024 * 1024
    max_output_bytes: int = 1 * 1024 * 1024
    max_products: int = 2000
    max_columns: int = 150
    max_detail_items: int = 500
    max_detail_findings: int = 1000
    max_json_depth: int = 100
    max_xml_depth: int = 100
    deadline_seconds: float = 12.0
    deadline_check_interval: int = 50
    rapidapi_proxy_secret: str = ""


def load_settings() -> Settings:
    return Settings(rapidapi_proxy_secret=(os.getenv("RAPIDAPI_PROXY_SECRET") or ""))
