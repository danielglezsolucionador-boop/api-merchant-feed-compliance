from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from urllib.parse import urlparse

from service.catalogs import AVAILABILITY_VALUES, CONDITION_VALUES, ISO4217_CODES, SHIPPING_COUNTRIES, VARIANT_DIFFERENTIATORS
from service.config import Settings
from service.deadline import DeadlineBudget
from service.gtin import is_valid_gtin, is_valid_isbn_as_gtin
from service.models import FindingType, IdentifierProfile, MerchantFinding, MerchantValidationOptions, ProductResult
from service.normalizer import normalize_products


PRODUCT_SPEC_SOURCE = "https://support.google.com/merchants/answer/7052112?hl=en"
UPDATE_2026_SOURCE = "https://support.google.com/merchants/answer/16989427?hl=en"
CONDITION_SOURCE = "https://support.google.com/merchants/answer/6324469?hl=en"
SHIPPING_SOURCE = "https://support.google.com/merchants/answer/6324484?hl=en"
Severity = Literal["critical", "high", "medium", "low", "info"]
ProductStatus = Literal["valid", "invalid", "indeterminate"]


@dataclass
class RuleEvaluation:
    items: list[ProductResult]
    errors_by_rule: dict[str, int]
    conditional_checks: int
    unknown_attributes: list[str]
    warnings: list[MerchantFinding] = field(default_factory=list)
    unsupported_features: list[str] = field(default_factory=list)
    truncated: bool = False
    valid_products: int = 0


@dataclass
class MutableItem:
    id: str | None
    errors: list[MerchantFinding] = field(default_factory=list)
    warnings: list[MerchantFinding] = field(default_factory=list)
    conditional: list[MerchantFinding] = field(default_factory=list)

    def status(self) -> ProductStatus:
        status: ProductStatus = "invalid" if self.errors else "valid"
        if not self.errors and any(item.rule_id == "GMC-UPI-006" for item in self.conditional):
            status = "indeterminate"
        return status

    def to_result(self) -> ProductResult:
        return ProductResult(
            id=self.id,
            status=self.status(),
            errors=self.errors,
            warnings=self.warnings,
            conditional_unverifiable=self.conditional,
        )


class FindingLimiter:
    def __init__(self, max_findings: int) -> None:
        self.max_findings = max_findings
        self.count = 0
        self.truncated = False

    def allow(self) -> bool:
        if self.count >= self.max_findings:
            self.truncated = True
            return False
        self.count += 1
        return True


def validate_products(
    raw_products: list[dict[str, Any]],
    options: MerchantValidationOptions,
    settings: Settings,
    budget: DeadlineBudget,
) -> RuleEvaluation:
    products, unknown_attributes = normalize_products(
        raw_products,
        options.default_identifier_profile,
        options.identifier_profiles_by_item_id,
    )
    id_counts = Counter(product.id for product in products if product.id)
    grouped: dict[str, list[int]] = defaultdict(list)
    limiter = FindingLimiter(settings.max_detail_findings)
    mutable_items = [MutableItem(id=product.id) for product in products]
    errors_by_rule: Counter[str] = Counter()

    for product in products:
        if product.index % settings.deadline_check_interval == 0:
            budget.check()
        item = mutable_items[product.index]
        attrs = product.attributes
        _required_text(product, item, attrs, "id", 50, "GMC-ID-001", "Incluya un id unico de hasta 50 caracteres.", limiter, errors_by_rule)
        if product.id and id_counts[product.id] > 1:
            _add(item, _finding("GMC-ID-001", "high", "id duplicado.", product, "id", {"id_hash": product.id_hash}, "Use un id estable y unico por producto.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
        _required_text(product, item, attrs, "title", 150, "GMC-TITLE-001", "Incluya title en texto plano de hasta 150 caracteres.", limiter, errors_by_rule)
        _required_text(product, item, attrs, "description", 5000, "GMC-DESC-001", "Incluya description de hasta 5000 caracteres.", limiter, errors_by_rule)
        _validate_link(product, item, attrs, limiter, errors_by_rule)
        _validate_image(product, item, attrs, limiter, errors_by_rule)
        _validate_availability(product, item, attrs, limiter, errors_by_rule)
        regular_price = _validate_price_field(product, item, attrs, "price", "GMC-PRICE-001", "Incluya price como decimal positivo seguido de ISO 4217.", limiter, errors_by_rule)
        _validate_sale(product, item, attrs, regular_price, limiter, errors_by_rule)
        _validate_condition(product, item, attrs, limiter, errors_by_rule)
        _validate_identifiers(product, item, attrs, limiter, errors_by_rule)
        _validate_variants_item(product, item, attrs, grouped, limiter, errors_by_rule)
        _validate_shipping(product, item, attrs, options, limiter, errors_by_rule)
        _unknown_attribute_findings(product, item, limiter)

    _validate_variant_groups(products, mutable_items, grouped, limiter)
    conditional_checks = sum(len(item.conditional) for item in mutable_items)

    items = [item.to_result() for item in mutable_items[: settings.max_detail_items]]
    truncated = limiter.truncated or len(mutable_items) > settings.max_detail_items
    valid_products = sum(1 for item in mutable_items if item.status() == "valid")
    top_warnings: list[MerchantFinding] = []
    if truncated:
        top_warnings.append(_system_warning("GMC-COUNT-001", "Detalle limitado por cardinalidad de salida.", "Consulte errores_by_rule y reduzca el lote para ver todos los detalles."))
    return RuleEvaluation(
        items=items,
        errors_by_rule=dict(sorted(errors_by_rule.items())),
        conditional_checks=conditional_checks,
        unknown_attributes=unknown_attributes,
        warnings=top_warnings,
        truncated=truncated,
        valid_products=valid_products,
    )


def _required_text(
    product: Any,
    item: MutableItem,
    attrs: dict[str, Any],
    field_name: str,
    max_length: int,
    rule_id: str,
    recommendation: str,
    limiter: FindingLimiter,
    errors_by_rule: Counter[str],
) -> None:
    value = attrs.get(field_name)
    if not isinstance(value, str) or value == "" or len(value) > max_length:
        evidence = {"present": isinstance(value, str) and value != "", "length": len(value) if isinstance(value, str) else 0}
        _add(item, _finding(rule_id, "high", f"{field_name} ausente, vacio o demasiado largo.", product, field_name, evidence, recommendation, PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)


def _validate_link(product: Any, item: MutableItem, attrs: dict[str, Any], limiter: FindingLimiter, errors_by_rule: Counter[str]) -> None:
    value = attrs.get("link")
    if not _is_http_url(value):
        _add(item, _finding("GMC-LINK-001", "high", "link debe ser URL absoluta HTTP/HTTPS.", product, "link", {"present": bool(value)}, "Use una URL absoluta http o https.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
        return
    _add_conditional(item, _finding("GMC-LINK-002", "info", "Landing page, dominio, precio y disponibilidad no se descargan en V1.", product, "link", {"url_checked": False}, "Valide landing page y coherencia en Merchant Center o un crawler propio.", PRODUCT_SPEC_SOURCE, "conditional_unverifiable", confidence=1.0, conclusive=False), limiter)


def _validate_image(product: Any, item: MutableItem, attrs: dict[str, Any], limiter: FindingLimiter, errors_by_rule: Counter[str]) -> None:
    value = attrs.get("image_link")
    if not _is_http_url(value):
        _add(item, _finding("GMC-IMG-001", "high", "image_link debe ser URL absoluta HTTP/HTTPS.", product, "image_link", {"present": bool(value)}, "Incluya la URL principal de imagen en http o https.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
        return
    _add_conditional(item, _finding("GMC-IMG-002", "info", "Formato, resolucion, crawlability y contenido de imagen no se descargan en V1.", product, "image_link", {"url_checked": False, "extension_inferred": False}, "Ejecute validacion de imagen fuera de este motor si necesita verificacion concluyente.", PRODUCT_SPEC_SOURCE, "conditional_unverifiable", confidence=1.0, conclusive=False), limiter)


def _validate_availability(product: Any, item: MutableItem, attrs: dict[str, Any], limiter: FindingLimiter, errors_by_rule: Counter[str]) -> None:
    value = _lower(attrs.get("availability"))
    if value not in AVAILABILITY_VALUES:
        _add(item, _finding("GMC-AVAIL-001", "high", "availability no usa un valor permitido.", product, "availability", {"value_present": value is not None}, "Use in_stock, out_of_stock, preorder o backorder.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)


def _validate_price_field(
    product: Any,
    item: MutableItem,
    attrs: dict[str, Any],
    field_name: str,
    rule_id: str,
    recommendation: str,
    limiter: FindingLimiter,
    errors_by_rule: Counter[str],
) -> Decimal | None:
    parsed = _parse_price(attrs.get(field_name))
    if parsed is None or parsed[0] <= 0:
        severity: Severity = "high" if field_name == "price" else "medium"
        _add(item, _finding(rule_id, severity, f"{field_name} debe ser decimal positivo con moneda ISO 4217.", product, field_name, {"present": bool(attrs.get(field_name))}, recommendation, PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
        return None
    return parsed[0]


def _validate_sale(
    product: Any,
    item: MutableItem,
    attrs: dict[str, Any],
    regular_price: Decimal | None,
    limiter: FindingLimiter,
    errors_by_rule: Counter[str],
) -> None:
    if attrs.get("sale_price") not in (None, ""):
        sale = _validate_price_field(product, item, attrs, "sale_price", "GMC-SALE-001", "Use sale_price positivo y menor que price.", limiter, errors_by_rule)
        if sale is not None and regular_price is not None and sale >= regular_price:
            _add(item, _finding("GMC-SALE-001", "medium", "sale_price debe ser menor que price.", product, "sale_price", {"comparison": "sale_price>=price"}, "Ajuste sale_price por debajo del precio regular.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
    interval = attrs.get("sale_price_effective_date")
    if interval not in (None, "") and not _valid_interval(str(interval)):
        _add(item, _finding("GMC-SALE-002", "medium", "sale_price_effective_date tiene intervalo invalido.", product, "sale_price_effective_date", {"format": "start/end"}, "Use dos fechas ISO separadas por / y con inicio anterior al fin.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)


def _validate_condition(product: Any, item: MutableItem, attrs: dict[str, Any], limiter: FindingLimiter, errors_by_rule: Counter[str]) -> None:
    value = _lower(attrs.get("condition"))
    if value is None:
        _add_warning(item, _finding("GMC-COND-003", "info", "condition ausente; V1 asume new sin inferir por titulo.", product, "condition", {"default_assumed": "new"}, "Incluya condition si el producto es used o refurbished.", CONDITION_SOURCE, "recommendation", confidence=1.0, conclusive=True), limiter)
        return
    if value not in CONDITION_VALUES:
        _add(item, _finding("GMC-COND-001", "high", "condition no usa un valor permitido.", product, "condition", {"value_present": True}, "Use new, used o refurbished.", CONDITION_SOURCE, "profile_violation"), limiter, errors_by_rule)


def _validate_identifiers(product: Any, item: MutableItem, attrs: dict[str, Any], limiter: FindingLimiter, errors_by_rule: Counter[str]) -> None:
    gtin = _string(attrs.get("gtin"))
    isbn = _string(attrs.get("isbn"))
    brand = _string(attrs.get("brand"))
    mpn = _string(attrs.get("mpn"))
    identifier_exists = _lower(attrs.get("identifier_exists"))
    if identifier_exists is None:
        identifier_exists = "yes"
        _add_warning(item, _finding("GMC-IDEX-001", "info", "identifier_exists ausente; se normaliza a yes.", product, "identifier_exists", {"default": "yes"}, "Declare identifier_exists cuando el producto no tenga UPI.", PRODUCT_SPEC_SOURCE, "recommendation", confidence=1.0, conclusive=True), limiter)
    elif identifier_exists not in {"yes", "no"}:
        _add(item, _finding("GMC-IDEX-002", "high", "identifier_exists debe ser yes o no.", product, "identifier_exists", {"value_present": True}, "Use yes o no.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)

    has_valid_gtin = False
    if gtin:
        has_valid_gtin = is_valid_gtin(gtin)
        if not has_valid_gtin:
            _add(item, _finding("GMC-GTIN-001", "high", "GTIN tiene longitud o checksum GS1 invalido.", product, "gtin", {"length": len(gtin.strip())}, "Revise el GTIN contra el checksum GS1.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
    elif isbn:
        has_valid_gtin = is_valid_isbn_as_gtin(isbn)

    profile = product.identifier_profile
    if profile == IdentifierProfile.UNKNOWN:
        _add_conditional(item, _finding("GMC-UPI-006", "info", "Perfil de identificadores unknown; no se infiere categoria ni obligatoriedad UPI.", product, "identifier_profile", {"profile": "unknown"}, "Declare default_identifier_profile o identifier_profiles_by_item_id.", PRODUCT_SPEC_SOURCE, "conditional_unverifiable", confidence=1.0, conclusive=False), limiter)
    elif profile == IdentifierProfile.GENERAL_WITH_GTIN and (not has_valid_gtin or not brand):
        _add(item, _finding("GMC-UPI-001", "high", "Perfil general_with_gtin requiere brand y GTIN valido.", product, "identifier_profile", {"has_brand": bool(brand), "has_valid_gtin": has_valid_gtin}, "Incluya brand y GTIN valido o ajuste el perfil declarado.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
    elif profile == IdentifierProfile.GENERAL_WITHOUT_GTIN and (not brand or not mpn):
        _add(item, _finding("GMC-UPI-002", "high", "Perfil general_without_gtin requiere brand y MPN.", product, "identifier_profile", {"has_brand": bool(brand), "has_mpn": bool(mpn)}, "Incluya brand y mpn.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
    elif profile == IdentifierProfile.CUSTOM_OR_NO_UPI and identifier_exists != "no":
        _add(item, _finding("GMC-UPI-003", "medium", "Perfil custom_or_no_upi requiere identifier_exists=no.", product, "identifier_exists", {"identifier_exists": identifier_exists}, "Declare identifier_exists=no para productos custom o sin UPI.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
    elif profile == IdentifierProfile.BOOK_OR_MEDIA_WITHOUT_GTIN and not has_valid_gtin and identifier_exists != "no":
        _add(item, _finding("GMC-UPI-004", "medium", "Perfil media sin GTIN disponible requiere identifier_exists=no.", product, "identifier_exists", {"has_valid_gtin_or_isbn": has_valid_gtin}, "Use GTIN/ISBN valido cuando exista o identifier_exists=no.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
    elif profile == IdentifierProfile.APPAREL_WITHOUT_BRAND and not brand and identifier_exists != "no":
        _add(item, _finding("GMC-UPI-005", "medium", "Perfil apparel sin brand disponible requiere identifier_exists=no.", product, "identifier_exists", {"has_brand": bool(brand)}, "Incluya brand o declare identifier_exists=no si aplica.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)


def _validate_variants_item(
    product: Any,
    item: MutableItem,
    attrs: dict[str, Any],
    grouped: dict[str, list[int]],
    limiter: FindingLimiter,
    errors_by_rule: Counter[str],
) -> None:
    group_id = _string(attrs.get("item_group_id"))
    has_variant_attr = any(_string(attrs.get(name)) for name in VARIANT_DIFFERENTIATORS)
    if has_variant_attr and not group_id:
        _add(item, _finding("GMC-VAR-001", "high", "Variante declarada sin item_group_id.", product, "item_group_id", {"has_variant_attribute": True}, "Use item_group_id coherente para variantes.", PRODUCT_SPEC_SOURCE, "profile_violation"), limiter, errors_by_rule)
    if group_id:
        grouped[group_id].append(product.index)


def _validate_variant_groups(products: list[Any], items: list[MutableItem], grouped: dict[str, list[int]], limiter: FindingLimiter) -> None:
    for group_id, indexes in grouped.items():
        if len(indexes) < 2:
            continue
        differs = False
        for attr in VARIANT_DIFFERENTIATORS:
            values = {_string(products[index].attributes.get(attr)) for index in indexes if _string(products[index].attributes.get(attr))}
            if len(values) > 1:
                differs = True
        if not differs:
            product = products[indexes[0]]
            _add_warning(items[indexes[0]], _finding("GMC-VAR-002", "medium", "Mismo item_group_id sin atributo diferenciador entre variantes.", product, "item_group_id", {"group_hash": _hash_text(group_id), "variant_count": len(indexes)}, "Incluya color, size, pattern, material, age_group o gender cuando diferencien variantes.", PRODUCT_SPEC_SOURCE, "warning", confidence=0.95, conclusive=True), limiter)


def _validate_shipping(
    product: Any,
    item: MutableItem,
    attrs: dict[str, Any],
    options: MerchantValidationOptions,
    limiter: FindingLimiter,
    errors_by_rule: Counter[str],
) -> None:
    target_country = options.target_country
    shipping_values = _shipping_entries(attrs.get("shipping"))
    valid_item_shipping = False
    for entry in shipping_values:
        parsed = _parse_shipping_entry(entry)
        if parsed is None:
            _add(item, _finding("GMC-SHIP-003", "medium", "shipping tiene sintaxis invalida.", product, "shipping", {"entry_present": True}, "Use country/service/price validos; price debe ser decimal ISO 4217.", SHIPPING_SOURCE, "profile_violation"), limiter, errors_by_rule)
        elif parsed["country"] == target_country:
            valid_item_shipping = True

    if target_country in SHIPPING_COUNTRIES:
        if valid_item_shipping:
            return
        if options.account_shipping_configured:
            _add_conditional(item, _finding("GMC-SHIP-002", "info", "La configuracion account-level se declara presente, pero su validez no se verifica offline.", product, "shipping", {"account_shipping_configured": True}, "Revise servicios de envio en Merchant Center.", SHIPPING_SOURCE, "conditional_unverifiable", confidence=1.0, conclusive=False), limiter)
            return
        _add(item, _finding("GMC-SHIP-001", "high", "El pais objetivo requiere shipping y no hay shipping item-level ni account-level declarado.", product, "shipping", {"target_country": target_country, "account_shipping_configured": False}, "Incluya shipping item-level o configure shipping en cuenta.", SHIPPING_SOURCE, "profile_violation"), limiter, errors_by_rule)
        return

    _add_conditional(item, _finding("GMC-SHIP-002", "info", "El pais objetivo no esta en el snapshot local de shipping requerido; requisito no concluyente.", product, "shipping", {"target_country": target_country}, "Verifique requisitos locales vigentes en Merchant Center.", SHIPPING_SOURCE, "conditional_unverifiable", confidence=1.0, conclusive=False), limiter)


def _unknown_attribute_findings(product: Any, item: MutableItem, limiter: FindingLimiter) -> None:
    for name in product.unknown_attributes:
        _add_warning(item, _finding("GMC-UNKNOWN-001", "info", "Atributo no reconocido por catalogo V1; se preserva como unknown.", product, name, {"attribute": name}, "Confirme si el atributo pertenece a una extension no soportada o a una version posterior.", UPDATE_2026_SOURCE, "recommendation", confidence=1.0, conclusive=True), limiter)


def _add(item: MutableItem, finding: MerchantFinding, limiter: FindingLimiter, errors_by_rule: Counter[str]) -> None:
    errors_by_rule[finding.rule_id] += 1
    if limiter.allow():
        item.errors.append(finding)


def _add_warning(item: MutableItem, finding: MerchantFinding, limiter: FindingLimiter) -> None:
    if limiter.allow():
        item.warnings.append(finding)


def _add_conditional(item: MutableItem, finding: MerchantFinding, limiter: FindingLimiter) -> None:
    if limiter.allow():
        item.conditional.append(finding)


def _finding(
    rule_id: str,
    severity: Severity,
    message: str,
    product: Any,
    field_name: str,
    evidence: dict[str, Any],
    recommendation: str,
    source: str,
    finding_type: FindingType,
    confidence: float = 1.0,
    conclusive: bool = True,
) -> MerchantFinding:
    redacted = {"item_index": product.index, "id_hash": product.id_hash, **evidence}
    return MerchantFinding(
        rule_id=rule_id,
        severity=severity,
        message=message,
        location=f"items[{product.index}].{field_name}",
        evidence=redacted,
        recommendation=recommendation,
        source=source,
        confidence=confidence,
        conclusive=conclusive,
        finding_type=finding_type,
    )


def _system_warning(rule_id: str, message: str, recommendation: str) -> MerchantFinding:
    return MerchantFinding(
        rule_id=rule_id,
        severity="info",
        message=message,
        location="response.items",
        evidence={"redacted": True},
        recommendation=recommendation,
        source=PRODUCT_SPEC_SOURCE,
        confidence=1.0,
        conclusive=True,
        finding_type="warning",
    )


def _parse_price(value: Any) -> tuple[Decimal, str] | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]{1,4})?)\s+([A-Z]{3})", value.strip())
    if not match:
        return None
    try:
        amount = Decimal(match.group(1))
    except InvalidOperation:
        return None
    currency = match.group(2)
    if currency not in ISO4217_CODES:
        return None
    return amount, currency


def _parse_shipping_entry(entry: Any) -> dict[str, str] | None:
    if isinstance(entry, dict):
        country = _string(entry.get("country"))
        price = _string(entry.get("price"))
        service = _string(entry.get("service")) or ""
    elif isinstance(entry, str):
        parts = entry.split(":")
        if len(parts) < 4:
            return None
        country = parts[0].strip().upper()
        service = parts[2].strip()
        price = ":".join(parts[3:]).strip()
    else:
        return None
    if not country or not re.fullmatch(r"[A-Z]{2}", country):
        return None
    if service and len(service) > 100:
        return None
    if price and _parse_price(price) is None:
        return None
    return {"country": country, "service": service, "price": price or ""}


def _shipping_entries(value: Any) -> list[Any]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return value
    return [value]


def _valid_interval(value: str) -> bool:
    parts = value.split("/")
    if len(parts) != 2:
        return False
    try:
        start = _parse_datetime(parts[0])
        end = _parse_datetime(parts[1])
    except ValueError:
        return False
    return start < end


def _parse_datetime(value: str) -> datetime:
    normalized = value.strip().replace("Z", "+00:00")
    if "T" not in normalized:
        normalized = normalized + "T00:00:00"
    return datetime.fromisoformat(normalized)


def _is_http_url(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _string(value: Any) -> str | None:
    if isinstance(value, str) and value.strip() != "":
        return value.strip()
    return None


def _lower(value: Any) -> str | None:
    text = _string(value)
    return text.lower() if text else None


def _hash_text(value: str) -> str:
    import hashlib

    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
