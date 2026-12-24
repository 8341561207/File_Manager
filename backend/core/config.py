"""Shared application settings."""
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import model_validator

class Settings(BaseSettings):
    app_name: str = "Client File Validation API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/client_file_validation"
    storage_backend: str = "local"
    local_storage_path: str = "./.storage"
    max_upload_size_mb: int = 25
    b2_key_id: str | None = None
    b2_application_key: str | None = None
    b2_bucket_name: str | None = None
    b2_endpoint_url: str | None = None
    jwt_secret_key: str = "CHANGE_ME_FOR_LOCAL_DEVELOPMENT"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @model_validator(mode="after")
    def validate_storage_configuration(self):
        backend = self.storage_backend.strip().lower()
        if backend not in {"local", "b2"}:
            raise ValueError("STORAGE_BACKEND must be 'local' or 'b2'.")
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

settings = Settings()
