"""Platform event-loop configuration for async database tests."""

import asyncio
import sys
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.exc import ArgumentError
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class IntegrationTestSettings(BaseSettings):
    database_url: str
    test_database_url: str

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("test_database_url")
    @classmethod
    def validate_test_database_url(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value.removeprefix("postgresql://")
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value.removeprefix("postgres://")
        if not value.startswith("postgresql+psycopg://"):
            raise ValueError(
                "TEST_DATABASE_URL must use the postgresql+psycopg:// scheme."
            )
        return value


def _database_identity(database_url: str) -> tuple[str, int, str]:
    try:
        url: URL = make_url(database_url)
    except (ArgumentError, ValueError, TypeError):
        pytest.fail(
            "Could not validate the configured database target. "
            "Check DATABASE_URL and TEST_DATABASE_URL.",
            pytrace=False,
        )

    if not url.host or not url.database:
        pytest.fail(
            "Database URLs must include a hostname and database name "
            "to verify test database isolation.",
            pytrace=False,
        )

    port = url.port if url.port is not None else 5432
    return url.host.rstrip(".").casefold(), port, url.database


@pytest.fixture
async def test_engine() -> AsyncIterator[AsyncEngine]:
    try:
        settings = IntegrationTestSettings()
        test_database_url = settings.test_database_url
    except ValidationError as error:
        invalid_fields = {
            entry["loc"][0]
            for entry in error.errors(include_input=False)
            if entry.get("loc")
        }
        if {"database_url", "test_database_url"} <= invalid_fields:
            pytest.skip("Set TEST_DATABASE_URL to a separate database migrated through 20261224_0004.")
        if "test_database_url" in invalid_fields:
            pytest.skip("Set TEST_DATABASE_URL to a separate database migrated through 20261224_0004.")
        if "database_url" in invalid_fields:
            pytest.fail(
                "DATABASE_URL is required to verify that TEST_DATABASE_URL "
                "targets a separate database. It is never used as the test "
                "engine URL.",
                pytrace=False,
            )
        pytest.fail(
            "TEST_DATABASE_URL is required and must use the "
            "postgresql+psycopg:// scheme.",
            pytrace=False,
        )

    if (
        _database_identity(test_database_url)
        == _database_identity(settings.database_url)
    ):
        pytest.fail(
            "TEST_DATABASE_URL targets the same hostname, port, and database "
            "as DATABASE_URL. Configure a dedicated disposable test database "
            "or Neon branch.",
            pytrace=False,
        )

    engine = create_async_engine(test_database_url, pool_pre_ping=True)
    try:
        try:
            async with engine.connect() as connection:
                revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
        except Exception:
            pytest.fail("The isolated TEST_DATABASE_URL database must be migrated through revision 20261224_0004.", pytrace=False)
        if revision != "20261224_0004":
            pytest.fail("The isolated TEST_DATABASE_URL database must be migrated through revision 20261224_0004.", pytrace=False)
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db(test_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with test_engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            try:
                await session.close()
            finally:
                if transaction.is_active:
                    await transaction.rollback()
