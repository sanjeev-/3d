"""Version history of a project file (a character, set, base model or shot): every version is kept (each revision
points at content-addressed blobs in S3, never deleted); the last 10 are listed, and any can be restored, which is
just a new revision, so switching back is always possible."""
from __future__ import annotations

from projects.models import RevisionFile
from projects.revisions import commit, files_at

SHOWN = 10


def versions(project, path: str, limit: int = SHOWN) -> list[dict]:
    """Distinct versions of ``path``, newest first: each with the revision that introduced it."""
    rows = (RevisionFile.objects.filter(revision__project=project, path=path)
            .order_by("revision__number")
            .values("sha256", "revision__number", "revision__created", "revision__author", "revision__message"))
    out, prev = [], None
    for r in rows:                                       # oldest to newest: a version starts where its hash first appears
        if r["sha256"] != prev:
            out.append({"hash": r["sha256"], "revision": r["revision__number"], "created": r["revision__created"],
                        "author": r["revision__author"], "message": r["revision__message"]})
            prev = r["sha256"]
    current = files_at(project).get(path) if project.head_revision else None
    out.reverse()
    for v in out:
        v["current"] = v["hash"] == current
    return out[:limit]


def restore(project, path: str, h: str, user) -> int:
    """Make an earlier version of ``path`` current again (a new revision)."""
    project.refresh_from_db()
    files = files_at(project)
    if path not in files:
        raise ValueError(f"{path} isn't in the project.")
    known = next((v for v in versions(project, path, limit=10_000) if v["hash"] == h), None)
    if known is None:
        raise ValueError("That isn't a version of this file.")
    if files[path] == h:
        return project.head_revision
    rev = commit(project, dict(files, **{path: h}), f"Restore {path} to its version from revision {known['revision']}",
                 getattr(user, "username", None) or "dolly", expected_parent=project.head_revision)
    return rev.number
