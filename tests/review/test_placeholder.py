"""Focused Member 3 review and audit unit tests."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.audit.audit_service import sanitize_audit_details
from backend.review.decisions import (
    ReviewConflictError,
    ReviewInvalidTransitionError,
)
from backend.review.review_service import reject_validation_run
from backend.review import review_service
from backend.database.models.review_decisions import ReviewDecision


def test_audit_details_remove_sensitive_values():
    details = sanitize_audit_details(
        {
            "password": "secret",
            "token": "jwt",
            "database_url": "postgresql://secret",
            "storage_key": "private/path",
            "raw_content": "sensitive",
            "file_id": str(uuid.uuid4()),
            "outcome": "approved",
        }
    )

    assert "password" not in details
    assert "token" not in details
    assert "database_url" not in details
    assert "storage_key" not in details
    assert "raw_content" not in details
    assert details["outcome"] == "approved"


@pytest.mark.asyncio
async def test_rejection_requires_reason_before_database_access():
    db = AsyncMock(spec=AsyncSession)
    reviewer = SimpleNamespace(id=uuid.uuid4())

    with pytest.raises(ReviewInvalidTransitionError):
        await reject_validation_run(
            db,
            validation_run_id=uuid.uuid4(),
            reviewer=reviewer,
            reason=" ",
        )

    db.scalar.assert_not_awaited()


def test_audit_allowlist_rejects_fake_secrets_and_raw_content():
    details = sanitize_audit_details(
        {
            "password": "fake-password",
            "token": "fake-token",
            "database_url": "postgresql://fake",
            "storage_key": "private-file-key",
            "raw_content": "secret raw bytes",
            "payload": "password=fake raw file content",
            "error": "fake-token postgres://secret",
            "error_code": "ACTIVATION_FAILED",
            "file_id": str(uuid.uuid4()),
        }
    )

    assert details["error_code"] == "ACTIVATION_FAILED"
    assert "password" not in repr(details)
    assert "fake-token" not in repr(details)
    assert "postgres://" not in repr(details)
    assert "raw bytes" not in repr(details)


def test_migration_tracks_only_auth_tables_it_created():
    import importlib

    migration = importlib.import_module(
        "backend.database.migrations.versions."
        "20261224_0004_member3_review_audit"
    )

    assert migration.AUTH_OWNERSHIP_TABLE == "member3_migration_auth_tables"
    assert migration.AUTH_TABLE_NAMES == {"users", "roles", "user_roles"}


class _NestedSavepoint:
    def __init__(self):
        self.exc = None
        self.entered = False
        self.exited = False

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        self.exc = exc
        self.exited = True
        return False


@pytest.mark.asyncio
async def test_unexpected_activation_failure_rolls_back_savepoint_and_preserves_approval(
    monkeypatch,
):
    run = SimpleNamespace(
        validation_run_id=uuid.uuid4(),
        client_id=uuid.uuid4(),
        file_id=uuid.uuid4(),
        standard_version_id=uuid.uuid4(),
        status=SimpleNamespace(value="ISSUES_FOUND"),
    )
    run.status = "ISSUES_FOUND"
    reviewer = SimpleNamespace(id=uuid.uuid4())
    file = SimpleNamespace(file_status="PENDING_REVIEW")
    db = AsyncMock(spec=AsyncSession)
    db.scalar.side_effect = [run, file, None]
    db.get.return_value = None
    role_results = MagicMock()
    role_results.all.return_value = []
    db.scalars.return_value = role_results
    nested = _NestedSavepoint()
    db.begin_nested.return_value = nested

    async def fail_activation(*args, **kwargs):
        raise RuntimeError(
            "password=fake-token raw-content=secret DATABASE_URL=postgres://fake"
        )

    monkeypatch.setattr(
        review_service,
        "activate_approved_standard",
        fail_activation,
    )

    with pytest.raises(ReviewConflictError):
        await review_service.approve_validation_run(
            db,
            validation_run_id=run.validation_run_id,
            reviewer=reviewer,
        )

    assert nested.entered
    assert nested.exited
    assert isinstance(nested.exc, RuntimeError)
    assert db.commit.await_count == 1

    added_types = [call.args[0].__class__.__name__ for call in db.add.call_args_list]
    assert "ReviewDecision" in added_types
