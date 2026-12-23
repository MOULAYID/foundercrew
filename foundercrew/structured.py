"""Required top-level fields for JSON step outputs."""

import json
import re


FIELDS_PREFIX = "Required JSON fields: "


def required_fields_error(fields: object) -> str | None:
    if not isinstance(fields, list) or not fields or any(
            not isinstance(field, str) or not field.strip() for field in fields):
        return "required_fields must be a non-empty list of non-blank strings"
    if len(set(fields)) != len(fields):
        return "required_fields must contain unique names"
    return None


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def validate_output(text: str, fields: list[str]) -> str:
    """Return normalized JSON text after checking the required keys."""
    cleaned = text.strip()
    fence = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", cleaned,
                         flags=re.IGNORECASE | re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    try:
        value = json.loads(cleaned, parse_constant=_reject_constant)
    except ValueError as exc:
        raise ValueError("structured output must be a valid JSON object") from exc
    if not isinstance(value, dict):
        raise ValueError("structured output must be a JSON object")
    missing = [field for field in fields if field not in value]
    if missing:
        names = ", ".join(json.dumps(field, ensure_ascii=False) for field in missing)
        raise ValueError(f"structured output is missing required fields: {names}")
    return json.dumps(value, allow_nan=False, indent=2)
