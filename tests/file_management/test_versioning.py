from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from backend.core.exceptions import FileVersionNotEligibleError, StaleFileVersionError
from backend.file_management import versioning


@pytest.mark.asyncio
async def test_activation_requires_recorded_approval_and_updates_current_pointer(monkeypatch):
    client_id, file_id, old_file_id, decision_id = uuid4(), uuid4(), uuid4(), uuid4()
    decision = SimpleNamespace(decision_id=decision_id, review_id=uuid4(), decision="APPROVED")
    review = SimpleNamespace(review_id=decision.review_id, client_id=client_id, file_id=file_id,
                             expected_current_file_id=old_file_id, status="APPROVED_PENDING_ACTIVATION")
    logical = SimpleNamespace(logical_file_id=uuid4(), current_file_id=old_file_id)
    candidate = SimpleNamespace(logical_file_id=logical.logical_file_id, file_id=file_id, status="PENDING")
    previous = SimpleNamespace(status="ACTIVE")
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[decision, review, logical, candidate, previous]),
                         flush=AsyncMock())

    activated = await versioning.activate_approved_file_version(
        db, client_id=client_id, candidate_file_id=file_id,
        expected_current_file_id=old_file_id, approval_decision_id=decision_id,
    )

    assert activated is candidate
    assert logical.current_file_id == file_id
    assert candidate.status == "ACTIVE"
    assert previous.status == "SUPERSEDED"
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_activation_rejects_stale_expected_current_version():
    client_id, file_id, old_file_id, newer_file_id, decision_id = (uuid4() for _ in range(5))
    decision = SimpleNamespace(decision_id=decision_id, review_id=uuid4(), decision="APPROVED")
    review = SimpleNamespace(review_id=decision.review_id, client_id=client_id, file_id=file_id,
                             expected_current_file_id=old_file_id, status="APPROVED_PENDING_ACTIVATION")
    logical = SimpleNamespace(logical_file_id=uuid4(), current_file_id=newer_file_id)
    candidate = SimpleNamespace(logical_file_id=logical.logical_file_id, file_id=file_id, status="PENDING")
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[decision, review, logical, candidate]), flush=AsyncMock())

    with pytest.raises(StaleFileVersionError):
        await versioning.activate_approved_file_version(
            db, client_id=client_id, candidate_file_id=file_id,
            expected_current_file_id=old_file_id, approval_decision_id=decision_id,
        )
    db.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_activation_rejects_missing_approval():
    db = SimpleNamespace(scalar=AsyncMock(return_value=None), flush=AsyncMock())
    with pytest.raises(FileVersionNotEligibleError):
        await versioning.activate_approved_file_version(
            db, client_id=uuid4(), candidate_file_id=uuid4(),
            expected_current_file_id=None, approval_decision_id=uuid4(),
        )
