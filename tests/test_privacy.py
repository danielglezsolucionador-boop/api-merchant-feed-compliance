from __future__ import annotations

import logging
import re
from pathlib import Path

from .conftest import request_payload


def test_logs_do_not_contain_body_or_sensitive_headers(client, caplog):
    caplog.set_level(logging.INFO)
    payload = request_payload()
    payload["products"][0]["title"] = "PRIVATE TITLE VALUE"
    response = client.post(
        "/v1/merchant-feed/validate",
        json=payload,
        headers={
            "Authorization": "Bearer private-token",
            "X-RapidAPI-Key": "rapid-key",
            "Cookie": "session=private-cookie",
        },
    )
    assert response.status_code == 200
    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "PRIVATE TITLE VALUE" not in logs
    assert "private-token" not in logs
    assert "rapid-key" not in logs
    assert "private-cookie" not in logs


def test_findings_redact_evidence_but_return_id_to_caller(client):
    payload = request_payload()
    payload["products"][0]["id"] = ""
    payload["products"][0]["title"] = ""
    response = client.post("/v1/merchant-feed/validate", json=payload)
    item = response.json()["items"][0]
    assert item["id"] is None
    finding_text = str(item["errors"])
    assert "Blue shirt" not in finding_text
    assert "Cotton shirt" not in finding_text
    assert "shop.example" not in finding_text


def test_production_code_has_no_forbidden_markers():
    root = Path(__file__).resolve().parents[1]
    production_files = [root / "app.py", *sorted((root / "service").rglob("*.py"))]
    forbidden = re.compile(r"\b(TODO|FIXME|pass|NotImplementedError)\b")
    offenders: list[str] = []
    for path in production_files:
        match = forbidden.search(path.read_text(encoding="utf-8"))
        if match:
            offenders.append(f"{path}:{match.group(0)}")
    assert offenders == []
