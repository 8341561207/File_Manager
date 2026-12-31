"""Process single-type partner uploads against the client's accepted schema."""

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.audit.audit_service import record_audit_event
from backend.contracts.common import ValidationStatus
from backend.contracts.validation_contracts import ValidationIssue
from backend.database.models.client_schemas import ClientSchema
from backend.database.models.files import File
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.database.models.reviews import Review
from backend.database.models.validation_issues import ValidationIssue as ValidationIssueModel
from backend.database.models.validation_runs import ValidationRun
from backend.file_management.records import persist_records
from backend.file_management.retrieval import (
    get_current_standard_version,
    get_file,
    get_standard_file,
)
from backend.validation.extractor import (
    extract_file_data,
    require_unambiguous_extraction,
)
from backend.validation.schema_builder import build_file_schema
from backend.validation.schemas import (
    ColumnDefinition,
    FileSchema,
    IngestionSchemaAnalysis,
    SchemaColumnMatch,
)
from backend.validation.semantic_matcher import (
    analyze_ingestion_schema,
)
from backend.validation.structural_validator import compare_schemas
from backend.validation.transformations import apply_transformations_to_records


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UploadProcessingResult:
    file_status: str
    record_count: int = 0
    review_id: object | None = None
    message: str = ""


_DUPLICATE_SUFFIX_RE = re.compile(r"^(.+?)\s+\[([2-9]|\d{2,})\]$")


def _duplicate_base_key(name: str) -> str:
    normalized = name.strip().casefold()
    match = _DUPLICATE_SUFFIX_RE.fullmatch(normalized)
    return match.group(1).strip() if match else normalized


def _duplicate_siblings_by_base(
    uploaded_by_name: dict[str, ColumnDefinition],
) -> dict[str, list[tuple[str, ColumnDefinition]]]:
    groups: dict[str, list[tuple[str, ColumnDefinition]]] = {}
    for name, column in uploaded_by_name.items():
        groups.setdefault(_duplicate_base_key(name), []).append((name, column))
    return {
        base: members
        for base, members in groups.items()
        if base in uploaded_by_name and len(members) > 1
    }


def _schema_change_issues(
    previous_schema: FileSchema,
    uploaded_schema: FileSchema,
    semantic_matches: list[SchemaColumnMatch],
    *,
    matching_available: bool,
    column_order_changed: bool,
) -> list[ValidationIssue]:
    previous_by_name = {
        column.name.casefold(): column for column in previous_schema.columns
    }
    uploaded_by_name = {
        column.name.casefold(): column for column in uploaded_schema.columns
    }
    duplicate_groups = _duplicate_siblings_by_base(uploaded_by_name)
    matched_previous: set[str] = set()
    matched_uploaded: set[str] = set()
    issues: list[ValidationIssue] = []

    def add_type_change(
        previous_column: ColumnDefinition,
        uploaded_column: ColumnDefinition,
    ) -> None:
        issues.append(ValidationIssue(
            issue_id=uuid4(),
            issue_type="DATA_TYPE_MISMATCH",
            expected_column=previous_column.name,
            actual_column=uploaded_column.name,
            expected_data_type=previous_column.data_type,
            actual_data_type=uploaded_column.data_type,
            column_position=uploaded_column.position,
            explanation=(
                f"Data type changed from '{previous_column.data_type}' to "
                f"'{uploaded_column.data_type}'."
            ),
            requires_review=True,
        ))

    def add_semantic_or_type_issue(
        previous_column: ColumnDefinition,
        uploaded_column: ColumnDefinition,
        *,
        is_duplicate_occurrence: bool = False,
    ) -> None:
        if (
            previous_column.data_type != uploaded_column.data_type
            and previous_column.data_type != "unknown"
            and uploaded_column.data_type != "unknown"
        ):
            add_type_change(previous_column, uploaded_column)
        else:
            note = " (duplicate header occurrence)" if is_duplicate_occurrence else ""
            issues.append(ValidationIssue(
                issue_id=uuid4(),
                issue_type="SEMANTIC_COLUMN_MATCH",
                expected_column=previous_column.name,
                actual_column=uploaded_column.name,
                semantic_suggestion=uploaded_column.name,
                expected_data_type=previous_column.data_type,
                actual_data_type=uploaded_column.data_type,
                column_position=uploaded_column.position,
                explanation=(
                    f"'{previous_column.name}' is semantically equivalent to "
                    f"'{uploaded_column.name}'{note}."
                ),
                requires_review=True,
            ))

    for name in previous_by_name:
        if name not in uploaded_by_name:
            continue
        previous_column = previous_by_name[name]
        uploaded_column = uploaded_by_name[name]
        matched_previous.add(name)
        matched_uploaded.add(name)
        if (
            previous_column.data_type != uploaded_column.data_type
            and previous_column.data_type != "unknown"
            and uploaded_column.data_type != "unknown"
        ):
            add_type_change(previous_column, uploaded_column)
        for sibling_name, sibling_column in duplicate_groups.get(_duplicate_base_key(name), []):
            if sibling_name in matched_uploaded or sibling_name in previous_by_name:
                continue
            matched_uploaded.add(sibling_name)
            add_semantic_or_type_issue(
                previous_column,
                sibling_column,
                is_duplicate_occurrence=True,
            )

    for pair in semantic_matches:
        previous_name = pair.previous_column.casefold()
        uploaded_name = pair.uploaded_column.casefold()
        previous_column = previous_by_name[previous_name]
        uploaded_column = uploaded_by_name[uploaded_name]
        matched_previous.add(previous_name)
        if uploaded_name not in matched_uploaded:
            matched_uploaded.add(uploaded_name)
            add_semantic_or_type_issue(previous_column, uploaded_column)
        for sibling_name, sibling_column in duplicate_groups.get(
            _duplicate_base_key(uploaded_name), []
        ):
            if sibling_name in matched_uploaded or sibling_name in previous_by_name:
                continue
            matched_uploaded.add(sibling_name)
            add_semantic_or_type_issue(
                previous_column,
                sibling_column,
                is_duplicate_occurrence=True,
            )

    if matching_available:
        for name, column in previous_by_name.items():
            if name not in matched_previous:
                issues.append(ValidationIssue(
                    issue_id=uuid4(),
                    issue_type="MISSING_COLUMN",
                    expected_column=column.name,
                    expected_data_type=column.data_type,
                    column_position=column.position,
                    explanation=f"Column '{column.name}' is missing from the uploaded file.",
                    requires_review=True,
                ))

        for name, column in uploaded_by_name.items():
            if name not in matched_uploaded:
                issues.append(ValidationIssue(
                    issue_id=uuid4(),
                    issue_type="ADDED_COLUMN",
                    actual_column=column.name,
                    actual_data_type=column.data_type,
                    column_position=column.position,
                    explanation=f"Column '{column.name}' is additional in the uploaded file.",
                    requires_review=True,
                ))

    if column_order_changed:
        issues.append(ValidationIssue(
            issue_id=uuid4(),
            issue_type="COLUMN_ORDER_CHANGED",
            explanation="The relative order of matching columns changed.",
            requires_review=False,
        ))
    return issues


def _fallback_schema_summary(
    issues: list[ValidationIssue],
    *,
    matching_available: bool,
) -> str:
    sentences = []
    if not matching_available:
        sentences.append(
            "LLM semantic matching is unavailable; differently named columns "
            "need manual review before they can be classified as missing or additional."
        )
    semantic_by_expected: dict[str, list[str]] = {}
    for issue in issues:
        if issue.issue_type == "SEMANTIC_COLUMN_MATCH" and issue.expected_column and issue.actual_column:
            semantic_by_expected.setdefault(issue.expected_column, []).append(issue.actual_column)
    emitted_semantic_expected: set[str] = set()
    for issue in issues:
        if issue.issue_type == "MISSING_COLUMN":
            sentences.append(f"Missing column - **{issue.expected_column}**.")
        elif issue.issue_type == "ADDED_COLUMN":
            sentences.append(
                f"There is one additional column - **{issue.actual_column}**."
            )
        elif issue.issue_type == "DATA_TYPE_MISMATCH":
            columns = issue.expected_column
            if issue.actual_column != issue.expected_column:
                columns += f" → {issue.actual_column}"
            sentences.append(
                f"Data type changed for **{columns}** from "
                f"{issue.expected_data_type} to {issue.actual_data_type}."
            )
        elif issue.issue_type == "SEMANTIC_COLUMN_MATCH":
            if issue.expected_column in emitted_semantic_expected:
                continue
            emitted_semantic_expected.add(issue.expected_column)
            matched_actuals = semantic_by_expected.get(
                issue.expected_column,
                [issue.actual_column] if issue.actual_column else [],
            )
            targets = " and ".join(f"**{name}**" for name in matched_actuals)
            sentences.append(
                f"**{issue.expected_column}** is semantically equivalent to {targets}."
            )
        elif issue.issue_type == "COLUMN_ORDER_CHANGED":
            sentences.append("Column order changed.")
    return " ".join(sentences)


def _summary_matches_findings(
    summary: str,
    issues: list[ValidationIssue],
) -> bool:
    lowered = summary.casefold()
    emphasized = [
        part.casefold()
        for part in summary.split("**")[1::2]
    ]
    labels = {
        "MISSING_COLUMN": "missing column",
        "ADDED_COLUMN": "additional column",
        "DATA_TYPE_MISMATCH": "data type changed",
        "SEMANTIC_COLUMN_MATCH": "semantically equivalent",
        "COLUMN_ORDER_CHANGED": "column order changed",
    }
    present_types = {issue.issue_type for issue in issues}
    for issue_type, label in labels.items():
        if (label in lowered) != (issue_type in present_types):
            return False

    for issue in issues:
        names = []
        if issue.expected_column:
            names.append(issue.expected_column)
        if issue.actual_column and issue.actual_column != issue.expected_column:
            names.append(issue.actual_column)
        if any(not any(name.casefold() in part for part in emphasized) for name in names):
            return False
        if issue.issue_type == "DATA_TYPE_MISMATCH":
            if (
                not issue.expected_data_type
                or not issue.actual_data_type
                or issue.expected_data_type.casefold() not in lowered
                or issue.actual_data_type.casefold() not in lowered
            ):
                return False
    return True


async def _extract(db: AsyncSession, *, file_id, client_id, client_prefix: str):
    retrieved = await get_file(db, file_id, client_id)
    try:
        content = await asyncio.to_thread(retrieved.content.read)
        extracted = await extract_file_data(
            content,
            retrieved.file_format,
            filename=retrieved.filename,
        )
        require_unambiguous_extraction(extracted)
        schema = await build_file_schema(extracted, client_prefix)
        return schema, extracted["records"]
    finally:
        await asyncio.to_thread(retrieved.content.close)


async def _legacy_standard_schema(db: AsyncSession, *, client_id, client_prefix: str):
    """Use a previously activated Standard as the starting schema for upgrades."""
    try:
        standard_version = await get_current_standard_version(db, client_id)
    except Exception as exc:
        from backend.core.exceptions import StandardVersionNotFoundError

        if isinstance(exc, StandardVersionNotFoundError):
            return None, None
        raise

    standard = await get_standard_file(db, standard_version.standard_version_id, client_id)
    try:
        content = await asyncio.to_thread(standard.content.read)
        extracted = await extract_file_data(
            content,
            standard.file_format,
            filename=standard.filename,
        )
        require_unambiguous_extraction(extracted)
        schema = await build_file_schema(extracted, client_prefix)
        return standard_version, schema
    finally:
        await asyncio.to_thread(standard.content.close)


async def _locked_logical_file(db: AsyncSession, *, client_id, file_id):
    logical = await db.scalar(
        select(LogicalFile)
        .join(LogicalFileVersion, LogicalFileVersion.logical_file_id == LogicalFile.logical_file_id)
        .where(LogicalFile.client_id == client_id, LogicalFileVersion.file_id == file_id)
        .with_for_update(of=LogicalFile)
    )
    if logical is None:
        raise ValueError("Uploaded file version was not found for this client.")
    version = await db.scalar(
        select(LogicalFileVersion)
        .where(LogicalFileVersion.logical_file_id == logical.logical_file_id,
               LogicalFileVersion.file_id == file_id)
        .with_for_update()
    )
    if version is None or version.status != "PENDING":
        raise ValueError("Only a pending file upload can be processed.")
    return logical, version


async def _activate_version(db: AsyncSession, logical: LogicalFile, version: LogicalFileVersion) -> None:
    if logical.current_file_id is not None:
        previous = await db.scalar(
            select(LogicalFileVersion)
            .where(LogicalFileVersion.logical_file_id == logical.logical_file_id,
                   LogicalFileVersion.file_id == logical.current_file_id)
            .with_for_update()
        )
        if previous is not None:
            previous.status = "SUPERSEDED"
    version.status = "ACTIVE"
    logical.current_file_id = version.file_id


async def _store_validation_and_review(
    db: AsyncSession,
    *,
    file: File,
    logical: LogicalFile,
    current_schema: FileSchema,
    proposed_schema: FileSchema,
    schema_version: int,
    standard_version_id,
    structural_issue_count: int,
    issues: list[ValidationIssue],
    uploaded_by,
) -> Review:
    now = datetime.now(timezone.utc)
    run = ValidationRun(
        client_id=file.client_id,
        file_id=file.file_id,
        standard_version_id=standard_version_id,
        status=ValidationStatus.ISSUES_FOUND,
        summary=f"Schema changed: {structural_issue_count} column difference(s); awaiting user review.",
        started_at=now,
        completed_at=now,
    )
    db.add(run)
    await db.flush()
    db.add_all([
        ValidationIssueModel(
            issue_id=issue.issue_id,
            validation_run_id=run.validation_run_id,
            issue_type=issue.issue_type,
            expected_column=issue.expected_column,
            actual_column=issue.actual_column,
            expected_data_type=issue.expected_data_type,
            actual_data_type=issue.actual_data_type,
            column_position=issue.column_position,
            semantic_suggestion=issue.semantic_suggestion,
            confidence=issue.confidence.value if issue.confidence else None,
            explanation=issue.explanation,
            requires_review=issue.requires_review,
        )
        for issue in issues
    ])
    review = Review(
        validation_run_id=run.validation_run_id,
        client_id=file.client_id,
        file_id=file.file_id,
        standard_version_id=standard_version_id,
        expected_current_file_id=logical.current_file_id,
        expected_schema_version=schema_version,
        proposed_schema=proposed_schema.model_dump(mode="json"),
        status="PENDING_REVIEW",
    )
    db.add(review)
    file.file_status = "PENDING_REVIEW"
    await record_audit_event(
        db,
        actor_user_id=uploaded_by,
        client_id=file.client_id,
        action="file.schema_review_requested",
        entity_type="file",
        entity_id=file.file_id,
        details={"schema_version": schema_version, "issue_count": structural_issue_count},
    )
    await db.flush()
    return review


def _unmatched_schemas_for_semantic_analysis(
    previous_schema: FileSchema,
    uploaded_schema: FileSchema,
) -> tuple[FileSchema, FileSchema] | None:
    previous_names = {column.name.casefold() for column in previous_schema.columns}
    uploaded_by_name = {
        column.name.casefold(): column for column in uploaded_schema.columns
    }
    exact_matches = previous_names & set(uploaded_by_name)
    duplicate_groups = _duplicate_siblings_by_base(uploaded_by_name)
    covered_uploaded = set(exact_matches)
    for name in exact_matches:
        for sibling_name, _ in duplicate_groups.get(_duplicate_base_key(name), []):
            covered_uploaded.add(sibling_name)

    unmatched_previous = [
        column
        for column in previous_schema.columns
        if column.name.casefold() not in exact_matches
    ]
    unmatched_uploaded = [
        column
        for column in uploaded_schema.columns
        if column.name.casefold() not in covered_uploaded
    ]
    if not unmatched_previous or not unmatched_uploaded:
        return None
    if len(unmatched_previous) == len(previous_schema.columns) and len(unmatched_uploaded) == len(uploaded_schema.columns):
        return previous_schema, uploaded_schema
    return (
        FileSchema(client_prefix=previous_schema.client_prefix, columns=unmatched_previous),
        FileSchema(client_prefix=uploaded_schema.client_prefix, columns=unmatched_uploaded),
    )


async def process_partner_upload(
    db: AsyncSession,
    *,
    client_id,
    file_id,
    uploaded_by,
) -> UploadProcessingResult:
    """Establish/compare a schema and either ingest rows or queue review."""
    from backend.file_management.client_service import get_client

    client = await get_client(db, client_id)
    # Serialize first-upload and concurrent schema-change decisions per client.
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_name))"),
        {"lock_name": f"client-schema:{client_id}"},
    )
    file = await db.scalar(select(File).where(File.file_id == file_id, File.client_id == client_id))
    if file is None:
        raise ValueError("Uploaded file was not found for this client.")
    submitted_schema, records = await _extract(
        db, file_id=file_id, client_id=client_id, client_prefix=client.client_prefix
    )
    logical, version = await _locked_logical_file(db, client_id=client_id, file_id=file_id)
    accepted = await db.scalar(
        select(ClientSchema).where(ClientSchema.client_id == client_id).with_for_update()
    )

    standard_version_id = None
    if accepted is None:
        legacy_standard, legacy_schema = await _legacy_standard_schema(
            db, client_id=client_id, client_prefix=client.client_prefix
        )
        if legacy_schema is not None:
            accepted = ClientSchema(
                client_id=client_id,
                version=1,
                schema_json=legacy_schema.model_dump(mode="json"),
                source_file_id=legacy_standard.file_id,
                updated_by=None,
            )
            standard_version_id = legacy_standard.standard_version_id
            db.add(accepted)
            await db.flush()
        else:
            accepted = ClientSchema(
                client_id=client_id,
                version=1,
                schema_json=submitted_schema.model_dump(mode="json"),
                source_file_id=file_id,
                updated_by=uploaded_by,
            )
            db.add(accepted)
            await persist_records(db, client_id=client_id, file_id=file_id, records=records)
            await _activate_version(db, logical, version)
            file.file_status = "PROCESSED"
            await record_audit_event(
                db, actor_user_id=uploaded_by, client_id=client_id,
                action="file.ingested", entity_type="file", entity_id=file_id,
                details={"record_count": len(records), "schema_version": 1},
            )
            await db.commit()
            return UploadProcessingResult(
                "PROCESSED", len(records),
                message=f"First file processed. {len(records)} rows were added and the client schema was created.",
            )

    current_schema = FileSchema.model_validate(accepted.schema_json)
    structural_issues = await compare_schemas(current_schema, submitted_schema)
    if not structural_issues:
        transformed_records = apply_transformations_to_records(
            records,
            accepted.transformations_json,
        )
        await persist_records(db, client_id=client_id, file_id=file_id, records=transformed_records)
        await _activate_version(db, logical, version)
        file.file_status = "PROCESSED"
        await record_audit_event(
            db, actor_user_id=uploaded_by, client_id=client_id,
            action="file.ingested", entity_type="file", entity_id=file_id,
            details={"record_count": len(records), "schema_version": accepted.version},
        )
        await db.commit()
        return UploadProcessingResult(
            "PROCESSED", len(records),
            message=f"File processed. {len(records)} rows were added; the client schema did not change.",
        )

    column_order_changed = any(
        issue.issue_type == "COLUMN_ORDER_CHANGED"
        for issue in structural_issues
    )
    matching_available = True
    unmatched_pair = _unmatched_schemas_for_semantic_analysis(
        current_schema,
        submitted_schema,
    )
    if unmatched_pair is None:
        semantic_matches: list[SchemaColumnMatch] = []
        raw_summary = ""
    else:
        try:
            analysis = await analyze_ingestion_schema(*unmatched_pair)
            semantic_matches = analysis.semantic_matches
            raw_summary = analysis.summary
        except Exception:
            logger.exception(
                "Semantic schema analysis failed during upload ingestion",
                extra={"client_id": str(client_id), "file_id": str(file_id)},
            )
            semantic_matches = []
            raw_summary = ""
            matching_available = False

    issues = _schema_change_issues(
        current_schema,
        submitted_schema,
        semantic_matches,
        matching_available=matching_available,
        column_order_changed=column_order_changed,
    )
    if not matching_available:
        issues.append(ValidationIssue(
            issue_id=uuid4(),
            issue_type="SEMANTIC_MATCHER_ERROR",
            explanation="Semantic matching could not evaluate the schema.",
            requires_review=True,
        ))
    summary = raw_summary if matching_available else ""
    if not summary or not _summary_matches_findings(summary, issues):
        if matching_available and unmatched_pair is not None:
            logger.warning(
                "LLM schema summary did not match validated findings; using a deterministic summary",
                extra={"client_id": str(client_id), "file_id": str(file_id)},
            )
        summary = _fallback_schema_summary(
            issues,
            matching_available=matching_available,
        )
    issues.append(ValidationIssue(
        issue_id=uuid4(),
        issue_type="SCHEMA_CHANGE_SUMMARY",
        explanation=summary,
        requires_review=False,
    ))

    review = await _store_validation_and_review(
        db,
        file=file,
        logical=logical,
        current_schema=current_schema,
        proposed_schema=submitted_schema,
        schema_version=accepted.version,
        standard_version_id=standard_version_id,
        structural_issue_count=len(structural_issues),
        issues=issues,
        uploaded_by=uploaded_by,
    )
    await db.commit()
    return UploadProcessingResult(
        "PENDING_REVIEW", 0, review.review_id,
        message="Column changes need review. No rows were processed yet.",
    )
