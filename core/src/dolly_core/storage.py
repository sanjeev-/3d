"""Dolly's source of truth in S3: content-addressed blobs, revision manifests and a per-project head pointer.

Layout under the environment prefix (e.g. ``dolly-dev/``)::

    blobs/sha256/<aa>/<hash>                 immutable file contents
    projects/<project>/revisions/<n>.json    manifest: {"revision", "parent", "message", "files": {path: hash}, ...}
    projects/<project>/head.json             {"revision": n}, replaced only with a conditional write

Postgres (later) is an index of this; nothing here depends on it.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Optional

import botocore.exceptions


class HeadConflict(Exception):
    """Someone else moved the head since we read it."""


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


@dataclass
class Revision:
    project: str
    revision: int
    parent: Optional[int]
    message: str
    files: Dict[str, str]                       # project-relative posix path -> sha256
    created: float = field(default_factory=time.time)
    author: str = "dolly"
    meta: dict = field(default_factory=dict)

    def to_json(self) -> bytes:
        return json.dumps(self.__dict__, indent=1, sort_keys=True).encode()


class Store:
    def __init__(self, s3, bucket: str, prefix: str):
        if prefix and not prefix.endswith("/"):
            prefix += "/"
        self.s3, self.bucket, self.prefix = s3, bucket, prefix

    # ---------- blobs ----------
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

    def get_file(self, h: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.s3.download_file(self.bucket, self.blob_key(h), str(dest))

    # ---------- projects ----------
    def _proj(self, project: str) -> str:
        return f"{self.prefix}projects/{project}/"

    def list_projects(self) -> list[str]:
        pages = self.s3.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=f"{self.prefix}projects/", Delimiter="/")
        return sorted(cp["Prefix"].rstrip("/").rsplit("/", 1)[-1] for page in pages for cp in page.get("CommonPrefixes", []))

    def read_info(self, project: str) -> dict:
        """Project-level facts that must survive a lost database: owning org, title. {} if never written."""
        try:
            r = self.s3.get_object(Bucket=self.bucket, Key=self._proj(project) + "info.json")
        except botocore.exceptions.ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                return {}
            raise
        return json.loads(r["Body"].read())

    def write_info(self, project: str, info: dict) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=self._proj(project) + "info.json",
                           Body=json.dumps(info, indent=1, sort_keys=True).encode())

    # ---------- revisions ----------

    def read_head(self, project: str) -> tuple[Optional[int], Optional[str]]:
        """(revision, etag) of the project's head, or (None, None) for a new project."""
        try:
            r = self.s3.get_object(Bucket=self.bucket, Key=self._proj(project) + "head.json")
        except botocore.exceptions.ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                return None, None
            raise
        return json.loads(r["Body"].read())["revision"], r["ETag"]

    def read_revision(self, project: str, n: int) -> Revision:
        r = self.s3.get_object(Bucket=self.bucket, Key=f"{self._proj(project)}revisions/{n}.json")
        return Revision(**json.loads(r["Body"].read()))

    def commit(self, project: str, files: Dict[str, str], message: str, author: str = "dolly",
               expected_parent: Optional[int] = None, meta: Optional[dict] = None) -> Revision:
        """Write a new revision and move head to it, failing if head moved since ``expected_parent``.

        The manifest is written create-only (If-None-Match) and head is replaced with If-Match on the ETag we read, so
        two concurrent writers can't both win.
        """
        head, etag = self.read_head(project)
        if head != expected_parent:
            raise HeadConflict(f"{project}: head is {head}, expected {expected_parent}")
        missing = [h for h in set(files.values()) if not self.has_blob(h)]
        if missing:
            raise ValueError(f"{len(missing)} blob(s) not uploaded yet, e.g. {missing[0]}")
        n = (head or 0) + 1
        rev = Revision(project, n, head, message, dict(sorted(files.items())), author=author, meta=meta or {})
        try:
            self.s3.put_object(Bucket=self.bucket, Key=f"{self._proj(project)}revisions/{n}.json",
                               Body=rev.to_json(), IfNoneMatch="*")
            body = json.dumps({"revision": n}).encode()
            if etag is None:
                self.s3.put_object(Bucket=self.bucket, Key=self._proj(project) + "head.json", Body=body, IfNoneMatch="*")
            else:
                self.s3.put_object(Bucket=self.bucket, Key=self._proj(project) + "head.json", Body=body, IfMatch=etag)
        except botocore.exceptions.ClientError as e:
            if e.response["Error"]["Code"] in ("PreconditionFailed", "ConditionalRequestConflict", "412"):
                raise HeadConflict(f"{project}: lost the race to revision {n}") from e
            raise
        return rev

    def materialize(self, rev: Revision, dest: Path, paths: Optional[Iterable[str]] = None) -> None:
        """Download a revision's files (or a subset) into ``dest`` at their project paths."""
        for p in (paths if paths is not None else rev.files):
            self.get_file(rev.files[p], dest / p)
