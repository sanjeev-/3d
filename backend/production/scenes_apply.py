"""Committing your own Scene-workspace edits once the Apply job has written them (no approval step: they're yours)."""
from __future__ import annotations

from projects.revisions import HeadConflict, commit, files_at


def commit_applied(job, data: dict) -> None:
    """Record the new .blend as a revision, but only if the file is still the one the edits were made against."""
    if not data.get("applied"):
        _fail(job, data.get("error") or "the edits weren't applied")
        return
    project = job.project
    project.refresh_from_db()
    files = files_at(project)
    path, old, new = data["path"], data["old"], data["new"]
    if files.get(path) != old:
        _fail(job, "The scene changed in the project while these edits were applied (saved from Blender?). Reopen it and redo them.")
        data["committed"] = False
        return
    who = job.created_by.username if job.created_by else "dolly"
    try:
        rev = commit(project, dict(files, **{path: new}), f"Scene edits: {data.get('edits', 0)} change(s) to {path}", who,
                     expected_parent=project.head_revision, meta={"job": job.id, "edits": job.params.get("edits", [])})
    except HeadConflict:
        _fail(job, "Someone else changed the project at the same moment; apply again.")
        data["committed"] = False
        return
    data["committed"], data["revision"] = True, rev.number


def _fail(job, why: str):
    from jobs.models import Job
    job.status, job.error = Job.Status.FAILED, why
