"""Shared application settings. Replace defaults with deployment configuration."""
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "Client File Validation API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/client_file_validation"
    storage_backend: str = "local"
    local_storage_path: str = "./.storage"
    max_upload_size_mb: int = 25
    jwt_secret_key: str = "CHANGE_ME_FOR_LOCAL_DEVELOPMENT"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

settings = Settings()
