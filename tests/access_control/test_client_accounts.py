from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.scoping import enforce_client_scope
from backend.api import client_routes, user_routes


@pytest.mark.asyncio
async def test_client_account_lists_only_its_assigned_client():
    client_id = uuid4()
    user = SimpleNamespace(id=uuid4(), client_id=client_id)
    client = SimpleNamespace(client_id=client_id, client_name="Partner", is_active=True)
    role_results = MagicMock()
    role_results.all.return_value = ["CLIENT"]
    db = AsyncMock(spec=AsyncSession)
    db.scalars.return_value = role_results
    db.scalar.return_value = client

    result = await client_routes.list_assigned_client(db, user)

    assert result == [client]
    query = db.scalar.await_args.args[0]
    assert client_id in query.compile().params.values()


@pytest.mark.asyncio
async def test_client_directory_rejects_non_client_accounts():
    user = SimpleNamespace(id=uuid4(), client_id=uuid4())
    role_results = MagicMock()
    role_results.all.return_value = ["VIEWER"]
    db = AsyncMock(spec=AsyncSession)
    db.scalars.return_value = role_results

    with pytest.raises(HTTPException) as error:
        await client_routes.list_assigned_client(db, user)

    assert error.value.status_code == 403
    db.scalar.assert_not_awaited()


@pytest.mark.asyncio
async def test_client_account_cannot_change_its_file_scope():
    client_id = uuid4()
    user = SimpleNamespace(id=uuid4(), client_id=client_id)
    role_results = MagicMock()
    role_results.all.return_value = ["CLIENT"]
    db = AsyncMock(spec=AsyncSession)
    db.scalars.return_value = role_results

    await enforce_client_scope(db, user, client_id)
    with pytest.raises(HTTPException) as error:
        await enforce_client_scope(db, user, uuid4())

    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_client_user_creation_requires_a_client_assignment():
    payload = user_routes.UserCreate(
        username="partner",
        email="partner@example.test",
        password="a-strong-password",
        role="CLIENT",
    )
    db = AsyncMock(spec=AsyncSession)

    with pytest.raises(HTTPException) as error:
        await user_routes.create_user(payload, db, SimpleNamespace(id=uuid4()))

    assert error.value.status_code == 422
    db.scalar.assert_not_awaited()


@pytest.mark.asyncio
async def test_internal_user_creation_rejects_a_client_assignment():
    payload = user_routes.UserCreate(
        username="viewer",
        email="viewer@example.test",
        password="a-strong-password",
        role="VIEWER",
        client_id=uuid4(),
    )
    db = AsyncMock(spec=AsyncSession)

    with pytest.raises(HTTPException) as error:
        await user_routes.create_user(payload, db, SimpleNamespace(id=uuid4()))

    assert error.value.status_code == 422
    db.scalar.assert_not_awaited()


@pytest.mark.asyncio
async def test_client_user_creation_persists_the_assignment(monkeypatch):
    client_id = uuid4()
    client = SimpleNamespace(client_id=client_id, is_active=True)
    role = SimpleNamespace(id=uuid4())
    db = AsyncMock(spec=AsyncSession)
    db.scalar.side_effect = [client, None, None, role]
    created_objects = []
    db.add.side_effect = created_objects.append

    async def refresh_created_user(user):
        user.created_at = datetime.now(timezone.utc)

    db.refresh.side_effect = refresh_created_user
    audit = AsyncMock()
    monkeypatch.setattr(user_routes, "hash_password", lambda _: "hashed")
    monkeypatch.setattr(user_routes, "record_audit_event", audit)
    payload = user_routes.UserCreate(
        username="partner",
        email="partner@example.test",
        password="a-strong-password",
        role="CLIENT",
        client_id=client_id,
    )

    result = await user_routes.create_user(payload, db, SimpleNamespace(id=uuid4()))

    assert result.client_id == client_id
    assert result.roles == ["CLIENT"]
    assert created_objects[0].client_id == client_id
    assert created_objects[1].role_id == role.id
    audit.assert_awaited_once()
    db.commit.assert_awaited_once()
