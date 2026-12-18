"""Recording revisions. Postgres is the source of truth for which blob each project path points to."""
from __future__ import annotations

from typing import Dict, Optional

from django.db import transaction

from .models import Project, Revision, RevisionFile


class HeadConflict(Exception):
    """The project's head moved since the caller read it."""


def area_of(path: str) -> str:
    return path.split("/", 1)[0] if "/" in path else ""


def files_at(project: Project, number: Optional[int] = None) -> Dict[str, str]:
    rev = project.revisions.get(number=number or project.head_revision)
    return dict(rev.files.values_list("path", "sha256"))


@transaction.atomic
def commit(project: Project, files: Dict[str, str], message: str, author: str,
           expected_parent: Optional[int], meta: Optional[dict] = None, store=None) -> Revision:
    """Write the next revision with the complete ``{path: hash}`` file list and move the project's head to it.

    The project row is locked, so concurrent commits serialize; one based on a stale head raises HeadConflict.
    If ``store`` is given, every blob must already be in S3.
    """
    locked = Project.objects.select_for_update().get(pk=project.pk)
    if locked.head_revision != expected_parent:
        raise HeadConflict(f"{project.slug}: head is {locked.head_revision}, expected {expected_parent}")
    if store is not None:
        known = set(RevisionFile.objects.filter(sha256__in=set(files.values())).values_list("sha256", flat=True))
        missing = [h for h in set(files.values()) - known if not store.has_blob(h)]
        if missing:
            raise ValueError(f"{len(missing)} blob(s) not in S3 yet, e.g. {missing[0]}")
    n = (locked.head_revision or 0) + 1
    rev = Revision.objects.create(project=locked, number=n, parent=locked.head_revision, message=message,
                                  author=author, file_count=len(files), meta=meta or {})
    RevisionFile.objects.bulk_create(
        [RevisionFile(revision=rev, path=p, sha256=h, area=area_of(p)) for p, h in sorted(files.items())])
    locked.head_revision = n
    locked.save(update_fields=["head_revision"])
    project.head_revision = n
    return rev
