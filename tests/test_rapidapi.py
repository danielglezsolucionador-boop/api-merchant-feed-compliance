from __future__ import annotations

from fastapi.testclient import TestClient

import service.rapidapi as rapidapi
from app import create_app

from .conftest import request_payload


def test_without_secret_v1_works_locally(monkeypatch):
    monkeypatch.delenv("RAPIDAPI_PROXY_SECRET", raising=False)
    response = TestClient(create_app()).post("/v1/merchant-feed/validate", json=request_payload())
    assert response.status_code == 200


def test_with_secret_header_required(monkeypatch):
    monkeypatch.setenv("RAPIDAPI_PROXY_SECRET", "expected")
    client = TestClient(create_app())
    missing = client.post("/v1/merchant-feed/validate", json=request_payload())
    wrong = client.post("/v1/merchant-feed/validate", json=request_payload(), headers={"X-RapidAPI-Proxy-Secret": "wrong"})
    correct = client.post("/v1/merchant-feed/validate", json=request_payload(), headers={"X-RapidAPI-Proxy-Secret": "expected"})
    assert missing.status_code == 403
    assert wrong.status_code == 403
    assert correct.status_code == 200
    assert missing.json()["error"]["code"] == "FORBIDDEN"


def test_compare_digest_is_used(monkeypatch):
    calls: list[tuple[str, str]] = []

    def compare(left: str, right: str) -> bool:
        calls.append((left, right))
        return True

    monkeypatch.setenv("RAPIDAPI_PROXY_SECRET", "expected")
    monkeypatch.setattr(rapidapi.hmac, "compare_digest", compare)
    response = TestClient(create_app()).post(
        "/v1/merchant-feed/validate",
        json=request_payload(),
        headers={"X-RapidAPI-Proxy-Secret": "provided"},
    )
    assert response.status_code == 200
    assert calls == [("provided", "expected")]


def test_no_rapidapi_billing_header(client):
    response = client.post("/v1/merchant-feed/validate", json=request_payload())
    assert "X-RapidAPI-Billing" not in response.headers
