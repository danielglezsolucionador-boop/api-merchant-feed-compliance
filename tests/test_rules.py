from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from .conftest import base_product, request_payload


def _post(client: Any, product: dict[str, object], **overrides: object) -> Any:
    return client.post("/v1/merchant-feed/validate", json=request_payload(product, **overrides))


def _rule_ids(item: dict[str, Any], bucket: str) -> set[str]:
    return {str(finding["rule_id"]) for finding in item[bucket]}


def test_same_product_normalized_from_json_tsv_and_rss(client):
    product = base_product()
    json_response = _post(client, product).json()

    headers = "\t".join(product.keys())
    values = "\t".join(product.values())
    tsv_response = client.post(
        "/v1/merchant-feed/validate",
        content=f"{headers}\n{values}\n",
        headers={"content-type": "text/tab-separated-values; charset=utf-8"},
        params={
            "target_country": "US",
            "content_language": "en",
            "spec_version": "2026-04",
            "account_shipping_configured": "true",
            "default_identifier_profile": "general_with_gtin",
        },
    ).json()

    rss_items = "".join(f"<g:{key}>{value}</g:{key}>" for key, value in product.items())
    rss = f"""<?xml version="1.0"?>
<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0"><channel><item>{rss_items}</item></channel></rss>"""
    rss_response = client.post(
        "/v1/merchant-feed/validate",
        content=rss,
        headers={"content-type": "application/xml"},
        params={
            "target_country": "US",
            "content_language": "en",
            "spec_version": "2026-04",
            "account_shipping_configured": "true",
            "default_identifier_profile": "general_with_gtin",
        },
    ).json()

    assert json_response["products_total"] == tsv_response["products_total"] == rss_response["products_total"] == 1
    assert json_response["errors_by_rule"] == tsv_response["errors_by_rule"] == rss_response["errors_by_rule"] == {}


def test_dtd_xxe_and_malformed_xml(client):
    unsafe = """<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><rss><channel/></rss>"""
    unsafe_response = client.post(
        "/v1/merchant-feed/validate",
        content=unsafe,
        headers={"content-type": "application/xml"},
        params={"target_country": "US", "content_language": "en", "spec_version": "2026-04"},
    )
    assert unsafe_response.status_code == 200
    assert unsafe_response.json()["errors_by_rule"] == {"GMC-XML-001": 1}

    malformed_response = client.post(
        "/v1/merchant-feed/validate",
        content="<rss><channel><item></channel></rss>",
        headers={"content-type": "application/xml"},
        params={"target_country": "US", "content_language": "en", "spec_version": "2026-04"},
    )
    assert malformed_response.status_code == 200
    assert malformed_response.json()["errors_by_rule"] == {"GMC-FMT-001": 1}


def test_image_link_syntax_only_never_extension_inference(client):
    product = base_product()
    product["image_link"] = "https://cdn.example/image.not-a-real-format"
    item = _post(client, product).json()["items"][0]
    assert "GMC-IMG-002" in _rule_ids(item, "conditional_unverifiable")
    assert "GMC-IMG-001" not in _rule_ids(item, "errors")


def test_condition_values_and_invalid_condition(client):
    for value in ["new", "used", "refurbished"]:
        product = base_product()
        product["condition"] = value
        assert "GMC-COND-001" not in _rule_ids(_post(client, product).json()["items"][0], "errors")
    bad = base_product()
    bad["condition"] = "mint"
    assert "GMC-COND-001" in _rule_ids(_post(client, bad).json()["items"][0], "errors")


@pytest.mark.parametrize(
    ("profile", "mutations", "expected_rule"),
    [
        ("general_with_gtin", {"gtin": ""}, "GMC-UPI-001"),
        ("general_without_gtin", {"gtin": "", "mpn": ""}, "GMC-UPI-002"),
        ("custom_or_no_upi", {"identifier_exists": "yes"}, "GMC-UPI-003"),
        ("book_or_media_without_gtin", {"gtin": "", "identifier_exists": "yes"}, "GMC-UPI-004"),
        ("apparel_without_brand", {"brand": "", "identifier_exists": "yes"}, "GMC-UPI-005"),
    ],
)
def test_identifier_profiles(client, profile, mutations, expected_rule):
    product = base_product()
    product.update(mutations)
    item = _post(client, product, default_identifier_profile=profile).json()["items"][0]
    assert expected_rule in _rule_ids(item, "errors")


def test_identifier_profile_unknown_is_conditional(client):
    body = _post(client, base_product(), default_identifier_profile="unknown").json()
    item = body["items"][0]
    assert item["status"] == "indeterminate"
    assert body["valid_products"] == 0
    assert "GMC-UPI-006" in _rule_ids(item, "conditional_unverifiable")


def test_gtin_valid_and_invalid(client):
    valid = base_product()
    assert "GMC-GTIN-001" not in _rule_ids(_post(client, valid).json()["items"][0], "errors")
    invalid = base_product()
    invalid["gtin"] = "00012345600013"
    assert "GMC-GTIN-001" in _rule_ids(_post(client, invalid).json()["items"][0], "errors")


def test_shipping_snapshot_item_shipping_account_flag_and_conditional(client):
    missing = base_product()
    missing_response = _post(client, missing, account_shipping_configured=False).json()["items"][0]
    assert "GMC-SHIP-001" in _rule_ids(missing_response, "errors")

    item_shipping = base_product()
    item_shipping["shipping"] = "US::Ground:0.00 USD"
    assert "GMC-SHIP-001" not in _rule_ids(_post(client, item_shipping, account_shipping_configured=False).json()["items"][0], "errors")

    account = base_product()
    account_response = _post(client, account, account_shipping_configured=True).json()["items"][0]
    assert "GMC-SHIP-002" in _rule_ids(account_response, "conditional_unverifiable")

    unknown_country = base_product()
    unknown_response = _post(client, unknown_country, target_country="PE", account_shipping_configured=False).json()["items"][0]
    assert "GMC-SHIP-002" in _rule_ids(unknown_response, "conditional_unverifiable")

    bad_shipping = base_product()
    bad_shipping["shipping"] = "USA:bad"
    assert "GMC-SHIP-003" in _rule_ids(_post(client, bad_shipping).json()["items"][0], "errors")


def test_variants_item_group_and_differentiators(client):
    product = base_product()
    product["color"] = "blue"
    assert "GMC-VAR-001" in _rule_ids(_post(client, product).json()["items"][0], "errors")

    first = base_product()
    second = deepcopy(first)
    second["id"] = "SKU-2"
    first["item_group_id"] = "GROUP-1"
    second["item_group_id"] = "GROUP-1"
    payload = request_payload(first)
    payload["products"] = [first, second]
    response = client.post("/v1/merchant-feed/validate", json=payload).json()
    assert "GMC-VAR-002" in _rule_ids(response["items"][0], "warnings")
    assert response["conditional_checks"] == 6


def test_unknown_attribute_is_preserved_as_recommendation(client):
    product = base_product()
    product["merchant_custom_signal"] = "private"
    body = _post(client, product).json()
    assert body["unknown_attributes"] == ["merchant_custom_signal"]
    assert body["conditional_checks"] == 3
    assert "GMC-UNKNOWN-001" in _rule_ids(body["items"][0], "warnings")


def test_sale_price_identifier_exists_and_optional_condition_rules(client):
    product = base_product()
    product["sale_price"] = "30.00 USD"
    product["sale_price_effective_date"] = "2026-04-02/2026-04-01"
    product["identifier_exists"] = "maybe"
    product.pop("condition")
    item = _post(client, product).json()["items"][0]
    assert {"GMC-SALE-001", "GMC-SALE-002", "GMC-IDEX-002"} <= _rule_ids(item, "errors")
    assert "GMC-COND-003" in _rule_ids(item, "warnings")


def test_json_feed_text_object_and_invalid_normalized_json(client):
    product = base_product()
    payload = request_payload(feed_text='{"products": []}', format="json")
    payload.pop("products")
    response = client.post("/v1/merchant-feed/validate", json=payload)
    assert response.status_code == 200
    assert response.json()["products_total"] == 0

    payload = request_payload(feed_text='{"products": [1]}', format="json")
    payload.pop("products")
    invalid = client.post("/v1/merchant-feed/validate", json=payload)
    assert invalid.status_code == 422

    payload = request_payload(product, feed_text='{"products": []}', format="json")
    assert client.post("/v1/merchant-feed/validate", json=payload).status_code == 422
