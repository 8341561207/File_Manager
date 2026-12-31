import pytest

from backend.validation.transformations import (
    apply_column_transformation,
    apply_transformations_to_records,
    normalize_transformations,
)


def test_apply_column_transformation_variants():
    assert apply_column_transformation("  Alice  ", "trim") == "Alice"
    assert apply_column_transformation("alice", "uppercase") == "ALICE"
    assert apply_column_transformation("ALICE", "lowercase") == "alice"
    assert apply_column_transformation("alice smith", "titlecase") == "Alice Smith"
    assert apply_column_transformation("a b c", "remove_spaces") == "abc"
    assert apply_column_transformation("1,234.9", "integer") == 1234
    assert apply_column_transformation("12.345", "float_2") == 12.35
    assert apply_column_transformation("30/12/2026", "date_iso") == "2026-12-30"
    assert apply_column_transformation("raw", "none") == "raw"


def test_apply_transformations_to_records_applies_to_all_rows():
    records = [
        {"Name": "  alice ", "Amount": "10.555", "Keep": "x"},
        {"Name": "  bob ", "Amount": "20", "Keep": "y"},
    ]
    result = apply_transformations_to_records(
        records,
        {"Name": "uppercase", "Amount": "float_2", "Keep": "none"},
    )
    assert result == [
        {"Name": "  ALICE ", "Amount": 10.56, "Keep": "x"},
        {"Name": "  BOB ", "Amount": 20.0, "Keep": "y"},
    ]


def test_normalize_transformations_rejects_unknown_id():
    with pytest.raises(ValueError):
        normalize_transformations({"Name": "unknown_transform"})
