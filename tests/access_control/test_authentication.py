import uuid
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
from backend.core.config import Settings
from backend.database.models.users import User


DATABASE_URL = "postgresql+psycopg://user:password@localhost/test_db"


@pytest.mark.asyncio
async def test_login_awaits_async_user_query(monkeypatch):
    client_id = uuid.uuid4()
    user = SimpleNamespace(
        id=uuid.uuid4(),
        username="reviewer",
        email="reviewer@example.test",
        client_id=client_id,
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
    assert response.user.client_id == client_id


@pytest.mark.asyncio
async def test_login_normalizes_email_before_lookup(monkeypatch):
    user = SimpleNamespace(
        id=uuid.uuid4(),
        username="reviewer",
        email="reviewer@example.test",
        client_id=None,
        password_hash="hashed",
        is_active=True,
    )
    db = AsyncMock(spec=AsyncSession)

    async def find_user(statement):
        compiled = statement.compile()
        assert "lower(trim(users.email))" in str(compiled)
        assert "reviewer@example.test" in compiled.params.values()
        return user

    db.scalar.side_effect = find_user
    monkeypatch.setattr(auth_routes, "verify_password", lambda *_: True)
    monkeypatch.setattr(auth_routes, "create_access_token", lambda _: "token")

    response = await auth_routes.login(
        LoginRequest(email=" REVIEWER@EXAMPLE.TEST ", password="password"),
        db,
    )

    assert response.access_token == "token"
    db.scalar.assert_awaited_once()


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


def test_development_generates_ephemeral_jwt_secret(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    settings = Settings(_env_file=None, database_url=DATABASE_URL, environment="development")
    assert settings.jwt_secret_key

def test_jwt_secret_is_required_outside_development(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url=DATABASE_URL, environment="production",
                 storage_backend="b2", b2_key_id="id", b2_application_key="key",
                 b2_bucket_name="bucket", b2_endpoint_url="https://example.test")

    assert any(
        "JWT_SECRET_KEY" in item["msg"]
        for item in error.value.errors()
    )

def test_neon_postgresql_url_is_normalized_for_psycopg():
    settings = Settings(_env_file=None, database_url="postgresql://user:pass@example.test/db", jwt_secret_key="test-signing-key")
    assert settings.database_url == "postgresql+psycopg://user:pass@example.test/db"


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
