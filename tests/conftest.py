from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app import create_app


def base_product() -> dict[str, str]:
    return {
        "id": "SKU-1",
        "title": "Blue shirt",
        "description": "Cotton shirt",
        "link": "https://shop.example/p/1",
        "image_link": "https://shop.example/i/1",
        "availability": "in_stock",
        "price": "29.90 USD",
        "condition": "new",
        "brand": "Example",
        "gtin": "00012345600012",
    }


def request_payload(product: dict[str, object] | None = None, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "products": [deepcopy(product or base_product())],
        "format": "json",
        "target_country": "US",
        "content_language": "en",
        "spec_version": "2026-04",
        "account_shipping_configured": True,
        "default_identifier_profile": "general_with_gtin",
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture()
def small_limit_client() -> TestClient:
    app = create_app()
    app.state.settings = replace(app.state.settings, max_output_bytes=5000)
    return TestClient(app)
