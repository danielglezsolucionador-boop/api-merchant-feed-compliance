from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class IdentifierProfile(StrEnum):
    GENERAL_WITH_GTIN = "general_with_gtin"
    GENERAL_WITHOUT_GTIN = "general_without_gtin"
    CUSTOM_OR_NO_UPI = "custom_or_no_upi"
    BOOK_OR_MEDIA_WITHOUT_GTIN = "book_or_media_without_gtin"
    APPAREL_WITHOUT_BRAND = "apparel_without_brand"
    UNKNOWN = "unknown"


class MerchantValidationOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_country: str
    content_language: str
    spec_version: Literal["2026-04"]
    account_shipping_configured: bool = False
    default_identifier_profile: IdentifierProfile = IdentifierProfile.UNKNOWN
    identifier_profiles_by_item_id: dict[str, IdentifierProfile] = Field(default_factory=dict, max_length=2000)

    @field_validator("target_country")
    @classmethod
    def validate_country(cls, value: str) -> str:
        country = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", country):
            raise ValueError("target_country must be ISO-2")
        return country

    @field_validator("content_language")
    @classmethod
    def validate_language(cls, value: str) -> str:
        language = value.strip()
        if not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", language):
            raise ValueError("content_language must be basic BCP47")
        return language


class MerchantFeedRequest(MerchantValidationOptions):
    products: list[dict[str, Any]] | None = None
    feed_text: str | None = None
    format: str = "json"

    @model_validator(mode="after")
    def validate_payload_choice(self) -> "MerchantFeedRequest":
        has_products = self.products is not None
        has_feed_text = self.feed_text is not None and self.feed_text != ""
        if has_products == has_feed_text:
            raise ValueError("Provide exactly one of products or feed_text")
        return self


class NormalizedProduct(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    id: str | None = None
    id_hash: str
    attributes: dict[str, Any]
    unknown_attributes: list[str] = Field(default_factory=list)
    identifier_profile: IdentifierProfile


FindingType = Literal[
    "technical_error",
    "profile_violation",
    "conditional_unverifiable",
    "warning",
    "recommendation",
]


class MerchantFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    severity: Literal["critical", "high", "medium", "low", "info"]
    message: str
    location: str
    evidence: dict[str, Any]
    recommendation: str
    source: str
    confidence: float = Field(ge=0.0, le=1.0)
    conclusive: bool
    finding_type: FindingType


class ProductResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None
    status: Literal["valid", "invalid", "indeterminate"]
    errors: list[MerchantFinding] = Field(default_factory=list)
    warnings: list[MerchantFinding] = Field(default_factory=list)
    conditional_unverifiable: list[MerchantFinding] = Field(default_factory=list)


class MerchantSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    products_total: int
    valid_products: int
    conditional_checks: int
    errors_by_rule: dict[str, int]


class Meta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    api_version: str
    processing_ms: float


class MerchantValidationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    profile: str
    spec_version: str
    products_total: int
    valid_products: int
    object_count: int
    errors_by_rule: dict[str, int]
    items: list[ProductResult]
    conditional_checks: int
    unknown_attributes: list[str]
    warnings: list[MerchantFinding]
    unsupported_features: list[str]
    limitations: list[str]
    rules_version: str
    rules_last_reviewed: str
    truncated: bool
    meta: Meta


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: list[dict[str, Any]]
    request_id: str


class ErrorEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorBody
