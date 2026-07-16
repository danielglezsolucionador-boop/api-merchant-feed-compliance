from __future__ import annotations


GTIN_LENGTHS = {8, 12, 13, 14}


def normalize_gtin(value: str) -> str:
    return "".join(ch for ch in value.strip() if ch.isdigit())


def is_valid_gtin(value: str) -> bool:
    digits = normalize_gtin(value)
    if len(digits) not in GTIN_LENGTHS:
        return False
    if digits != value.strip() and not value.strip().replace(" ", "").isdigit():
        return False
    check_digit = int(digits[-1])
    payload = digits[:-1]
    total = 0
    for index, character in enumerate(reversed(payload)):
        weight = 3 if index % 2 == 0 else 1
        total += int(character) * weight
    calculated = (10 - (total % 10)) % 10
    return calculated == check_digit


def is_valid_isbn_as_gtin(value: str) -> bool:
    digits = normalize_gtin(value)
    return len(digits) == 13 and is_valid_gtin(digits)
