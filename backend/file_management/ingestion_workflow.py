"""Process single-type partner uploads against the client's accepted schema."""

import asyncio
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
from backend.validation.extractor import extract_file_data
from backend.validation.schema_builder import build_file_schema
from backend.validation.schemas import FileSchema
from backend.validation.structural_validator import compare_schemas


@dataclass(frozen=True)
class UploadProcessingResult:
    file_status: str
    record_count: int = 0
    review_id: object | None = None
    message: str = ""


async def _extract(db: AsyncSession, *, file_id, client_id, client_prefix: str):
    retrieved = await get_file(db, file_id, client_id)
    try:
        content = await asyncio.to_thread(retrieved.content.read)
        extracted = await extract_file_data(content, retrieved.file_format)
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
        extracted = await extract_file_data(content, standard.file_format)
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
    issues: list[ValidationIssue],
    uploaded_by,
) -> Review:
    now = datetime.now(timezone.utc)
    run = ValidationRun(
        client_id=file.client_id,
        file_id=file.file_id,
        standard_version_id=standard_version_id,
        status=ValidationStatus.ISSUES_FOUND,
        summary=f"Schema changed: {len(issues)} column difference(s); awaiting user review.",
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
            requires_review=True,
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
        details={"schema_version": schema_version, "issue_count": len(issues)},
    )
    await db.flush()
    return review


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
    issues = await compare_schemas(current_schema, submitted_schema)
    if not issues:
        await persist_records(db, client_id=client_id, file_id=file_id, records=records)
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

    review = await _store_validation_and_review(
        db,
        file=file,
        logical=logical,
        current_schema=current_schema,
        proposed_schema=submitted_schema,
        schema_version=accepted.version,
        standard_version_id=standard_version_id,
        issues=issues,
        uploaded_by=uploaded_by,
    )
    await db.commit()
    return UploadProcessingResult(
        "PENDING_REVIEW", 0, review.review_id,
        message="Column changes need review. No rows were processed yet.",
    )
