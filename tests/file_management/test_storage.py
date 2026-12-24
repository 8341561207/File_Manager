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
    def __init__(self): self.data = {}
    def upload_fileobj(self, stream, bucket, key, ExtraArgs): self.data[key] = stream.read()
    def get_object(self, Bucket, Key): return {"Body": BytesIO(self.data[Key])}
    def head_object(self, Bucket, Key):
        if Key not in self.data:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject")
    def delete_object(self, Bucket, Key): self.data.pop(Key, None)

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
