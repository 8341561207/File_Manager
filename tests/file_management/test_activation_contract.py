"""Focused activation contract unit tests."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import (
    StaleFileVersionError,
    StandardNotApprovedError,
)
from backend.file_management.standard_versions import activate_approved_standard


def _db() -> AsyncMock:
    return AsyncMock(spec=AsyncSession)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("expected_file_id", "expected_version_id"),
    [
        (uuid.uuid4(), uuid.uuid4()),
        (None, uuid.uuid4()),
        (uuid.uuid4(), None),
    ],
)
async def test_stale_conflict_for_either_expected_value(
    expected_file_id,
    expected_version_id,
):
    client_id = uuid.uuid4()
    file_id = uuid.uuid4()
    approval_id = uuid.uuid4()
    current_file_id = uuid.uuid4()
    current_version_id = uuid.uuid4()
    db = _db()
    db.scalar.side_effect = [
        SimpleNamespace(client_id=client_id),
        SimpleNamespace(decision_id=approval_id),
        SimpleNamespace(
            client_id=client_id,
            standard_version_id=current_version_id,
        ),
    ]
    db.get.side_effect = [
        SimpleNamespace(
            standard_version_id=current_version_id,
            file_id=current_file_id,
        )
    ]

    with pytest.raises(StaleFileVersionError):
        await activate_approved_standard(
            db,
            client_id=client_id,
            file_id=file_id,
            expected_current_file_id=expected_file_id,
            expected_current_version_id=expected_version_id,
            approval_decision_id=approval_id,
        )

    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_first_activation_accepts_none_expected_values():
    client_id = uuid.uuid4()
    file_id = uuid.uuid4()
    approval_id = uuid.uuid4()
    version = SimpleNamespace(
        standard_version_id=uuid.uuid4(),
        file_id=file_id,
        status="APPROVED",
        client_id=client_id,
    )
    db = _db()
    db.scalar.side_effect = [
        SimpleNamespace(client_id=client_id),
        SimpleNamespace(decision_id=approval_id),
        None,
        version,
    ]
    db.get.side_effect = [
        SimpleNamespace(client_id=client_id, file_id=file_id, file_type="STANDARD"),
        None,
    ]

    result = await activate_approved_standard(
        db,
        client_id=client_id,
        file_id=file_id,
        expected_current_file_id=None,
        expected_current_version_id=None,
        approval_decision_id=approval_id,
    )

    assert result is version
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_idempotent_retry_returns_existing_current_standard():
    client_id = uuid.uuid4()
    file_id = uuid.uuid4()
    approval_id = uuid.uuid4()
    current_version_id = uuid.uuid4()
    current = SimpleNamespace(
        client_id=client_id,
        standard_version_id=current_version_id,
    )
    version = SimpleNamespace(
        standard_version_id=current_version_id,
        file_id=file_id,
    )
    db = _db()
    db.scalar.side_effect = [
        SimpleNamespace(client_id=client_id),
        SimpleNamespace(decision_id=approval_id),
        current,
    ]
    db.get.side_effect = [
        version,
        SimpleNamespace(
            client_id=client_id,
            file_id=file_id,
            file_type="STANDARD",
        ),
        version,
    ]

    result = await activate_approved_standard(
        db,
        client_id=client_id,
        file_id=file_id,
        expected_current_file_id=file_id,
        expected_current_version_id=current_version_id,
        approval_decision_id=approval_id,
    )

    assert result is version
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_approval_must_reference_candidate_and_client():
    db = _db()
    db.scalar.side_effect = [
        SimpleNamespace(client_id=uuid.uuid4()),
        None,
    ]

    with pytest.raises(StandardNotApprovedError):
        await activate_approved_standard(
            db,
            client_id=uuid.uuid4(),
            file_id=uuid.uuid4(),
            expected_current_file_id=None,
            expected_current_version_id=None,
            approval_decision_id=uuid.uuid4(),
        )

    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()
