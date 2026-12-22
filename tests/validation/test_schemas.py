
import pytest
from pydantic import ValidationError

from backend.validation.schemas import (
    ColumnDefinition,
    FileSchema,
    ColumnMatchResponse,
)


def test_valid_column_definition():
    column = ColumnDefinition(
        name="Employee_ID",
        data_type="string",
        position=0,
    )

    assert column.name == "Employee_ID"
    assert column.data_type == "string"
    assert column.position == 0


def test_column_name_cannot_be_empty():
    with pytest.raises(ValidationError):
        ColumnDefinition(
            name="   ",
            data_type="string",
            position=0,
        )


def test_column_position_cannot_be_negative():
    with pytest.raises(ValidationError):
        ColumnDefinition(
            name="Employee_ID",
            data_type="string",
            position=-1,
        )


def test_invalid_data_type_is_rejected():
    with pytest.raises(ValidationError):
        ColumnDefinition(
            name="Employee_ID",
            data_type="text",
            position=0,
        )


def test_valid_file_schema():
    schema = FileSchema(
        client_prefix="ABC",
        columns=[
            ColumnDefinition(
                name="Employee_ID",
                data_type="string",
                position=0,
            ),
            ColumnDefinition(
                name="Salary",
                data_type="decimal",
                position=1,
            ),
        ],
    )

    assert schema.client_prefix == "ABC"
    assert len(schema.columns) == 2


def test_valid_semantic_match_response():
    response = ColumnMatchResponse(
        standard_column="Employee_ID",
        uploaded_column="Emp_ID",
        is_equivalent=True,
        confidence="High",
        explanation="Both identify an employee.",
    )

    assert response.is_equivalent is True
    assert response.confidence == "High"


def test_invalid_confidence_is_rejected():
    with pytest.raises(ValidationError):
        ColumnMatchResponse(
            standard_column="Employee_ID",
            uploaded_column="Emp_ID",
            is_equivalent=True,
            confidence="Very High",
            explanation="Both identify an employee.",
        )
