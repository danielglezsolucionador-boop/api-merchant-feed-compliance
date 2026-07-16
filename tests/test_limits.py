from __future__ import annotations

import json
from pathlib import Path

from service.limits import json_size_bytes, truncate_response_payload

from .conftest import base_product, request_payload


def test_two_thousand_products_are_accepted_with_detail_cap(client):
    product = base_product()
    product["identifier_exists"] = "no"
    payload = request_payload(product, default_identifier_profile="custom_or_no_upi")
    payload["products"] = [{**product, "id": f"SKU-{index}"} for index in range(2000)]
    response = client.post("/v1/merchant-feed/validate", json=payload)
    body = response.json()
    assert response.status_code == 200
    assert body["products_total"] == 2000
    assert body["object_count"] == 2000
    assert len(body["items"]) <= 500
    assert body["truncated"] is True


def test_more_than_two_thousand_products_returns_413(client):
    product = base_product()
    payload = request_payload(product)
    payload["products"] = [{**product, "id": f"SKU-{index}"} for index in range(2001)]
    response = client.post("/v1/merchant-feed/validate", json=payload)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_column_limit_413(client):
    product = base_product()
    for index in range(151):
        product[f"custom_{index}"] = "x"
    response = client.post("/v1/merchant-feed/validate", json=request_payload(product))
    assert response.status_code == 413


def test_output_truncation_stays_valid_json_and_under_limit(client):
    payload = {
        "valid": False,
        "profile": "google-merchant-primary",
        "spec_version": "2026-04",
        "products_total": 100,
        "valid_products": 0,
        "object_count": 100,
        "errors_by_rule": {"GMC-ID-001": 100},
        "items": [
            {
                "id": f"SKU-{index}",
                "status": "invalid",
                "errors": [
                    {
                        "rule_id": "GMC-ID-001",
                        "severity": "high",
                        "message": "x" * 200,
                        "location": f"items[{index}].id",
                        "evidence": {"value": "secret" * 20},
                        "recommendation": "fix",
                        "source": "https://support.google.com/merchants/answer/7052112?hl=en",
                        "confidence": 1.0,
                        "conclusive": True,
                        "finding_type": "profile_violation",
                    }
                ],
                "warnings": [],
                "conditional_unverifiable": [],
            }
            for index in range(100)
        ],
        "conditional_checks": 0,
        "unknown_attributes": [],
        "warnings": [],
        "unsupported_features": [],
        "limitations": [],
        "rules_version": "merchant-rules-2026-04.1",
        "rules_last_reviewed": "2026-07-14",
        "truncated": False,
        "meta": {"request_id": "uuid", "api_version": "1.0.0", "processing_ms": 1.0},
    }
    truncated = truncate_response_payload(payload, 9000)
    assert truncated["truncated"] is True
    assert json_size_bytes(truncated) <= 9000
    json.dumps(truncated)


def test_manifest_hashes_match_exact_artifacts():
    root = Path(__file__).resolve().parents[1]
    manifest_path = root / "service" / "data" / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_paths = {
        "service/data/identifier_profiles.json",
        "service/data/shipping_countries_2026_04.json",
        "service/data/iso4217.json",
        "service/data/attribute_catalog_2026_04.json",
    }
    assert {entry["local_path"] for entry in manifest} == expected_paths
    for entry in manifest:
        assert set(entry) == {
            "artifact_id",
            "local_path",
            "source_url",
            "source_version",
            "source_tag_or_commit",
            "source_date",
            "retrieved_at",
            "license",
            "sha256",
        }
        actual = __import__("hashlib").sha256((root / entry["local_path"]).read_bytes()).hexdigest()
        assert actual == entry["sha256"]
