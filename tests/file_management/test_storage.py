from io import BytesIO
import pytest
from backend.core.exceptions import StorageError
from backend.file_management.storage import B2Storage, LocalStorage

def test_local_storage_roundtrip_and_missing_delete(tmp_path):
    storage = LocalStorage(tmp_path)
    storage.upload("client/file.csv", BytesIO(b"a,b\n1,2"), "text/csv")
    assert storage.exists("client/file.csv")
    with storage.download("client/file.csv") as stream:
        assert stream.read() == b"a,b\n1,2"
    storage.delete("client/file.csv")
    storage.delete("client/file.csv")
    assert not storage.exists("client/file.csv")

def test_local_storage_blocks_path_traversal(tmp_path):
    with pytest.raises(StorageError):
        LocalStorage(tmp_path).exists("../outside")

class FakeB2:
    def __init__(self):
        self.data = {}
        self.versions = {}
        self.delete_markers = {}

    def upload_fileobj(self, stream, bucket, key, ExtraArgs):
        self.data[key] = stream.read()
        versions = self.versions.setdefault(key, [])
        versions.append({"Key": key, "VersionId": f"version-{len(versions) + 1}"})

    def get_paginator(self, operation):
        assert operation == "list_object_versions"
        return FakeB2Paginator(self)

    def list_object_versions(self, Bucket, Prefix):
        return {
            "Versions": [
                version
                for key, versions in self.versions.items()
                if key.startswith(Prefix)
                for version in versions
            ],
            "DeleteMarkers": [
                marker
                for key, markers in self.delete_markers.items()
                if key.startswith(Prefix)
                for marker in markers
            ],
        }

    def get_object(self, Bucket, Key): return {"Body": BytesIO(self.data[Key])}
    def head_object(self, Bucket, Key):
        if Key not in self.data:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject")

    def delete_object(self, Bucket, Key, VersionId):
        self.versions[Key] = [
            version for version in self.versions.get(Key, [])
            if version["VersionId"] != VersionId
        ]
        self.delete_markers[Key] = [
            marker for marker in self.delete_markers.get(Key, [])
            if marker["VersionId"] != VersionId
        ]
        if not self.versions[Key] and not self.delete_markers[Key]:
            self.data.pop(Key, None)


class FakeB2Paginator:
    def __init__(self, client):
        self.client = client

    def paginate(self, Bucket, Prefix):
        yield self.client.list_object_versions(Bucket=Bucket, Prefix=Prefix)

def test_b2_adapter_upload_download_exists_delete(monkeypatch):
    from backend.core import config
    monkeypatch.setattr(config.settings, "b2_key_id", "id")
    monkeypatch.setattr(config.settings, "b2_application_key", "key")
    monkeypatch.setattr(config.settings, "b2_bucket_name", "bucket")
    monkeypatch.setattr(config.settings, "b2_endpoint_url", "https://example.invalid")
    client = FakeB2()
    storage = B2Storage(client)
    storage.upload("opaque/key", BytesIO(b"contents"), "text/plain")
    assert storage.exists("opaque/key")
    assert storage.download("opaque/key").read() == b"contents"
    storage.delete("opaque/key")
    assert not storage.exists("opaque/key")


def test_b2_delete_purges_all_versions_and_exact_key_only(monkeypatch):
    from backend.core import config
    monkeypatch.setattr(config.settings, "b2_key_id", "id")
    monkeypatch.setattr(config.settings, "b2_application_key", "key")
    monkeypatch.setattr(config.settings, "b2_bucket_name", "bucket")
    monkeypatch.setattr(config.settings, "b2_endpoint_url", "https://example.invalid")
    client = FakeB2()
    storage = B2Storage(client)
    storage.upload("clients/a/file.csv", BytesIO(b"old"), "text/csv")
    storage.upload("clients/a/file.csv", BytesIO(b"new"), "text/csv")
    storage.upload("clients/a/file.csv.backup", BytesIO(b"keep"), "text/csv")
    client.delete_markers["clients/a/file.csv"] = [
        {"Key": "clients/a/file.csv", "VersionId": "hidden"}
    ]

    storage.delete("clients/a/file.csv")

    assert not storage.exists("clients/a/file.csv")
    assert storage.exists("clients/a/file.csv.backup")
    assert client.versions["clients/a/file.csv"] == []
    assert client.delete_markers["clients/a/file.csv"] == []


def test_b2_default_client_sets_fail_fast_timeouts(monkeypatch):
    import boto3
    from backend.core import config

    monkeypatch.setattr(config.settings, "b2_key_id", "id")
    monkeypatch.setattr(config.settings, "b2_application_key", "key")
    monkeypatch.setattr(config.settings, "b2_bucket_name", "bucket")
    monkeypatch.setattr(config.settings, "b2_endpoint_url", "https://example.invalid")

    captured = {}

    def fake_boto_client(service, **kwargs):
        captured["service"] = service
        captured["kwargs"] = kwargs
        return FakeB2()

    monkeypatch.setattr(boto3, "client", fake_boto_client)

    B2Storage()

    assert captured["service"] == "s3"
    cfg = captured["kwargs"]["config"]
    assert cfg.connect_timeout == 5
    assert cfg.read_timeout == 20
    assert cfg.retries == {"max_attempts": 2, "mode": "standard"}
