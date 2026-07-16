from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

import service.routes as routes
from app import create_app
from service.deadline import DeadlineExceeded

from .conftest import request_payload


def test_public_endpoints_remain_public_with_secret(monkeypatch):
    monkeypatch.setenv("RAPIDAPI_PROXY_SECRET", "secret")
    client = TestClient(create_app())
    for path in ["/", "/health", "/docs", "/openapi.json"]:
        response = client.get(path)
        assert response.status_code == 200


def test_health_is_local_and_does_not_call_domain(monkeypatch):
    def fail_validation(*args, **kwargs):
        raise AssertionError("domain validation should not run")

    monkeypatch.setattr(routes, "validate_document", fail_validation)
    response = TestClient(create_app()).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_openapi_contains_commercial_endpoint_and_schemas(client):
    schema = client.get("/openapi.json").json()
    assert "/v1/merchant-feed/validate" in schema["paths"]
    assert "MerchantValidationResponse" in schema["components"]["schemas"]
    assert "MerchantFeedRequest" in schema["components"]["schemas"]


def test_import_command_works():
    app = create_app()
    assert app.version == "1.0.0"


def test_error_envelopes_for_413_415_422_503_and_500(monkeypatch):
    app = create_app()
    app.state.settings = replace(app.state.settings, max_input_bytes=5)
    client = TestClient(app)
    too_large = client.post(
        "/v1/merchant-feed/validate",
        content="123456",
        headers={"content-type": "text/tab-separated-values; charset=utf-8"},
        params={"target_country": "US", "content_language": "en", "spec_version": "2026-04"},
    )
    assert too_large.status_code == 413
    assert too_large.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

    unsupported = client.post("/v1/merchant-feed/validate", content="x", headers={"content-type": "text/plain"})
    assert unsupported.status_code == 415
    assert unsupported.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"

    invalid = TestClient(create_app()).post("/v1/merchant-feed/validate", json={"products": []})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "INVALID_INPUT"

    class ExpiredBudget:
        def __init__(self, seconds):
            self.seconds = seconds

        def check(self):
            raise DeadlineExceeded()

    monkeypatch.setattr(routes, "DeadlineBudget", ExpiredBudget)
    deadline = TestClient(create_app()).post("/v1/merchant-feed/validate", json=request_payload())
    assert deadline.status_code == 503
    assert deadline.json()["error"]["code"] == "PROCESSING_LIMIT_EXCEEDED"

    def explode(*args, **kwargs):
        raise RuntimeError("private stack detail")

    monkeypatch.setattr(routes, "validate_document", explode)
    failing_client = TestClient(create_app(), raise_server_exceptions=False)
    internal = failing_client.post("/v1/merchant-feed/validate", json=request_payload())
    assert internal.status_code == 500
    assert internal.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "private stack detail" not in internal.text


def test_invalid_artifact_returns_200_not_422(client):
    payload = request_payload(feed_text="id,title\n1,CSV", format="tsv")
    payload.pop("products")
    response = client.post("/v1/merchant-feed/validate", json=payload)
    body = response.json()
    assert response.status_code == 200
    assert body["valid"] is False
    assert body["errors_by_rule"] == {"GMC-FMT-001": 1}


def test_raw_boolean_query_error_is_sanitized_422(client):
    response = client.post(
        "/v1/merchant-feed/validate",
        content="id\ttitle\n1\tExample\n",
        headers={"content-type": "text/tab-separated-values; charset=utf-8"},
        params={
            "target_country": "US",
            "content_language": "en",
            "spec_version": "2026-04",
            "account_shipping_configured": "maybe",
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


def test_duplicate_json_keys_are_rejected_before_model_validation(client):
    raw = """{
      "products": [{
        "id": "SKU-1",
        "id": "SKU-2",
        "title": "Duplicate"
      }],
      "format": "json",
      "target_country": "US",
      "content_language": "en",
      "spec_version": "2026-04"
    }"""
    response = client.post("/v1/merchant-feed/validate", content=raw, headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"
