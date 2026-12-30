"""Shared application settings."""
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator, model_validator
import secrets

class Settings(BaseSettings):
    app_name: str = "Client File Validation API"
    environment: str = "development"
    database_url: str
    storage_backend: str = "local"
    local_storage_path: str = "./.storage"
    max_upload_size_mb: int = 25
    b2_key_id: str | None = None
    b2_application_key: str | None = None
    b2_bucket_name: str | None = None
    b2_endpoint_url: str | None = None
    jwt_secret_key: str | None = None
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        placeholders = {
            "change_me",
            "change_me_for_local_development",
            "paste_your_generated_key_here",
            "secret",
            "your-secret-key",
            "your_secret_key",
        }
        if not normalized or normalized.casefold() in placeholders:
            raise ValueError(
                "JWT_SECRET_KEY must be configured with a non-placeholder value."
            )
        return normalized

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value.removeprefix("postgresql://")
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value.removeprefix("postgres://")
        if not value.startswith("postgresql+psycopg://"):
            raise ValueError(
                "DATABASE_URL must use the postgresql+psycopg:// scheme."
            )
        return value

    @model_validator(mode="after")
    def validate_storage_configuration(self):
        backend = self.storage_backend.strip().lower()
        if backend not in {"local", "b2"}:
            raise ValueError("STORAGE_BACKEND must be 'local' or 'b2'.")
        if self.environment.casefold() != "development" and backend != "b2":
            raise ValueError("STORAGE_BACKEND must be 'b2' outside development.")
        self.storage_backend = backend
        if backend == "b2":
            missing = [name for name, value in {
                "B2_KEY_ID": self.b2_key_id,
                "B2_APPLICATION_KEY": self.b2_application_key,
                "B2_BUCKET_NAME": self.b2_bucket_name,
                "B2_ENDPOINT_URL": self.b2_endpoint_url,
            }.items() if not value]
            if missing:
                raise ValueError("B2 storage is selected but required settings are missing: " + ", ".join(missing))
        return self

    @model_validator(mode="after")
    def configure_development_signing_key(self):
        if not self.jwt_secret_key:
            if self.environment.casefold() != "development":
                raise ValueError("JWT_SECRET_KEY must be configured outside development.")
            self.jwt_secret_key = secrets.token_urlsafe(48)
        return self

settings = Settings()
