"""Per-column data transformation functions and registry."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any, Callable


TransformationFn = Callable[[Any], Any]


def _to_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _transform_none(value: Any) -> Any:
    return value


def _transform_trim(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _transform_uppercase(value: Any) -> Any:
    text = _to_str(value)
    return text.upper() if text is not None else None


def _transform_lowercase(value: Any) -> Any:
    text = _to_str(value)
    return text.lower() if text is not None else None


def _transform_titlecase(value: Any) -> Any:
    text = _to_str(value)
    return text.title() if text is not None else None


def _transform_remove_spaces(value: Any) -> Any:
    text = _to_str(value)
    if text is None:
        return None
    return re.sub(r"\s+", "", text)


def _transform_integer(value: Any) -> Any:
    if value is None or value == "":
        return value
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return value
    try:
        return int(Decimal(text))
    except (InvalidOperation, ValueError):
        return value


def _transform_float_2(value: Any) -> Any:
    if value is None or value == "":
        return value
    if isinstance(value, bool):
        return value
    text = str(value).strip().replace(",", "")
    if not text:
        return value
    try:
        return float(Decimal(text).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return value


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%m-%d-%Y",
    "%m/%d/%Y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%d-%b-%Y",
    "%d %b %Y",
)


def _transform_date_iso(value: Any) -> Any:
    if value is None or value == "":
        return value
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if not text:
        return value
    try:
        return datetime.fromisoformat(text).strftime("%Y-%m-%d")
    except ValueError:
        pass
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return value


TRANSFORMATION_REGISTRY: dict[str, tuple[str, str, TransformationFn]] = {
    "none": ("None (original)", "Keep original cell values", _transform_none),
    "trim": ("Trim whitespace", "Strip leading and trailing spaces", _transform_trim),
    "uppercase": ("UPPERCASE", "Convert text to uppercase", _transform_uppercase),
    "lowercase": ("lowercase", "Convert text to lowercase", _transform_lowercase),
    "titlecase": ("Title Case", "Capitalize the first letter of each word", _transform_titlecase),
    "remove_spaces": ("Remove spaces", "Remove all whitespace characters", _transform_remove_spaces),
    "integer": ("To Integer", "Parse numeric values as whole integers", _transform_integer),
    "float_2": ("To Decimal (2dp)", "Parse numeric values rounded to 2 decimals", _transform_float_2),
    "date_iso": ("Date (YYYY-MM-DD)", "Normalize common date formats to ISO YYYY-MM-DD", _transform_date_iso),
}


def list_transformation_options() -> list[dict[str, str]]:
    return [
        {"id": key, "label": label, "description": description}
        for key, (label, description, _) in TRANSFORMATION_REGISTRY.items()
    ]


def normalize_transformations(
    transformations: dict[str, str] | None,
) -> dict[str, str]:
    if not transformations:
        return {}
    cleaned: dict[str, str] = {}
    for column, transform_id in transformations.items():
        if not isinstance(column, str) or not isinstance(transform_id, str):
            raise ValueError("Column transformations must map column names to transformation IDs.")
        if transform_id not in TRANSFORMATION_REGISTRY:
            raise ValueError(f"Unsupported transformation '{transform_id}' for column '{column}'.")
        if transform_id != "none":
            cleaned[column] = transform_id
    return cleaned


def apply_column_transformation(value: Any, transformation_id: str | None) -> Any:
    if not transformation_id or transformation_id == "none":
        return value
    entry = TRANSFORMATION_REGISTRY.get(transformation_id)
    if entry is None:
        raise ValueError(f"Unsupported transformation '{transformation_id}'.")
    return entry[2](value)


def apply_transformations_to_records(
    records: list[dict[str, Any]],
    transformations: dict[str, str] | None,
) -> list[dict[str, Any]]:
    active = normalize_transformations(transformations)
    if not active:
        return records
    transformed: list[dict[str, Any]] = []
    for row in records:
        next_row = dict(row)
        for column, transform_id in active.items():
            if column in next_row:
                next_row[column] = apply_column_transformation(next_row[column], transform_id)
        transformed.append(next_row)
    return transformed
