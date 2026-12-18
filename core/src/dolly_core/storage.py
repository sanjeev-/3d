"""Content-addressed blob storage in S3.

S3 holds file contents only, keyed by SHA-256 under the environment prefix (e.g. ``dolly-dev/``)::

    blobs/sha256/<aa>/<hash>

Everything else (projects, revisions and which blob each path points to, jobs) lives in Postgres. Workers are given a
``{path: hash}`` mapping for their inputs and return one for their outputs.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict, Iterable, Optional

import botocore.exceptions


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


class Store:
    def __init__(self, s3, bucket: str, prefix: str):
        if prefix and not prefix.endswith("/"):
            prefix += "/"
        self.s3, self.bucket, self.prefix = s3, bucket, prefix

    def blob_key(self, h: str) -> str:
        return f"{self.prefix}blobs/sha256/{h[:2]}/{h}"

    def has_blob(self, h: str) -> bool:
        try:
            self.s3.head_object(Bucket=self.bucket, Key=self.blob_key(h))
            return True
        except botocore.exceptions.ClientError as e:
            if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def put_file(self, path: Path) -> tuple[str, bool]:
        """Upload a file as a blob unless it's already there. Returns (hash, uploaded)."""
        h = sha256_file(path)
        if self.has_blob(h):
            return h, False
        self.s3.upload_file(str(path), self.bucket, self.blob_key(h))
        return h, True

    def put_bytes(self, data: bytes) -> str:
        h = hashlib.sha256(data).hexdigest()
        if not self.has_blob(h):
            self.s3.put_object(Bucket=self.bucket, Key=self.blob_key(h), Body=data)
        return h

    def get_bytes(self, h: str) -> bytes:
        return self.s3.get_object(Bucket=self.bucket, Key=self.blob_key(h))["Body"].read()

    def presigned_url(self, h: str, seconds: int = 600, filename: Optional[str] = None, content_type: Optional[str] = None) -> str:
        params = {"Bucket": self.bucket, "Key": self.blob_key(h)}
        if filename:
            params["ResponseContentDisposition"] = f'inline; filename="{filename}"'
        if content_type:                                     # blobs are stored untyped; video/audio players need it
            params["ResponseContentType"] = content_type
        return self.s3.generate_presigned_url("get_object", Params=params, ExpiresIn=seconds)

    def presigned_put(self, h: str, seconds: int = 3600) -> str:
        """A URL the Mac helper can PUT a file's bytes to (no AWS keys on the Mac). The key is the file's own hash, so
        a wrong upload can't land under someone else's content: Django checks it before committing."""
        return self.s3.generate_presigned_url("put_object", ExpiresIn=seconds, Params={
            "Bucket": self.bucket, "Key": self.blob_key(h), "ContentType": "application/octet-stream"})

    def get_file(self, h: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.s3.download_file(self.bucket, self.blob_key(h), str(dest))

    def upload_tree(self, root: Path, skip: Iterable[str] = ()) -> tuple[Dict[str, str], int]:
        """Upload every file under ``root``. Returns ({relative posix path: hash}, number newly uploaded)."""
        skip = set(skip)
        files, uploaded = {}, 0
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.name in skip:
                continue
            h, up = self.put_file(p)
            files[p.relative_to(root).as_posix()] = h
            uploaded += up
        return files, uploaded

    def materialize(self, files: Dict[str, str], dest: Path, paths: Optional[Iterable[str]] = None) -> None:
        """Download ``{path: hash}`` files (or a subset of the paths) into ``dest``."""
        for p in (paths if paths is not None else files):
            self.get_file(files[p], dest / p)
