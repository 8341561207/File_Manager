"""Provider-independent private object storage adapters."""
from __future__ import annotations

import os
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path
from typing import BinaryIO

from backend.core.config import settings
from backend.core.exceptions import StorageError


class ObjectStorage(ABC):
    @abstractmethod
    def upload(self, key: str, content: BinaryIO, content_type: str) -> None: ...

    @abstractmethod
    def download(self, key: str) -> BinaryIO: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...


class LocalStorage(ObjectStorage):
    """Filesystem adapter. Keys are treated as untrusted relative paths."""
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or settings.local_storage_path).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if path == self.root or self.root not in path.parents:
            raise StorageError("Invalid storage key.")
        return path

    def upload(self, key: str, content: BinaryIO, content_type: str = "application/octet-stream") -> None:
        destination = self._path(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as temp:
                temp_name = temp.name
                while chunk := content.read(1024 * 1024):
                    temp.write(chunk)
            os.replace(temp_name, destination)
        except Exception as exc:
            try:
                if 'temp_name' in locals() and os.path.exists(temp_name):
                    os.unlink(temp_name)
            finally:
                raise StorageError("Local object upload failed.") from exc

    def download(self, key: str) -> BinaryIO:
        path = self._path(key)
        try:
            return path.open("rb")
        except FileNotFoundError as exc:
            raise StorageError("Stored object was not found.") from exc
        except OSError as exc:
            raise StorageError("Local object download failed.") from exc

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError("Local object deletion failed.") from exc


class B2Storage(ObjectStorage):
    """Backblaze B2 S3-compatible private bucket adapter."""
    def __init__(self, client=None):
        if not all((settings.b2_key_id, settings.b2_application_key, settings.b2_bucket_name, settings.b2_endpoint_url)):
            raise StorageError("B2 storage settings are incomplete.")
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client(
                "s3",
                endpoint_url=settings.b2_endpoint_url,
                aws_access_key_id=settings.b2_key_id,
                aws_secret_access_key=settings.b2_application_key,
                config=Config(
                    connect_timeout=5,
                    read_timeout=20,
                    retries={"max_attempts": 2, "mode": "standard"},
                ),
            )
        self.client = client
        self.bucket = settings.b2_bucket_name

    def upload(self, key: str, content: BinaryIO, content_type: str = "application/octet-stream") -> None:
        try:
            self.client.upload_fileobj(content, self.bucket, key, ExtraArgs={"ContentType": content_type})
        except Exception as exc:
            raise StorageError("Object storage upload failed.") from exc

    def download(self, key: str) -> BinaryIO:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"]
        except Exception as exc:
            raise StorageError("Stored object is unavailable.") from exc

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404 or exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise StorageError("Object storage availability check failed.") from exc
        except Exception as exc:
            raise StorageError("Object storage availability check failed.") from exc

    def delete(self, key: str) -> None:
        try:
            paginator = self.client.get_paginator("list_object_versions")
            versions = []
            for page in paginator.paginate(Bucket=self.bucket, Prefix=key):
                for collection in ("Versions", "DeleteMarkers"):
                    versions.extend(
                        item
                        for item in page.get(collection, [])
                        if item.get("Key") == key
                    )

            for version in versions:
                delete_kwargs = {"Bucket": self.bucket, "Key": key}
                if version.get("VersionId"):
                    delete_kwargs["VersionId"] = version["VersionId"]
                self.client.delete_object(**delete_kwargs)
        except Exception as exc:
            raise StorageError("Object storage deletion failed.") from exc


def get_storage() -> ObjectStorage:
    """Construct the configured adapter; callers can inject adapters in tests."""
    if settings.storage_backend == "b2":
        return B2Storage()
    if settings.storage_backend == "local":
        return LocalStorage()
    raise StorageError("Unsupported storage backend.")
