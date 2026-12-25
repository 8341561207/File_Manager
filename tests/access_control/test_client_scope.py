import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.access_control.client_scope import resolve_client_scope


def test_client_scope_uses_authenticated_user_client_id():
    client_id = uuid.uuid4()
    current_user = SimpleNamespace(client_id=client_id)

    assert resolve_client_scope(current_user) == client_id


def test_client_scope_accepts_matching_requested_client_id():
    client_id = uuid.uuid4()
    current_user = SimpleNamespace(client_id=client_id)

    assert resolve_client_scope(current_user, client_id) == client_id


def test_client_scope_rejects_mismatched_requested_client_id():
    current_user = SimpleNamespace(client_id=uuid.uuid4())

    with pytest.raises(HTTPException) as error:
        resolve_client_scope(current_user, uuid.uuid4())

    assert error.value.status_code == 403


def test_client_scope_rejects_user_without_client_id():
    current_user = SimpleNamespace(client_id=None)

    with pytest.raises(HTTPException) as error:
        resolve_client_scope(current_user)

    assert error.value.status_code == 403
