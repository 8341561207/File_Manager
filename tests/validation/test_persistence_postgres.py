"""Opt-in integration tests for validation persistence.

These tests require a separately provisioned PostgreSQL database configured
with TEST_DATABASE_URL and already migrated through 20261224_0004. They never
fall back to the application DATABASE_URL.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.engine import make_url

from backend.contracts.common import ValidationStatus
from backend.contracts.validation_contracts import ValidationIssue, ValidationResult
from backend.core.config import settings
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.database.models.validation_issues import ValidationIssue as ValidationIssueModel
from backend.database.models.validation_runs import ValidationRun
from backend.validation.service import persist_validation_result


@pytest.fixture
async def validation_db():
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to a separate database migrated through 20261224_0004.")

    test_target = make_url(test_url)
    app_target = make_url(settings.database_url)
    if test_target.host == app_target.host and test_target.database == app_target.database:
        pytest.fail("TEST_DATABASE_URL resolves to the application database; refusing to write test rows.")

    engine = create_async_engine(test_url, pool_pre_ping=True)
    async with engine.connect() as connection:
        revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
        await connection.rollback()
        if revision != "20261224_0004":
            await engine.dispose()
            pytest.fail("The isolated TEST_DATABASE_URL database must be at revision 20261224_0004.")

        outer_transaction = await connection.begin()
        db = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            client_id = uuid.uuid4()
            file_id = uuid.uuid4()
            standard_version_id = uuid.uuid4()
            db.add(
                Client(
                    client_id=client_id,
                    client_name="Validation persistence integration test",
                    client_prefix=f"T{uuid.uuid4().hex[:12]}",
                )
            )
            await db.flush()
            db.add(
                File(
                    file_id=file_id,
                    client_id=client_id,
                    filename="validation-test.csv",
                    file_hash=uuid.uuid4().hex,
                    file_format="CSV",
                    storage_key=f"validation-tests/{uuid.uuid4().hex}.csv",
                    file_type="SUBMISSION",
                    file_size=1,
                    uploaded_by=uuid.uuid4(),
                )
            )
            await db.flush()
            db.add(
                StandardFileVersion(
                    standard_version_id=standard_version_id,
                    client_id=client_id,
                    file_id=file_id,
                    version_no=1,
                    status="APPROVED",
                )
            )
            await db.flush()
            yield db, client_id, file_id, standard_version_id
        finally:
            await db.close()
            if outer_transaction.is_active:
                await outer_transaction.rollback()
    await engine.dispose()


def _result(client_id, file_id, standard_version_id, status, issues=(), run_id=None):
    completed_at = datetime.now(timezone.utc)
    return ValidationResult(
        validation_run_id=run_id or uuid.uuid4(),
        client_id=client_id,
        file_id=file_id,
        standard_version_id=standard_version_id,
        overall_status=status,
        issues=list(issues),
        created_at=completed_at,
    ), completed_at - timedelta(seconds=2)


def _issue(issue_type, *, expected=None, actual=None):
    return ValidationIssue(
        issue_id=uuid.uuid4(),
        issue_type=issue_type,
        expected_column=expected,
        actual_column=actual,
        explanation=f"Integration test issue: {issue_type}",
        requires_review=True,
    )


@pytest.mark.asyncio
async def test_persists_and_retrieves_passed_run(validation_db):
    db, client_id, file_id, standard_version_id = validation_db
    result, started_at = _result(
        client_id, file_id, standard_version_id, ValidationStatus.PASSED
    )

    await persist_validation_result(db, result, started_at=started_at)

    saved = await db.scalar(
        select(ValidationRun).where(
            ValidationRun.validation_run_id == result.validation_run_id
        )
    )
    issues = (
        await db.scalars(
            select(ValidationIssueModel).where(
                ValidationIssueModel.validation_run_id == result.validation_run_id
            )
        )
    ).all()
    assert saved is not None
    assert saved.status == ValidationStatus.PASSED
    assert saved.client_id == client_id
    assert saved.file_id == file_id
    assert saved.standard_version_id == standard_version_id
    assert saved.started_at == started_at
    assert saved.completed_at == result.created_at
    assert saved.started_at <= saved.completed_at
    assert saved.summary == "PASSED; 0 structural finding(s); 0 semantic item(s); 0 operational error(s)."
    assert issues == []


@pytest.mark.asyncio
async def test_persists_issues_found_with_multiple_issues_and_counts(validation_db):
    db, client_id, file_id, standard_version_id = validation_db
    issues = [
        _issue("MISSING_COLUMN", expected="Name"),
        _issue("DATA_TYPE_MISMATCH", expected="Amount", actual="Amount"),
        _issue("SEMANTIC_MATCH_SUGGESTION", expected="Client", actual="Account"),
        _issue("SEMANTIC_MATCHER_ERROR"),
    ]
    result, started_at = _result(
        client_id,
        file_id,
        standard_version_id,
        ValidationStatus.ISSUES_FOUND,
        issues,
    )

    await persist_validation_result(db, result, started_at=started_at)

    saved = await db.scalar(
        select(ValidationRun).where(
            ValidationRun.validation_run_id == result.validation_run_id
        )
    )
    saved_issues = (
        await db.scalars(
            select(ValidationIssueModel)
            .where(ValidationIssueModel.validation_run_id == result.validation_run_id)
            .order_by(ValidationIssueModel.issue_type)
        )
    ).all()
    assert saved is not None
    assert saved.status == ValidationStatus.ISSUES_FOUND
    assert saved.started_at <= saved.completed_at
    assert saved.summary == "ISSUES_FOUND; 2 structural finding(s); 2 semantic item(s); 0 operational error(s)."
    assert len(saved_issues) == 4
    assert {issue.issue_type for issue in saved_issues} == {
        "MISSING_COLUMN",
        "DATA_TYPE_MISMATCH",
        "SEMANTIC_MATCH_SUGGESTION",
        "SEMANTIC_MATCHER_ERROR",
    }
    assert all(issue.validation_run_id == result.validation_run_id for issue in saved_issues)
    assert all(issue.requires_review for issue in saved_issues)


@pytest.mark.asyncio
async def test_persists_failed_run_and_operational_summary(validation_db):
    db, client_id, file_id, standard_version_id = validation_db
    result, started_at = _result(
        client_id,
        file_id,
        standard_version_id,
        ValidationStatus.FAILED,
        [_issue("VALIDATION_ERROR")],
    )

    await persist_validation_result(db, result, started_at=started_at)

    saved = await db.scalar(
        select(ValidationRun).where(
            ValidationRun.validation_run_id == result.validation_run_id
        )
    )
    saved_issue = await db.scalar(
        select(ValidationIssueModel).where(
            ValidationIssueModel.validation_run_id == result.validation_run_id
        )
    )
    assert saved is not None
    assert saved.status == ValidationStatus.FAILED
    assert saved.started_at <= saved.completed_at
    assert saved.summary == "FAILED; 0 structural finding(s); 0 semantic item(s); 1 operational error(s)."
    assert saved_issue is not None
    assert saved_issue.issue_type == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_database_failure_rolls_back_failed_persistence(validation_db):
    db, client_id, file_id, standard_version_id = validation_db
    result, started_at = _result(
        client_id, file_id, standard_version_id, ValidationStatus.PASSED
    )
    await persist_validation_result(db, result, started_at=started_at)

    duplicate_result, duplicate_started_at = _result(
        client_id,
        file_id,
        standard_version_id,
        ValidationStatus.FAILED,
        run_id=result.validation_run_id,
    )
    with pytest.raises(IntegrityError):
        await persist_validation_result(
            db, duplicate_result, started_at=duplicate_started_at
        )

    saved = await db.scalar(
        select(ValidationRun).where(
            ValidationRun.validation_run_id == result.validation_run_id
        )
    )
    assert saved is not None
    assert saved.status == ValidationStatus.PASSED
