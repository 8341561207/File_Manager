from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from backend.api import review_routes
from backend.core.exceptions import StaleFileVersionError


@pytest.mark.asyncio
async def test_retry_activation_returns_stale_conflict_without_expired_user_access(monkeypatch):
    review_id, client_id, file_id, user_id = (uuid4() for _ in range(4))
    review = SimpleNamespace(
        review_id=review_id,
        client_id=client_id,
        file_id=file_id,
        status="APPROVED_PENDING_ACTIVATION",
    )

    class Session:
        def __init__(self):
            self.expired = False
            self.get = AsyncMock(return_value=review)
            self.rollback = AsyncMock(side_effect=self.expire)
            self.commit = AsyncMock()

        async def expire(self):
            self.expired = True

    class User:
        @property
        def id(self):
            if db.expired:
                raise AssertionError("expired user identity was accessed after rollback")
            return user_id

    db = Session()
    audit = AsyncMock()
    monkeypatch.setattr(
        review_routes,
        "activate_review",
        AsyncMock(side_effect=StaleFileVersionError("Client schema changed.")),
    )
    monkeypatch.setattr(review_routes, "record_audit_event", audit)

    with pytest.raises(HTTPException) as exc_info:
        await review_routes.retry_review_activation(review_id, db, User())

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "Client schema changed."
    assert review.status == "STALE_CONFLICT"
    db.rollback.assert_awaited_once()
    db.commit.assert_awaited_once()
    audit.assert_awaited_once_with(
        db,
        actor_user_id=user_id,
        client_id=client_id,
        action="review.stale_conflict",
        entity_type="review",
        entity_id=review_id,
        details={"file_id": str(file_id)},
    )
