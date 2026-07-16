from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app import create_app
from service.deadline import DeadlineBudget, DeadlineExceeded
from service.errors import ProcessingLimitExceeded
from service.input_reader import InputDocument
from service.limits import check_depth, truncate_response_payload
from service.logging_config import redact_headers
from service.models import MerchantValidationOptions
from service.rapidapi import absent_billing_header
from service.validation import validate_document

from .conftest import base_product, request_payload
from .test_rules import _rule_ids


def _raw_params(**overrides: str) -> dict[str, str]:
    params = {"target_country": "US", "content_language": "en", "spec_version": "2026-04"}
    params.update(overrides)
    return params


def test_openapi_schema_cache_branch(client):
    first = client.get("/openapi.json").json()
    second = client.get("/openapi.json").json()
    assert first["info"]["version"] == second["info"]["version"] == "1.0.0"


def test_required_url_availability_and_price_error_branches(client):
    product = base_product()
    product.update(
        {
            "id": "",
            "title": "",
            "description": "x" * 5001,
            "link": "",
            "image_link": "",
            "availability": "soon",
            "price": "12.00 XXX",
            "sale_price": "bad",
        }
    )
    item = client.post("/v1/merchant-feed/validate", json=request_payload(product)).json()["items"][0]
    assert {
        "GMC-ID-001",
        "GMC-TITLE-001",
        "GMC-DESC-001",
        "GMC-LINK-001",
        "GMC-IMG-001",
        "GMC-AVAIL-001",
        "GMC-PRICE-001",
        "GMC-SALE-001",
    } <= _rule_ids(item, "errors")


def test_duplicate_ids_and_variant_group_with_real_differentiator(client):
    first = base_product()
    second = base_product()
    first["item_group_id"] = "GROUP-1"
    first["color"] = "blue"
    second["item_group_id"] = "GROUP-1"
    second["color"] = "red"
    payload = request_payload(first)
    payload["products"] = [first, second]
    body = client.post("/v1/merchant-feed/validate", json=payload).json()
    assert body["errors_by_rule"]["GMC-ID-001"] == 2
    assert "GMC-VAR-002" not in _rule_ids(body["items"][0], "warnings")


def test_shipping_dict_list_and_invalid_shipping_shapes(client):
    valid = base_product()
    valid["shipping"] = [{"country": "US", "service": "Ground", "price": "0.00 USD"}]
    valid_body = client.post("/v1/merchant-feed/validate", json=request_payload(valid, account_shipping_configured=False)).json()
    assert "GMC-SHIP-001" not in _rule_ids(valid_body["items"][0], "errors")

    invalid = base_product()
    invalid["shipping"] = [
        5,
        {"country": "USA", "price": "0.00 USD"},
        {"country": "US", "service": "x" * 101, "price": "0.00 USD"},
        {"country": "US", "price": "10 BAD"},
    ]
    item = client.post("/v1/merchant-feed/validate", json=request_payload(invalid)).json()["items"][0]
    assert "GMC-SHIP-003" in _rule_ids(item, "errors")


def test_sale_interval_edges_and_isbn_identifier_branch(client):
    malformed_interval = base_product()
    malformed_interval["sale_price_effective_date"] = "2026-04-01"
    assert "GMC-SALE-002" in _rule_ids(client.post("/v1/merchant-feed/validate", json=request_payload(malformed_interval)).json()["items"][0], "errors")

    impossible_date = base_product()
    impossible_date["sale_price_effective_date"] = "2026-13-01/2026-14-01"
    assert "GMC-SALE-002" in _rule_ids(client.post("/v1/merchant-feed/validate", json=request_payload(impossible_date)).json()["items"][0], "errors")

    book = base_product()
    book.pop("gtin")
    book["isbn"] = "9780306406157"
    item = client.post(
        "/v1/merchant-feed/validate",
        json=request_payload(book, default_identifier_profile="book_or_media_without_gtin"),
    ).json()["items"][0]
    assert "GMC-UPI-004" not in _rule_ids(item, "errors")


def test_tsv_raw_limits_and_empty_header_branches(client):
    empty = client.post(
        "/v1/merchant-feed/validate",
        content="",
        headers={"content-type": "text/tab-separated-values; charset=utf-8"},
        params=_raw_params(),
    )
    assert empty.status_code == 200
    assert empty.json()["errors_by_rule"] == {"GMC-FMT-001": 1}

    too_many_columns = "\t".join(f"c{i}" for i in range(151)) + "\n"
    columns = client.post(
        "/v1/merchant-feed/validate",
        content=too_many_columns,
        headers={"content-type": "text/tab-separated-values; charset=utf-8"},
        params=_raw_params(),
    )
    assert columns.status_code == 413

    rows = "id\ttitle\n" + "".join(f"{i}\tProduct {i}\n" for i in range(2001))
    products = client.post(
        "/v1/merchant-feed/validate",
        content=rows,
        headers={"content-type": "text/tab-separated-values; charset=utf-8"},
        params=_raw_params(),
    )
    assert products.status_code == 413


def test_xml_structure_depth_and_shipping_dict_branches():
    client = TestClient(create_app())
    not_rss = client.post("/v1/merchant-feed/validate", content="<feed />", headers={"content-type": "application/xml"}, params=_raw_params())
    assert not_rss.status_code == 200
    assert not_rss.json()["errors_by_rule"] == {"GMC-FMT-001": 1}

    no_channel = client.post("/v1/merchant-feed/validate", content="<rss />", headers={"content-type": "application/xml"}, params=_raw_params())
    assert no_channel.status_code == 200
    assert no_channel.json()["errors_by_rule"] == {"GMC-FMT-001": 1}

    app = create_app()
    app.state.settings = replace(app.state.settings, max_xml_depth=1)
    shallow_client = TestClient(app)
    too_deep = shallow_client.post(
        "/v1/merchant-feed/validate",
        content="<rss><channel><item><g:title xmlns:g='http://base.google.com/ns/1.0'>x</g:title></item></channel></rss>",
        headers={"content-type": "application/xml"},
        params=_raw_params(),
    )
    assert too_deep.status_code == 413

    product = base_product()
    shipping = "<g:shipping><g:country>US</g:country><g:service>Ground</g:service><g:price>0.00 USD</g:price></g:shipping>"
    fields = "".join(f"<g:{key}>{value}</g:{key}>" for key, value in product.items()) + shipping
    rss = f"<rss xmlns:g='http://base.google.com/ns/1.0'><channel><item>{fields}</item></channel></rss>"
    response = client.post(
        "/v1/merchant-feed/validate",
        content=rss,
        headers={"content-type": "application/xml"},
        params=_raw_params(default_identifier_profile="general_with_gtin"),
    )
    assert response.status_code == 200
    assert response.json()["errors_by_rule"] == {}


def test_deadline_depth_truncation_and_helper_edges():
    clock_values = iter([1.0, 2.0])
    budget = DeadlineBudget(0.5, clock=lambda: next(clock_values))
    with pytest.raises(DeadlineExceeded):
        budget.check()

    with pytest.raises(Exception) as depth_error:
        check_depth({"a": {"b": {"c": "x"}}}, max_depth=1)
    assert "PAYLOAD_TOO_LARGE" in depth_error.value.code

    payload = {
        "valid": False,
        "profile": "x" * 1000,
        "items": [{"errors": [], "warnings": [], "conditional_unverifiable": []}],
        "warnings": [],
        "unknown_attributes": [],
        "unsupported_features": [],
        "limitations": [],
    }
    with pytest.raises(ProcessingLimitExceeded):
        truncate_response_payload(payload, 100)

    redacted = redact_headers({"Authorization": "Bearer token", "X-Trace": "ok"})
    assert redacted == {"Authorization": "[REDACTED]", "X-Trace": "ok"}
    assert absent_billing_header({"X-Other": "1"}) is True
    assert absent_billing_header({"x-rapidapi-billing": "1"}) is False


def test_validation_unsupported_format_direct_path():
    options = MerchantValidationOptions(
        target_country="US",
        content_language="en",
        spec_version="2026-04",
        account_shipping_configured=True,
        default_identifier_profile="general_with_gtin",
    )
    response = validate_document(
        InputDocument(format="csv", payload=[], options=options, approx_bytes=0),
        create_app().state.settings,
        DeadlineBudget(10),
        "request-id",
    )
    assert response.valid is False
    assert response.errors_by_rule == {"GMC-FMT-001": 1}
