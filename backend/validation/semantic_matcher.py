
"""LLM-assisted semantic matching for eligible column pairs.

Python filters candidate pairs first. Groq only evaluates whether
the eligible column names are semantically equivalent.
"""

import asyncio
import json
import os
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Literal
from uuid import uuid4

from dotenv import load_dotenv
from langchain_groq import ChatGroq

from backend.contracts.common import ConfidenceLevel
from backend.contracts.validation_contracts import ValidationIssue
from backend.validation.schemas import (
    ColumnMatchResponse,
    FileSchema,
    IngestionSchemaAnalysis,
    SchemaColumnMatch,
)


load_dotenv()


@dataclass
class SemanticMatchResult:
    """Result returned by semantic matching."""

    status: Literal["completed", "partial", "unavailable"]
    suggestions: list[ColumnMatchResponse] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def semantic_result_to_issues(result: SemanticMatchResult) -> list[ValidationIssue]:
    """Convert suggestions and matcher failures into reviewable findings."""
    issues = [
        ValidationIssue(
            issue_id=uuid4(),
            issue_type="SEMANTIC_MATCH_SUGGESTION",
            expected_column=suggestion.standard_column,
            actual_column=suggestion.uploaded_column,
            semantic_suggestion=(
                suggestion.uploaded_column if suggestion.is_equivalent else None
            ),
            confidence=ConfidenceLevel(suggestion.confidence),
            explanation=(
                f"Suggested equivalence: {suggestion.is_equivalent}. "
                f"{suggestion.explanation}"
            ),
            requires_review=True,
        )
        for suggestion in result.suggestions
    ]

    error_count = len(result.errors)
    if result.status != "completed" and not error_count:
        error_count = 1

    issues.extend(
        ValidationIssue(
            issue_id=uuid4(),
            issue_type="SEMANTIC_MATCHER_ERROR",
            explanation="Semantic matching could not evaluate a candidate column pair.",
            requires_review=True,
        )
        for _ in range(error_count)
    )
    return issues


def create_llm() -> ChatGroq:
    """Create the Groq model using the API key from the environment."""

    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise ValueError(
            "GROQ_API_KEY is missing. Add it to your .env file."
        )

    return ChatGroq(
        model="openai/gpt-oss-120b",
        temperature=0,
        api_key=api_key,
    )


def _normalize_name(name: str) -> str:
    """Normalize a column name for comparison."""

    return name.strip().casefold()


def _ingestion_analysis_prompt(
    previous_schema: FileSchema,
    uploaded_schema: FileSchema,
) -> str:
    """Build a prompt containing column metadata only, never record values."""
    metadata = {
        "previous_columns": [
            {
                "name": column.name,
                "data_type": column.data_type,
                "position": column.position,
            }
            for column in previous_schema.columns
        ],
        "uploaded_columns": [
            {
                "name": column.name,
                "data_type": column.data_type,
                "position": column.position,
            }
            for column in uploaded_schema.columns
        ],
    }
    return f"""
Compare the previous and uploaded column metadata below.
This is the complete input: it contains column names, inferred data types,
and positions only. No row records or cell values are available or allowed.

Return:
1. semantic_matches: pairs of differently named columns that represent the
   same underlying information. A pair may have different data types; the
   application will report that as a data-type change. Do not pair a column
   with itself or match a column based only on spelling.
2. summary: one brief paragraph. State every unmatched previous column as
   "Missing column - **name**". State every unmatched uploaded column as
   "There is one additional column - **name**".    State a type difference as "Data type changed for **column** from
   old_type to new_type". If differently named semantic matches have different
   types, identify both names and the type change, without calling either
   column missing or additional. For same-type semantic matches, say
   "**old name** is semantically equivalent to **new name**". Bold all column
   names/findings with Markdown **...**. Do not invent columns or row facts.
   If only the order changed, mention that; if there are no reportable
   changes, state that no column changes were found.

Metadata:
{json.dumps(metadata, ensure_ascii=False)}
"""


async def analyze_ingestion_schema(
    previous_schema: FileSchema,
    uploaded_schema: FileSchema,
    llm=None,
) -> IngestionSchemaAnalysis:
    """Ask the LLM to identify semantic column pairs from schema metadata."""
    if (
        _normalize_name(previous_schema.client_prefix)
        != _normalize_name(uploaded_schema.client_prefix)
    ):
        raise ValueError("Cannot compare schemas belonging to different clients.")

    if llm is None:
        llm = create_llm()
    structured_llm = llm.with_structured_output(IngestionSchemaAnalysis)
    response = await structured_llm.ainvoke(
        _ingestion_analysis_prompt(previous_schema, uploaded_schema)
    )
    analysis = (
        response
        if isinstance(response, IngestionSchemaAnalysis)
        else IngestionSchemaAnalysis.model_validate(response)
    )

    previous_columns = {
        _normalize_name(column.name): column.name
        for column in previous_schema.columns
    }
    uploaded_columns = {
        _normalize_name(column.name): column.name
        for column in uploaded_schema.columns
    }
    matched_previous: set[str] = set()
    matched_uploaded: set[str] = set()
    exact_matches = set(previous_columns) & set(uploaded_columns)
    normalized_matches = []
    for pair in analysis.semantic_matches:
        previous_name = _normalize_name(pair.previous_column)
        uploaded_name = _normalize_name(pair.uploaded_column)
        if previous_name not in previous_columns or uploaded_name not in uploaded_columns:
            raise ValueError("LLM returned a column name outside the supplied schemas.")
        if previous_name == uploaded_name:
            raise ValueError("Exact-name columns must not be returned as semantic matches.")
        if previous_name in exact_matches or uploaded_name in exact_matches:
            raise ValueError("Semantic matches must not reuse exact-name columns.")
        if previous_name in matched_previous or uploaded_name in matched_uploaded:
            raise ValueError("LLM returned ambiguous semantic column matches.")
        matched_previous.add(previous_name)
        matched_uploaded.add(uploaded_name)
        normalized_matches.append(
            SchemaColumnMatch(
                previous_column=previous_columns[previous_name],
                uploaded_column=uploaded_columns[uploaded_name],
            )
        )

    analysis.semantic_matches = normalized_matches
    return analysis


def _similarity(first: str, second: str) -> float:
    """Return similarity between two normalized column names."""

    return SequenceMatcher(
        None,
        _normalize_name(first),
        _normalize_name(second),
    ).ratio()


def _find_candidate_pairs(
    standard_schema: FileSchema,
    uploaded_schema: FileSchema,
    similarity_threshold: float,
) -> list[tuple[object, object]]:
    """Find likely column pairs using deterministic Python logic.

    A pair is eligible only when:
    - Both columns have the same known normalized data type.
    - Their names are not already an exact match.
    - Their name similarity reaches the threshold.
    - They are each other's unique best candidate.
    """

    if not 0 <= similarity_threshold <= 1:
        raise ValueError("similarity_threshold must be between 0 and 1.")

    if (
        _normalize_name(standard_schema.client_prefix)
        != _normalize_name(uploaded_schema.client_prefix)
    ):
        raise ValueError(
            "Cannot compare schemas belonging to different clients."
        )

    candidates = []

    for standard_column in standard_schema.columns:
        for uploaded_column in uploaded_schema.columns:

            standard_name = _normalize_name(standard_column.name)
            uploaded_name = _normalize_name(uploaded_column.name)

            # Exact names do not need semantic matching.
            if standard_name == uploaded_name:
                continue

            # Unknown types are not safe candidates.
            if (
                standard_column.data_type == "unknown"
                or uploaded_column.data_type == "unknown"
            ):
                continue

            # Different types are not eligible.
            if standard_column.data_type != uploaded_column.data_type:
                continue

            score = _similarity(
                standard_column.name,
                uploaded_column.name,
            )

            if score >= similarity_threshold:
                candidates.append(
                    (standard_column, uploaded_column, score)
                )

    # Keep only unique mutual-best matches.
    selected_pairs = []

    for standard_column, uploaded_column, score in candidates:

        standard_options = [
            candidate_score
            for candidate_standard, _, candidate_score in candidates
            if candidate_standard.name == standard_column.name
        ]

        uploaded_options = [
            candidate_score
            for _, candidate_uploaded, candidate_score in candidates
            if candidate_uploaded.name == uploaded_column.name
        ]

        # Both columns must have one unique best match.
        if not standard_options or not uploaded_options:
            continue

        if score != max(standard_options):
            continue

        if score != max(uploaded_options):
            continue

        # Exclude ties: an ambiguous match should not be sent to the LLM.
        if standard_options.count(score) != 1:
            continue

        if uploaded_options.count(score) != 1:
            continue

        pair = (standard_column, uploaded_column)

        if pair not in selected_pairs:
            selected_pairs.append(pair)

    return selected_pairs


def _build_prompt(
    standard_column,
    uploaded_column,
) -> str:
    """Build a prompt containing column metadata only."""

    standard_description = (
        standard_column.description or "Not provided"
    )
    uploaded_description = (
        uploaded_column.description or "Not provided"
    )

    return f"""
You are a column-name semantic matching assistant.

Your task is to determine whether two column names represent
the same underlying information.

STANDARD COLUMN:
Name: {standard_column.name}
Data type: {standard_column.data_type}
Description: {standard_description}

UPLOADED COLUMN:
Name: {uploaded_column.name}
Data type: {uploaded_column.data_type}
Description: {uploaded_description}

Rules:
1. Decide only whether the two columns are semantically equivalent.
2. Similar spelling alone does not prove equivalent meaning.
3. Do not invent business rules or additional requirements.
4. Do not rename either column.
5. Do not approve or reject the uploaded file.
6. If the meaning is uncertain, set is_equivalent to false
   and confidence to Low.
7. Return a short explanation for your decision.

Return the response using the required structured output.
"""


async def suggest_semantic_matches(
    standard_schema: FileSchema,
    uploaded_schema: FileSchema,
    similarity_threshold: float = 0.60,
    llm=None,
) -> SemanticMatchResult:
    """Suggest semantic matches for eligible column pairs.

    If no LLM is passed, the function creates the configured Groq model.
    LLM failures are recorded and do not stop the overall validation.
    """

    candidate_pairs = await asyncio.to_thread(
        _find_candidate_pairs,
        standard_schema,
        uploaded_schema,
        similarity_threshold,
    )

    if not candidate_pairs:
        return SemanticMatchResult(status="completed")

    try:
        if llm is None:
            llm = create_llm()

        structured_llm = llm.with_structured_output(
            ColumnMatchResponse
        )

    except Exception as error:
        return SemanticMatchResult(
            status="unavailable",
            errors=[f"Could not initialize Groq: {error}"],
        )

    suggestions = []
    errors = []

    for standard_column, uploaded_column in candidate_pairs:

        prompt = _build_prompt(
            standard_column,
            uploaded_column,
        )

        try:
            response = await structured_llm.ainvoke(prompt)

            if isinstance(response, ColumnMatchResponse):
                validated_response = response
            else:
                validated_response = ColumnMatchResponse.model_validate(
                    response
                )

            # The LLM must not change the original column names.
            if (
                _normalize_name(validated_response.standard_column)
                != _normalize_name(standard_column.name)
                or
                _normalize_name(validated_response.uploaded_column)
                != _normalize_name(uploaded_column.name)
            ):
                raise ValueError(
                    "LLM returned column names different from the input."
                )

            suggestions.append(validated_response)

        except Exception as error:
            errors.append(
                f"Failed to match "
                f"'{standard_column.name}' with "
                f"'{uploaded_column.name}': {error}"
            )

    if errors and suggestions:
        status = "partial"
    elif errors:
        status = "unavailable"
    else:
        status = "completed"

    return SemanticMatchResult(
        status=status,
        suggestions=suggestions,
        errors=errors,
    )
