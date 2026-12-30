from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from jobs.models import Job
from projects.revisions import HeadConflict, commit, files_at
from .models import Changeset, ChangesetItem


def from_proposal(job: Job, data: dict) -> Changeset:
    """A worker's ``proposal`` event -> a changeset (idempotent per job)."""
    cs, created = Changeset.objects.get_or_create(
        job=job, defaults={"project": job.project, "target": job.target, "summary": data.get("summary", ""),
                           "base_revision": (job.params or {}).get("base_revision")})
    rounds = job.type == "character.rounds"                 # fix rounds: every round's proposal joins the changeset
    if created or rounds:
        new = [ChangesetItem.objects.create(changeset=cs, path=it["path"], old_hash=it["old"], new_hash=it["new"],
                                            summary=it.get("summary", ""), steps=it.get("steps", []),
                                            preview_before=it.get("preview_before", ""),
                                            preview_after=it.get("preview_after", ""), checks=it.get("checks") or {})
               for it in data.get("items", [])]
        if rounds and not created and cs.status != Changeset.Status.OPEN:
            cs.status = Changeset.Status.OPEN
            cs.save(update_fields=["status"])
        from production.review import on_round_proposal, start_proposal_review
        if rounds:
            on_round_proposal(job, new, data)
        for item in new:
            start_motion(item, job)
            start_proposal_review(item, job)
    return cs


def start_motion(item: ChangesetItem, by_job: Job | None = None):
    """Before/after videos for a proposed .blend, so motion (a walk, a shot) is judged moving. Files with nothing
    animated come back with no videos."""
    if not item.path.endswith(".blend") or (by_job and by_job.type == "change.motion"):
        return None
    from jobs.services import start_job
    try:
        j = start_job(item.changeset.project, "change.motion", user=by_job.created_by if by_job else None,
                      target=item.path, params={"item": item.id})
    except ValueError:
        return None
    item.motion_job = j
    item.save(update_fields=["motion_job"])
    return j


def on_motion_done(job: Job, data: dict):
    ChangesetItem.objects.filter(pk=(job.params or {}).get("item")).update(
        motion_before=data.get("before") or "", motion_after=data.get("after") or "", motion_tests=data.get("tests") or {})


def _close_if_done(cs: Changeset):
    if not cs.items.filter(state=ChangesetItem.State.PENDING).exists():
        cs.status = Changeset.Status.CLOSED
        cs.save(update_fields=["status"])
        if cs.job and cs.job.status == Job.Status.WAITING_APPROVAL:
            cs.job.status = Job.Status.DONE
            cs.job.save(update_fields=["status", "updated"])


def _refresh_preview(project, target: str, path: str, user):
    """An approved character/set .blend gets a fresh preview, and a shot its sheet and Draft, so pages never show the
    old version."""
    if not path.endswith(".blend") or not target.startswith(("characters/", "settings/", "scenes/", "style/base/")):
        return
    from jobs.services import start_job
    kind = "derive.scene" if target.startswith("scenes/") else "derive.preview"   # a shot gets its sheet and Draft again
    transaction.on_commit(lambda: _start_quietly(start_job, project, target, user, kind))


def _start_quietly(start_job, project, target, user, kind="derive.preview"):
    try:
        start_job(project, kind, user=user, target=target)
    except ValueError:
        pass                                   # e.g. the file was removed since; the page offers "Render preview"


@transaction.atomic
def decide(item: ChangesetItem, approve: bool, user=None, store=None) -> ChangesetItem:
    item = ChangesetItem.objects.select_for_update().get(pk=item.pk)   # lock just the item (no outer joins)
    if item.state != ChangesetItem.State.PENDING:
        return item
    cs, project = item.changeset, item.changeset.project
    if approve:
        project.refresh_from_db()
        current = files_at(project)
        if current.get(item.path, "") != item.old_hash:          # "" = a new file (it must still not exist)
            item.state = ChangesetItem.State.CONFLICT              # someone changed the file since the job started
        else:
            new_files = dict(current, **{item.path: item.new_hash})
            rebase_to = (cs.job.params or {}).get("rebase_to") if cs.job else None
            spec_path = cs.target + "/character.json"
            if rebase_to and store is not None and spec_path in current:     # a rebase: record the new base version
                import json
                spec = json.loads(store.get_bytes(current[spec_path]))
                spec.setdefault("base", {}).update(hash=rebase_to, revision=project.head_revision)
                new_files[spec_path] = store.put_bytes((json.dumps(spec, indent=2) + "\n").encode())
            who = getattr(user, "username", None) or "dolly"
            try:
                rev = commit(project, new_files, f"Approve: {item.summary.splitlines()[0][:120] if item.summary else item.path}",
                             who, expected_parent=project.head_revision, store=store,
                             meta={"changeset": cs.id, "item": item.id, "job": cs.job_id})
            except HeadConflict:
                item.state = ChangesetItem.State.CONFLICT
            else:
                item.state, item.applied_revision = ChangesetItem.State.APPROVED, rev.number
                _refresh_preview(project, cs.target, item.path, user)
                if cs.job and cs.job.type == "character.rounds":   # fix rounds: the others were made from the same file
                    cs.items.filter(state=ChangesetItem.State.PENDING, path=item.path).exclude(pk=item.pk).update(
                        state=ChangesetItem.State.CONFLICT, decided_at=timezone.now())
    else:
        item.state = ChangesetItem.State.REJECTED
    item.decided_by, item.decided_at = user, timezone.now()
    item.save()
    _close_if_done(cs)
    return item
