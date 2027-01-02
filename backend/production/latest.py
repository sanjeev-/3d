"""Approved and Latest versions of a base model or a character (the owner's request, 2026-12-23).

Approved is the file in the project's current revision: what the filmmaker approved. Latest is the newest pending
proposal for that file, with its review. The refresh proposes Dolly's upgrades (dolly_core.upgrades) that a file
doesn't have yet, so new work arrives as a Latest version to review. Nothing is applied without approval.
"""
from __future__ import annotations

from changes.models import ChangesetItem
from dolly_core.config import store_from_env
from jobs.models import Job
from projects.revisions import files_at

from .models import Review
from .review import blend_of

REFRESH_TARGETS = ("style/base/",)          # base models first (VISION.md); characters can join later


def _review_of(target: str, project, blend_hash: str, item=None):
    qs = Review.objects.filter(project=project, target=target, blend_hash=blend_hash)
    if item is not None:
        qs = qs.filter(item=item)
    return qs.order_by("-created", "-id").first()


def _brief(r: Review | None):
    if r is None:
        return None
    ai = r.ai or {}
    return {"id": r.id, "created": r.created, "verdict": ai.get("verdict"), "summary": ai.get("summary", ""),
            "scores": ai.get("scores") or {}, "done": bool(ai.get("verdict"))}


def _look_hash(project, files: dict, target: str) -> str | None:
    """The hash recorded when the filmmaker approved the look (style.json approved_bases / character.json)."""
    import json
    if target.startswith("style/base/"):
        path, key = "style/style.json", target.rsplit("/", 1)[1]
    else:
        path, key = f"characters/{target.split('/', 1)[1]}/character.json", None
    if path not in files:
        return None
    try:
        data = json.loads(store_from_env().get_bytes(files[path]))
    except Exception:                          # the store unreachable: say nothing rather than fail the page
        return None
    entry = (data.get("approved_bases") or {}).get(key) if key else data.get("approved_look")
    return (entry or {}).get("hash")


def approve_latest(project, target: str, item_id: int, user, store=None):
    """Make the Latest version the Approved one: apply its change, then record its look as approved if its review is
    done. Returns the item (its state says whether it applied, or conflicted)."""
    from changes.services import decide
    from .review import approve
    item = ChangesetItem.objects.get(pk=item_id, changeset__project=project, path=blend_of(target))
    item = decide(item, True, user=user, store=store or store_from_env())
    if item.state == ChangesetItem.State.APPROVED:
        r = _review_of(target, project, item.new_hash, item)
        if r is not None and (r.ai or {}).get("verdict"):
            approve(r, user)
    return item


def versions(project, target: str) -> dict:
    """{"approved": {...} | None, "latest": {...} | None, "pending": n}: the file now, and the version waiting for you.

    "latest" is the best-reviewed proposal that still applies to the file now (highest lowest score, then highest mean;
    the newest breaks ties), so a run of fix rounds shows its best round, not its last. With no reviewed proposal it's
    the newest one that applies. "picked" says which: "best", "newest". Proposals made from an older file can't be
    applied, so they're never offered; "out_of_date" counts them."""
    path = blend_of(target)
    project.refresh_from_db(fields=["head_revision"])
    files = files_at(project) if project.head_revision else {}
    current = files.get(path)
    approved = None
    if current:
        rev = (project.revisions.filter(files__path=path, files__sha256=current).order_by("number").first())
        approved = {"blend_hash": current, "revision": rev.number if rev else None,
                    "since": rev.created if rev else None, "review": _brief(_review_of(target, project, current)),
                    "look_approved": _look_hash(project, files, target) == current}
    items = list(ChangesetItem.objects.filter(changeset__project=project, path=path, state=ChangesetItem.State.PENDING)
                 .select_related("changeset", "changeset__job").order_by("-id"))
    latest = None
    applies = [i for i in items if not current or i.old_hash == current]   # made from an older file: can't apply
    if applies:
        reviewed = [(i, _review_of(target, project, i.new_hash, i)) for i in applies]
        reviewed = [(i, r) for i, r in reviewed if r and (r.ai or {}).get("scores")]
        rank = lambda ir: (min(ir[1].ai["scores"].values()), sum(ir[1].ai["scores"].values()) / len(ir[1].ai["scores"]), ir[0].id)
        it = max(reviewed, key=rank)[0] if reviewed else applies[0]
        picked = "best" if reviewed else "newest"
        job = it.changeset.job
        up = (job.params or {}).get("upgrade") if job else None
        latest = {"item": it.id, "changeset": it.changeset_id, "created": it.changeset.created, "blend_hash": it.new_hash,
                  "summary": it.summary or it.changeset.summary, "upgrade": up, "stale": bool(current) and it.old_hash != current,
                  "preview_after": it.preview_after, "motion_after": it.motion_after, "motion_tests": it.motion_tests,
                  "review": _brief(_review_of(target, project, it.new_hash, it)), "picked": picked}
    return {"approved": approved, "latest": latest, "pending": len(applies), "out_of_date": len(items) - len(applies)}


def _already(project, target: str, upgrade) -> bool:
    """This upgrade version was proposed for the target before: running, waiting, approved or rejected. A failed job
    doesn't count, so it's tried again, nor does a proposal that couldn't apply because the file changed under it
    (another upgrade approved first): it's proposed again on the new version."""
    for j in Job.objects.filter(project=project, target=target, type=upgrade.job_type,
                                params__upgrade=upgrade.id, params__version=upgrade.version):
        if j.status == Job.Status.FAILED:
            continue
        states = set(ChangesetItem.objects.filter(changeset__job=j, path=blend_of(target)).values_list("state", flat=True))
        if states and states <= {ChangesetItem.State.CONFLICT}:
            continue
        return True
    return False


def _waiting(project, target: str) -> bool:
    """An upgrade for the target is running or waiting for approval: the next one waits for it, so each builds on the
    version before it instead of two proposals racing for the same file."""
    from dolly_core.upgrades import UPGRADES
    jobs = Job.objects.filter(project=project, target=target, type__in={u.job_type for u in UPGRADES},
                              params__upgrade__isnull=False)
    if jobs.filter(status__in=[Job.Status.QUEUED, Job.Status.RUNNING]).exists():
        return True
    return ChangesetItem.objects.filter(changeset__job__in=jobs, path=blend_of(target),
                                        state=ChangesetItem.State.PENDING).exists()


def refresh(project, user=None, targets=None, spawn=None) -> list[dict]:
    """Propose every upgrade each base model doesn't have yet. Returns what was started or skipped, and why."""
    from dolly_core.upgrades import UPGRADES
    from jobs.budget import month
    from jobs.services import start_job
    files = files_at(project) if project.head_revision else {}
    if targets is None:
        targets = sorted({p[:-len(".blend")] for p in files
                          if p.startswith(REFRESH_TARGETS) and p.endswith(".blend") and p.count("/") == 2})
    out = []
    over = month(project)["over"]
    for target in targets:
        for u in UPGRADES:
            row = {"target": target, "upgrade": u.id, "version": u.version}
            if blend_of(target) not in files:
                out.append(dict(row, started=False, reason="no file"))
            elif _already(project, target, u):
                out.append(dict(row, started=False, reason="already proposed"))
            elif _waiting(project, target):
                out.append(dict(row, started=False, reason="another upgrade is waiting for approval"))
            elif over:
                out.append(dict(row, started=False, reason="over this month's budget"))
            else:
                kw = {"spawn": spawn} if spawn else {}
                j = start_job(project, u.job_type, user=user, target=target,
                              params={"upgrade": u.id, "version": u.version, "title": u.title}, **kw)
                out.append(dict(row, started=j.status != Job.Status.FAILED, job=j.id, reason=j.error))
    return out
