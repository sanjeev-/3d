import boto3
import pytest
from moto import mock_aws

from dolly_core.storage import HeadConflict, Store


@pytest.fixture
def store(tmp_path):
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="dolly-test-bucket")
        yield Store(s3, "dolly-test-bucket", "dolly-test")


def write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_blobs_are_content_addressed_and_deduplicated(store, tmp_path):
    h1, up1 = store.put_file(write(tmp_path, "a.txt", b"same"))
    h2, up2 = store.put_file(write(tmp_path, "b.txt", b"same"))
    assert h1 == h2 and up1 and not up2
    assert store.blob_key(h1).startswith("dolly-test/blobs/sha256/" + h1[:2] + "/")


def test_commit_chain_and_materialize(store, tmp_path):
    h, _ = store.put_file(write(tmp_path, "x", b"v1"))
    r1 = store.commit("p", {"scenes/a/a.blend": h}, "import")
    assert (r1.revision, r1.parent) == (1, None)
    h2 = store.put_bytes(b"v2")
    r2 = store.commit("p", {"scenes/a/a.blend": h2}, "edit", expected_parent=1)
    assert (r2.revision, r2.parent) == (2, 1)
    assert store.read_head("p")[0] == 2
    out = tmp_path / "out"
    store.materialize(store.read_revision("p", 1), out)
    assert (out / "scenes/a/a.blend").read_bytes() == b"v1"


def test_stale_parent_is_rejected(store, tmp_path):
    h = store.put_bytes(b"x")
    store.commit("p", {"f": h}, "one")
    with pytest.raises(HeadConflict):
        store.commit("p", {"f": h}, "based on nothing", expected_parent=None)


def test_commit_refuses_missing_blobs(store):
    with pytest.raises(ValueError):
        store.commit("p", {"f": "0" * 64}, "bad")
