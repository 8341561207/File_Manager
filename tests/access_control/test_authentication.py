import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import jwt
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control import authentication, permissions
from backend.api import auth_routes
from backend.contracts.auth_contracts import LoginRequest
from backend.core import security
from backend.core.config import Settings
from backend.database.models.users import User


TEST_JWT_SECRET_KEY = "test-only-signing-key-for-auth-tests"
DATABASE_URL = "postgresql+psycopg://user:password@localhost/test_db"


@pytest.mark.asyncio
async def test_login_awaits_async_user_query(monkeypatch):
    user = SimpleNamespace(
        id=uuid.uuid4(),
        username="reviewer",
        email="reviewer@example.test",
        password_hash="hashed",
        is_active=True,
    )
    db = AsyncMock(spec=AsyncSession)
    db.scalar.return_value = user
    monkeypatch.setattr(auth_routes, "verify_password", lambda *_: True)
    monkeypatch.setattr(auth_routes, "create_access_token", lambda _: "token")

    response = await auth_routes.login(
        LoginRequest(email=user.email, password="password"),
        db,
    )

    db.scalar.assert_awaited_once()
    assert response.access_token == "token"


@pytest.mark.asyncio
async def test_current_user_awaits_async_user_lookup(monkeypatch):
    user_id = uuid.uuid4()
    user = SimpleNamespace(id=user_id, is_active=True)
    db = AsyncMock(spec=AsyncSession)
    db.get.return_value = user
    monkeypatch.setattr(authentication, "decode_access_token", lambda _: user_id)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="token",
    )

    result = await authentication.get_current_user(credentials, db)

    db.get.assert_awaited_once_with(User, user_id)
    assert result is user


@pytest.mark.asyncio
async def test_current_user_rejects_missing_token():
    db = AsyncMock(spec=AsyncSession)

    with pytest.raises(HTTPException) as error:
        await authentication.get_current_user(credentials=None, db=db)

    assert error.value.status_code == 401
    db.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_current_user_rejects_invalid_token(monkeypatch):
    db = AsyncMock(spec=AsyncSession)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="invalid-token",
    )

    def reject_token(_):
        raise jwt.InvalidTokenError("invalid")

    monkeypatch.setattr(authentication, "decode_access_token", reject_token)

    with pytest.raises(HTTPException) as error:
        await authentication.get_current_user(credentials, db)

    assert error.value.status_code == 401
    db.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_current_user_rejects_malformed_jwt_without_database_lookup(
    monkeypatch,
):
    secret = TEST_JWT_SECRET_KEY
    monkeypatch.setattr(
        security,
        "settings",
        SimpleNamespace(jwt_secret_key=secret, jwt_algorithm="HS256"),
    )
    db = AsyncMock(spec=AsyncSession)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="not-a-valid-jwt",
    )

    with pytest.raises(HTTPException) as error:
        await authentication.get_current_user(credentials, db)

    assert error.value.status_code == 401
    db.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_current_user_rejects_expired_jwt_without_database_lookup(
    monkeypatch,
):
    secret = TEST_JWT_SECRET_KEY
    monkeypatch.setattr(
        security,
        "settings",
        SimpleNamespace(jwt_secret_key=secret, jwt_algorithm="HS256"),
    )
    expired_token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "exp": datetime.now(timezone.utc) - timedelta(seconds=1),
        },
        secret,
        algorithm="HS256",
    )
    db = AsyncMock(spec=AsyncSession)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials=expired_token,
    )

    with pytest.raises(HTTPException) as error:
        await authentication.get_current_user(credentials, db)

    assert error.value.status_code == 401
    db.get.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("user_exists", [False, True])
async def test_login_rejects_invalid_credentials(monkeypatch, user_exists):
    user = (
        SimpleNamespace(
            id=uuid.uuid4(),
            username="reviewer",
            email="reviewer@example.test",
            password_hash="hashed",
            is_active=True,
        )
        if user_exists
        else None
    )
    db = AsyncMock(spec=AsyncSession)
    db.scalar.return_value = user
    monkeypatch.setattr(auth_routes, "verify_password", lambda *_: False)

    with pytest.raises(HTTPException) as error:
        await auth_routes.login(
            LoginRequest(email="reviewer@example.test", password="wrong"),
            db,
        )

    assert error.value.status_code == 401
    db.scalar.assert_awaited_once()


@pytest.mark.asyncio
async def test_current_user_rejects_inactive_user(monkeypatch):
    user_id = uuid.uuid4()
    db = AsyncMock(spec=AsyncSession)
    db.get.return_value = SimpleNamespace(id=user_id, is_active=False)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="valid-token",
    )
    monkeypatch.setattr(authentication, "decode_access_token", lambda _: user_id)

    with pytest.raises(HTTPException) as error:
        await authentication.get_current_user(credentials, db)

    assert error.value.status_code == 401
    db.get.assert_awaited_once_with(User, user_id)


@pytest.mark.asyncio
async def test_permission_checker_awaits_role_lookup():
    current_user = SimpleNamespace(id=uuid.uuid4())
    db = AsyncMock(spec=AsyncSession)
    role_results = MagicMock()
    role_results.all.return_value = ["REVIEWER"]
    db.scalars.return_value = role_results

    checker = permissions.require_permission("files:read_pending")
    result = await checker(current_user=current_user, db=db)

    db.scalars.assert_awaited_once()
    assert result is current_user


@pytest.mark.asyncio
async def test_permission_checker_rejects_user_without_permission():
    current_user = SimpleNamespace(id=uuid.uuid4())
    db = AsyncMock(spec=AsyncSession)
    role_results = MagicMock()
    role_results.all.return_value = ["VIEWER"]
    db.scalars.return_value = role_results

    checker = permissions.require_permission("files:approve")

    with pytest.raises(HTTPException) as error:
        await checker(current_user=current_user, db=db)

    assert error.value.status_code == 403
    db.scalars.assert_awaited_once()


@pytest.mark.asyncio
async def test_permission_checker_rejects_user_without_roles():
    current_user = SimpleNamespace(id=uuid.uuid4())
    db = AsyncMock(spec=AsyncSession)
    role_results = MagicMock()
    role_results.all.return_value = []
    db.scalars.return_value = role_results

    checker = permissions.require_permission("files:read_pending")

    with pytest.raises(HTTPException) as error:
        await checker(current_user=current_user, db=db)

    assert error.value.status_code == 403
    db.scalars.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("role_name", ["AUDITOR", "ADMINISTRATOR", ""])
async def test_permission_checker_rejects_unknown_role_names(role_name):
    current_user = SimpleNamespace(id=uuid.uuid4())
    db = AsyncMock(spec=AsyncSession)
    role_results = MagicMock()
    role_results.all.return_value = [role_name]
    db.scalars.return_value = role_results

    checker = permissions.require_permission("clients:read_all")

    with pytest.raises(HTTPException) as error:
        await checker(current_user=current_user, db=db)

    assert error.value.status_code == 403
    db.scalars.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "permission",
    [
        "files:read_pending_content",
        "files:approve",
        "files:reject",
    ],
)
async def test_admin_is_denied_reviewer_permissions(permission):
    current_user = SimpleNamespace(id=uuid.uuid4())
    db = AsyncMock(spec=AsyncSession)
    role_results = MagicMock()
    role_results.all.return_value = ["ADMIN"]
    db.scalars.return_value = role_results

    checker = permissions.require_permission(permission)

    with pytest.raises(HTTPException) as error:
        await checker(current_user=current_user, db=db)

    assert error.value.status_code == 403
    db.scalars.assert_awaited_once()


def test_jwt_secret_is_required(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url=DATABASE_URL)

    assert any(
        item["loc"] == ("jwt_secret_key",)
        for item in error.value.errors()
    )


@pytest.mark.parametrize(
    "placeholder",
    [
        "CHANGE_ME",
        "CHANGE_ME_FOR_LOCAL_DEVELOPMENT",
        "PASTE_YOUR_GENERATED_KEY_HERE",
        "secret",
        "YOUR_SECRET_KEY",
    ],
)
def test_jwt_secret_rejects_placeholders(placeholder):
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url=DATABASE_URL,
            jwt_secret_key=placeholder,
        )


def test_jwt_algorithm_and_expiration_defaults_are_preserved():
    settings = Settings(
        _env_file=None,
        database_url=DATABASE_URL,
        jwt_secret_key="a-test-signing-key",
    )

    assert settings.jwt_algorithm == "HS256"
    assert settings.access_token_expire_minutes == 30
