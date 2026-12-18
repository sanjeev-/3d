import boto3
import pytest
from moto import mock_aws

from dolly_core.storage import Store


@pytest.fixture
def store():
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="dolly-test-bucket")
        yield Store(s3, "dolly-test-bucket", "dolly-test")


def write(tmp_path, name, data):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_blobs_are_content_addressed_and_deduplicated(store, tmp_path):
    h1, up1 = store.put_file(write(tmp_path, "a.txt", b"same"))
    h2, up2 = store.put_file(write(tmp_path, "b.txt", b"same"))
    assert h1 == h2 and up1 and not up2
    assert store.blob_key(h1).startswith("dolly-test/blobs/sha256/" + h1[:2] + "/")


def test_upload_tree_and_materialize_subset(store, tmp_path):
    src = tmp_path / "src"
    write(src, "scenes/a/a.blend", b"scene")
    write(src, "settings/l/l.blend", b"set")
    write(src, "scenes/a/copy.blend", b"scene")              # same content as a.blend
    write(src, ".dolly-import.json", b"{}")
    files, uploaded = store.upload_tree(src, skip={".dolly-import.json"})
    assert sorted(files) == ["scenes/a/a.blend", "scenes/a/copy.blend", "settings/l/l.blend"]
    assert uploaded == 2
    out = tmp_path / "out"
    store.materialize(files, out, ["scenes/a/a.blend"])
    assert (out / "scenes/a/a.blend").read_bytes() == b"scene"
    assert not (out / "settings").exists()
