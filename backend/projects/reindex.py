"""Rebuild the Postgres index from S3."""
from __future__ import annotations

import datetime as dt

from django.db import transaction

from accounts.models import Org
from .models import Project, Revision, RevisionFile


def reindex(store, log=print, project_ids=None) -> dict:
    stats = {"projects": 0, "revisions": 0, "files": 0}
    for pid in project_ids or store.list_projects():
        head, _ = store.read_head(pid)
        if head is None:
            log(f"skip {pid}: no head")
            continue
        info = store.read_info(pid)
        org_slug = info.get("org", "personal")
        org, _ = Org.objects.get_or_create(slug=org_slug, defaults={"name": org_slug.replace("-", " ").title()})
        with transaction.atomic():
            proj, _ = Project.objects.update_or_create(
                slug=pid, defaults={"org": org, "title": info.get("title", pid), "head_revision": head})
            have = set(proj.revisions.values_list("number", flat=True))
            for n in range(1, head + 1):
                if n in have:
                    continue                                  # revisions are immutable once written
                rev = store.read_revision(pid, n)
                r = Revision.objects.create(
                    project=proj, number=n, parent=rev.parent, message=rev.message, author=rev.author,
                    created=dt.datetime.fromtimestamp(rev.created, tz=dt.timezone.utc),
                    file_count=len(rev.files), meta=rev.meta)
                RevisionFile.objects.bulk_create([
                    RevisionFile(revision=r, path=p, sha256=h, area=p.split("/", 1)[0] if "/" in p else "")
                    for p, h in rev.files.items()])
                stats["revisions"] += 1
                stats["files"] += len(rev.files)
        stats["projects"] += 1
        log(f"{pid}: org={org_slug} head={head}")
    return stats
