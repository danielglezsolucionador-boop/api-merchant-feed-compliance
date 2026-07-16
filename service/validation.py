from __future__ import annotations

from typing import Any, Literal

from service.config import Settings
from service.deadline import DeadlineBudget, DeadlineExceeded
from service.errors import ProcessingLimitExceeded
from service.formats.json_feed import FeedFormatError, parse_json_feed
from service.formats.rss_feed import UnsafeXmlError, parse_rss_feed
from service.formats.tsv_feed import parse_tsv_feed
from service.input_reader import InputDocument
from service.limits import ensure_product_and_column_limits
from service.models import MerchantFinding, MerchantValidationResponse, Meta
from service.rules.merchant_2026_04 import PRODUCT_SPEC_SOURCE, RuleEvaluation, validate_products


def validate_document(
    document: InputDocument,
    settings: Settings,
    budget: DeadlineBudget,
    request_id: str,
) -> MerchantValidationResponse:
    try:
        products = _parse_document(document, settings)
        ensure_product_and_column_limits(products, settings)
        budget.check()
        evaluation = validate_products(products, document.options, settings, budget)
        return _response_from_evaluation(evaluation, len(products), document.options.spec_version, settings, request_id)
    except DeadlineExceeded as exc:
        raise ProcessingLimitExceeded() from exc
    except UnsafeXmlError as exc:
        return _invalid_artifact_response("GMC-XML-001", "critical", exc.message, document.options.spec_version, settings, request_id)
    except FeedFormatError as exc:
        return _invalid_artifact_response("GMC-FMT-001", "high", exc.message, document.options.spec_version, settings, request_id)


def _parse_document(document: InputDocument, settings: Settings) -> list[dict[str, Any]]:
    selected = document.format.lower()
    if selected == "json":
        return parse_json_feed(document.payload)
    if selected == "tsv":
        return parse_tsv_feed(str(document.payload), settings)
    if selected in {"rss", "xml"}:
        return parse_rss_feed(str(document.payload), settings)
    raise FeedFormatError("Formato no soportado por V1.")


def _response_from_evaluation(
    evaluation: RuleEvaluation,
    products_total: int,
    spec_version: str,
    settings: Settings,
    request_id: str,
) -> MerchantValidationResponse:
    return MerchantValidationResponse(
        valid=not evaluation.errors_by_rule,
        profile=settings.profile_name,
        spec_version=spec_version,
        products_total=products_total,
        valid_products=evaluation.valid_products,
        object_count=products_total,
        errors_by_rule=evaluation.errors_by_rule,
        items=evaluation.items,
        conditional_checks=evaluation.conditional_checks,
        unknown_attributes=evaluation.unknown_attributes,
        warnings=evaluation.warnings,
        unsupported_features=evaluation.unsupported_features,
        limitations=["No se comprueban cuenta, landing page, imagenes ni politicas editoriales."],
        rules_version=settings.rules_version,
        rules_last_reviewed=settings.rules_last_reviewed,
        truncated=evaluation.truncated,
        meta=Meta(request_id=request_id, api_version=settings.api_version, processing_ms=0.0),
    )


def _invalid_artifact_response(
    rule_id: str,
    severity: Literal["critical", "high", "medium", "low", "info"],
    message: str,
    spec_version: str,
    settings: Settings,
    request_id: str,
) -> MerchantValidationResponse:
    finding = MerchantFinding(
        rule_id=rule_id,
        severity=severity,
        message=message,
        location="feed",
        evidence={"redacted": True},
        recommendation="Corrija el artefacto de entrada antes de cargarlo en Merchant Center.",
        source=PRODUCT_SPEC_SOURCE,
        confidence=1.0,
        conclusive=True,
        finding_type="technical_error",
    )
    return MerchantValidationResponse(
        valid=False,
        profile=settings.profile_name,
        spec_version=spec_version,
        products_total=0,
        valid_products=0,
        object_count=0,
        errors_by_rule={rule_id: 1},
        items=[],
        conditional_checks=0,
        unknown_attributes=[],
        warnings=[finding],
        unsupported_features=[],
        limitations=["No se comprueban cuenta, landing page, imagenes ni politicas editoriales."],
        rules_version=settings.rules_version,
        rules_last_reviewed=settings.rules_last_reviewed,
        truncated=False,
        meta=Meta(request_id=request_id, api_version=settings.api_version, processing_ms=0.0),
    )
