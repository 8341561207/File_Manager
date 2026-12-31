from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api import file_routes
from backend.validation.extractor import AmbiguousFileExtractionError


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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("processing_error", "expected_status"),
    [
        (AmbiguousFileExtractionError("Ambiguous sheet", {"candidates": []}), 422),
        (RuntimeError("Unexpected parser failure"), 500),
    ],
)
async def test_upload_deletes_bucket_object_when_processing_rejects_or_fails(
    monkeypatch, processing_error, expected_status
):
    client_id, file_id, user_id = uuid4(), uuid4(), uuid4()
    storage_key = f"clients/{client_id}/{file_id.hex}.csv"
    uploaded_row = SimpleNamespace(
        file_id=file_id,
        client_id=client_id,
        filename="ACME_bad.csv",
        file_status="UPLOADED",
        storage_key=storage_key,
    )
    logical_version = SimpleNamespace(status="PENDING")
    db = AsyncMock(spec=AsyncSession)
    db.get.return_value = uploaded_row
    db.scalar.return_value = logical_version

    storage = Mock()
    audit = AsyncMock()
    monkeypatch.setattr(file_routes, "enforce_client_scope", AsyncMock())
    monkeypatch.setattr(
        file_routes,
        "upload_file",
        AsyncMock(return_value=SimpleNamespace(file=uploaded_row, duplicate=None)),
    )
    monkeypatch.setattr(
        file_routes,
        "process_partner_upload",
        AsyncMock(side_effect=processing_error),
    )
    monkeypatch.setattr(file_routes, "get_storage", lambda: storage)
    monkeypatch.setattr(file_routes, "record_audit_event", audit)

    upload_param = SimpleNamespace(filename="ACME_bad.csv", file=BytesIO(b"a,b\n1,2\n"))
    with pytest.raises(HTTPException) as exc_info:
        await file_routes.upload_client_file(
            client_id=client_id,
            content=upload_param,
            response=None,
            db=db,
            user=SimpleNamespace(id=user_id),
        )

    assert exc_info.value.status_code == expected_status
    storage.delete.assert_called_once_with(storage_key)
    assert uploaded_row.file_status == "FAILED"
    assert logical_version.status == "REJECTED"
    audit.assert_awaited_once()
    assert audit.call_args.kwargs["details"]["storage_object_deleted"] is True
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_upload_cleanup_does_not_access_expired_user_after_rollback(monkeypatch):
    client_id, file_id, user_id = uuid4(), uuid4(), uuid4()
    storage_key = f"clients/{client_id}/{file_id.hex}.csv"
    rolled_back = False

    class ExpiringUser:
        @property
        def id(self):
            if rolled_back:
                raise AssertionError("user.id accessed after db.rollback()")
            return user_id

    uploaded_row = SimpleNamespace(
        file_id=file_id,
        client_id=client_id,
        filename="MK_20_two_tables_ambiguous.csv",
        file_status="UPLOADED",
        storage_key=storage_key,
    )
    db = AsyncMock(spec=AsyncSession)

    async def rollback():
        nonlocal rolled_back
        rolled_back = True

    db.rollback.side_effect = rollback
    db.get.return_value = uploaded_row
    db.scalar.return_value = SimpleNamespace(status="PENDING")

    storage = Mock()
    audit = AsyncMock()
    monkeypatch.setattr(file_routes, "enforce_client_scope", AsyncMock())
    monkeypatch.setattr(
        file_routes,
        "upload_file",
        AsyncMock(return_value=SimpleNamespace(file=uploaded_row, duplicate=None)),
    )
    monkeypatch.setattr(
        file_routes,
        "process_partner_upload",
        AsyncMock(side_effect=AmbiguousFileExtractionError("Ambiguous", {"candidates": []})),
    )
    monkeypatch.setattr(file_routes, "get_storage", lambda: storage)
    monkeypatch.setattr(file_routes, "record_audit_event", audit)

    upload_param = SimpleNamespace(
        filename="MK_20_two_tables_ambiguous.csv",
        file=BytesIO(b"a,b\n1,2\n"),
    )
    with pytest.raises(HTTPException) as exc_info:
        await file_routes.upload_client_file(
            client_id=client_id,
            content=upload_param,
            response=None,
            db=db,
            user=ExpiringUser(),
        )

    assert exc_info.value.status_code == 422
    storage.delete.assert_called_once_with(storage_key)
    assert audit.call_args.kwargs["actor_user_id"] == user_id


@pytest.mark.asyncio
async def test_delete_same_structure_file_removes_file_metadata(monkeypatch):
    file_id, client_id, logical_id = uuid4(), uuid4(), uuid4()
    file = SimpleNamespace(
        file_id=file_id,
        client_id=client_id,
        filename="MK_02_same.csv",
        file_status="PROCESSED",
        storage_key=f"clients/{client_id}/{file_id.hex}.csv",
    )
    logical_version = SimpleNamespace(logical_file_id=logical_id, file_id=file_id, status="ACTIVE")
    logical = SimpleNamespace(logical_file_id=logical_id, current_file_id=file_id)

    db = AsyncMock(spec=AsyncSession)
    db.scalar.side_effect = [
        file,             # File FOR UPDATE
        None,             # blocked_review
        logical_version,  # LogicalFileVersion
        logical,          # LogicalFile
        None,             # StandardFileVersion
        None,             # is_active_schema_source
        None,             # ValidationRun
        None,             # Review.file_id
        None,             # active expected_current_file_id
        0,                # remaining_versions
    ]
    db.get.return_value = logical
    storage = Mock()
    audit = AsyncMock()
    monkeypatch.setattr(file_routes, "get_storage", lambda: storage)
    monkeypatch.setattr(file_routes, "record_audit_event", audit)

    response = await file_routes.delete_client_file(
        file_id,
        client_id,
        db,
        SimpleNamespace(id=uuid4()),
    )

    assert response.status_code == 204
    storage.delete.assert_called_once_with(file.storage_key)
    assert logical.current_file_id is None
    db.delete.assert_any_await(logical_version)
    db.delete.assert_any_await(logical)
    db.delete.assert_any_await(file)
    assert audit.call_args.kwargs["details"]["metadata_deleted"] is True
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_schema_source_file_keeps_metadata_for_next_standard(monkeypatch):
    file_id, client_id = uuid4(), uuid4()
    file = SimpleNamespace(
        file_id=file_id,
        client_id=client_id,
        filename="MK_01_standard.csv",
        file_status="PROCESSED",
        storage_key=f"clients/{client_id}/{file_id.hex}.csv",
    )

    db = AsyncMock(spec=AsyncSession)
    db.scalar.side_effect = [
        file,       # File FOR UPDATE
        None,       # blocked_review
        None,       # LogicalFileVersion
        None,       # StandardFileVersion
        client_id,  # is_active_schema_source (ClientSchema.source_file_id == file_id)
        None,       # ValidationRun
        None,       # Review.file_id
        None,       # active expected_current_file_id
    ]
    storage = Mock()
    audit = AsyncMock()
    monkeypatch.setattr(file_routes, "get_storage", lambda: storage)
    monkeypatch.setattr(file_routes, "record_audit_event", audit)

    response = await file_routes.delete_client_file(
        file_id,
        client_id,
        db,
        SimpleNamespace(id=uuid4()),
    )

    assert response.status_code == 204
    storage.delete.assert_called_once_with(file.storage_key)
    assert file.file_status == "DELETED"
    db.delete.assert_not_awaited()
    assert audit.call_args.kwargs["details"]["metadata_deleted"] is False
    db.commit.assert_awaited_once()
