from __future__ import annotations

from typing import Any

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from service.config import Settings
from service.errors import PayloadTooLarge
from service.formats.json_feed import FeedFormatError


GOOGLE_NS = "http://base.google.com/ns/1.0"
UNSAFE_XML_MARKERS = ("<!DOCTYPE", "<!ENTITY", "SYSTEM", "PUBLIC", "xi:include", "XInclude")


class UnsafeXmlError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def reject_unsafe_xml(text: str) -> None:
    upper_text = text.upper()
    for marker in UNSAFE_XML_MARKERS:
        if marker.upper() in upper_text:
            raise UnsafeXmlError("XML con DTD, entidad, XInclude o referencia externa.")


def parse_rss_feed(text: str, settings: Settings) -> list[dict[str, Any]]:
    reject_unsafe_xml(text)
    try:
        root = ElementTree.fromstring(text)
    except DefusedXmlException as exc:
        raise UnsafeXmlError("XML con construccion no segura.") from exc
    except ElementTree.ParseError as exc:
        raise FeedFormatError("RSS XML malformado.") from exc
    _check_xml_depth(root, settings.max_xml_depth)
    if _local_name(root.tag).lower() != "rss":
        raise FeedFormatError("XML no es RSS 2.0.")
    channel = root.find("channel")
    if channel is None:
        raise FeedFormatError("RSS sin channel.")
    products: list[dict[str, Any]] = []
    for item in channel.findall("item"):
        product: dict[str, Any] = {}
        for child in list(item):
            name = _local_name(child.tag)
            if name == "shipping":
                product.setdefault("shipping", []).append(_shipping_dict(child))
            else:
                product[name] = (child.text or "").strip()
        products.append(product)
        if len(products) > settings.max_products:
            raise PayloadTooLarge(details=[{"limit": settings.max_products, "actual": len(products), "dimension": "products"}])
    return products


def _shipping_dict(element: Any) -> dict[str, str]:
    values: dict[str, str] = {}
    for child in list(element):
        values[_local_name(child.tag)] = (child.text or "").strip()
    return values


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    if tag.startswith("g:"):
        return tag[2:]
    return tag


def _check_xml_depth(element: Any, max_depth: int, current: int = 0) -> None:
    if current > max_depth:
        raise PayloadTooLarge(details=[{"limit": max_depth, "dimension": "xml_depth"}])
    for child in list(element):
        _check_xml_depth(child, max_depth, current + 1)
