from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api import file_routes


@pytest.mark.asyncio
async def test_redeleting_deleted_file_purges_storage_versions(monkeypatch):
    file_id, client_id = uuid4(), uuid4()
    file = SimpleNamespace(
        file_id=file_id,
        client_id=client_id,
        file_status="DELETED",
        storage_key="clients/old-key",
    )
    db = AsyncMock(spec=AsyncSession)
    db.scalar.side_effect = [file, None]
    storage = Mock()
    monkeypatch.setattr(file_routes, "get_storage", lambda: storage)

    response = await file_routes.delete_client_file(
        file_id,
        client_id,
        db,
        SimpleNamespace(id=uuid4()),
    )

    assert response.status_code == 204
    storage.delete.assert_called_once_with(file.storage_key)
    db.execute.assert_not_awaited()
