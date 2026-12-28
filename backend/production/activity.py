"""What changed since a moment (VISION.md, "what changed since yesterday"): revisions, approvals, renders, agent
and review work, and script imports, from data Dolly already keeps. Read-only."""
from __future__ import annotations

import datetime as dt

from django.db.models import Q
from django.utils import timezone

from changes.models import ChangesetItem
from jobs.models import Job
from screenplay.models import ScreenplayImport, ScriptFix

from .models import Render, Review, ShotApproval, ShotNote
from .motion_changes import finished_at, review_motion
from .review import name_of

WORK = ("agent.", "review.", "character.", "script.", "shot.")          # jobs that do work for you (not previews or plumbing)
LABEL = {"agent.character": "Agent: character", "agent.setting": "Agent: set", "agent.shot": "Agent: shot",
         "agent.scene": "Agent: scene", "review.render": "Review renders", "review.ai": "AI review",
         "character.from_base": "Create from base", "character.rebase": "Rebase", "script.shots": "Shot breakdown",
         "character.rounds": "Fix rounds", "shot.camera": "Camera from the script"}


def since(p, start: dt.datetime, end: dt.datetime | None = None) -> dict:
    end = end or timezone.now()
    rng = {"gte": start, "lte": end}
    revisions = [{"number": r.number, "message": r.message, "author": r.author, "at": r.created, "files": r.file_count,
                  "by_agent": bool((r.meta or {}).get("job")) or r.author == "dolly"}
                 for r in p.revisions.filter(created__gte=start, created__lte=end).order_by("-number")]
    approvals = []
    for it in ChangesetItem.objects.filter(changeset__project=p, decided_at__gte=start, decided_at__lte=end).select_related("changeset", "decided_by"):
        approvals.append({"kind": "change", "what": (it.summary.splitlines() or [it.path])[0][:200], "target": it.changeset.target,
                          "state": it.state, "by": it.decided_by.username if it.decided_by else None, "at": it.decided_at})
    for r in Review.objects.filter(project=p, approved_at__gte=start, approved_at__lte=end).select_related("approved_by"):
        approvals.append({"kind": "look", "what": f"Approved the look of {r.target}", "target": r.target, "state": "approved",
                          "by": r.approved_by.username if r.approved_by else None, "at": r.approved_at})
    for f in ScriptFix.objects.filter(project=p, approved_at__gte=start, approved_at__lte=end).select_related("approved_by"):
        approvals.append({"kind": "script_fix", "what": f.message or f"{f.before_type} → {f.after_type}: {f.after_text[:80]}",
                          "target": "screenplay", "state": "approved", "by": f.approved_by.username if f.approved_by else None,
                          "at": f.approved_at})
    for a in ShotApproval.objects.filter(project=p, approved_at__gte=start, approved_at__lte=end).select_related("approved_by"):
        approvals.append({"kind": "shot", "what": f"Approved {a.shot}" + (f" (revision {a.revision})" if a.revision else ""),
                          "target": f"scenes/{a.shot}", "state": "withdrawn" if a.withdrawn_at else "approved",
                          "by": a.approved_by.username if a.approved_by else None, "at": a.approved_at})
    for n in ShotNote.objects.filter(project=p, created__gte=start, created__lte=end).select_related("author"):
        approvals.append({"kind": "note", "what": f"Note on {n.shot}: {n.text[:160]}", "target": f"scenes/{n.shot}",
                          "state": "resolved" if n.resolved_at else "open", "by": n.author.username if n.author else None, "at": n.created})
    approvals.sort(key=lambda a: a["at"], reverse=True)
    renders = [{"id": r.id, "shot": r.shot, "quality": r.quality, "at": r.created, "poster": r.outputs.get("poster"),
                "status": "done" if r.outputs.get("mp4") else (r.job.status if r.job else "failed")}
               for r in Render.objects.filter(project=p, created__gte=start, created__lte=end).select_related("job").order_by("-created")]
    work = []
    for j in Job.objects.filter(project=p, finished__gte=start, finished__lte=end).order_by("-finished"):
        if j.type.startswith(WORK):
            work.append({"id": j.id, "type": j.type, "label": LABEL.get(j.type, j.type), "target": j.target, "status": j.status,
                         "at": j.finished, "message": j.last_message, "error": j.error[:300], "cost_usd": str(j.cost_usd or "0"),
                         "waiting": j.status == Job.Status.WAITING_APPROVAL})
    waiting = Job.objects.filter(project=p, status=Job.Status.WAITING_APPROVAL).count()
    imports = [{"id": i.id, "source": i.source, "at": i.created, "summary": i.summary,
                "by": i.created_by.username if i.created_by else None}
               for i in ScreenplayImport.objects.filter(project=p, created__gte=start, created__lte=end).select_related("created_by")]
    reviews = reviews_since(p, start, end)
    return {"since": start, "until": end, "revisions": revisions, "approvals": approvals, "renders": renders,
            "work": work, "imports": imports, "reviews": reviews, "waiting_approval": waiting,
            "counts": {"revisions": len(revisions), "approvals": len(approvals), "renders": len(renders), "work": len(work),
                       "imports": len(imports), "reviews": len(reviews)}}


def reviews_since(p, start: dt.datetime, end: dt.datetime) -> list[dict]:
    """Each review whose renders came back in the window and measured motion: its walk's (and tests') motion check
    against the previous version's review (fixed / still there / new), newest first."""
    qs = (Review.objects.filter(project=p).filter(Q(render_job__finished__gte=start, render_job__finished__lte=end)
                                                  | Q(render_job__isnull=True, created__gte=start, created__lte=end))
          .select_related("render_job", "item").order_by("-created", "-id"))
    out = []
    for r in qs:
        motion = review_motion(r)
        if not motion:
            continue
        out.append({"review": r.id, "target": r.target, "name": name_of(r.target), "at": finished_at(r),
                    "verdict": (r.ai or {}).get("verdict"), "proposal": r.item_id is not None,
                    "proposal_state": r.item.state if r.item_id else None, "motion": motion})
    out.sort(key=lambda x: x["at"], reverse=True)
    return out
