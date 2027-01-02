"""What changed since a moment (VISION.md, "what changed since yesterday"): revisions, approvals, renders, agent
and review work, script imports, dialogue recorded and continuity issues new or gone, from data Dolly already keeps.
Read-only."""
from __future__ import annotations

import datetime as dt

from django.db.models import Q
from django.utils import timezone
from dolly_core.config import store_from_env

from changes.models import ChangesetItem
from jobs.models import Job
from screenplay.models import ScreenplayImport, ScriptFix
from screenplay.services import current_import

from .models import Render, Review, Shot, ShotApproval, ShotNote
from .motion_changes import finished_at, review_motion
from .review import name_of, rounds_brief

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
    approvals += shot_lists_approved(p, start, end)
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
            if j.type == "character.rounds":
                work[-1]["rounds"] = rounds_brief(j)
    waiting = Job.objects.filter(project=p, status=Job.Status.WAITING_APPROVAL).count()
    imports = [{"id": i.id, "source": i.source, "at": i.created, "summary": i.summary,
                "by": i.created_by.username if i.created_by else None, "scenes": scene_changes(p, i)}
               for i in ScreenplayImport.objects.filter(project=p, created__gte=start, created__lte=end).select_related("created_by")]
    reviews = reviews_since(p, start, end)
    from .dialogue import dialogue_since
    dialogue = dialogue_since(p, start, end)
    from .continuity import since as continuity_since
    continuity = continuity_since(p, store_from_env(), start, end)
    from .motion_since import since as motion_since
    motion = motion_since(p, store_from_env(), start, end)
    return {"since": start, "until": end, "revisions": revisions, "approvals": approvals, "renders": renders,
            "work": work, "imports": imports, "reviews": reviews, "dialogue": dialogue, "continuity": continuity, "motion": motion,
            "waiting_approval": waiting,
            "counts": {"revisions": len(revisions), "approvals": len(approvals), "renders": len(renders), "work": len(work),
                       "imports": len(imports), "reviews": len(reviews), "dialogue": sum(d["takes"] for d in dialogue),
                       "continuity": continuity["new"] + continuity["gone"], "motion": motion["new"] + motion["gone"]}}


def shot_lists_approved(p, start: dt.datetime, end: dt.datetime) -> list[dict]:
    """Each approval of a scene's shot list (one decision, however many shots it approved), with who made it."""
    imp = current_import(p)
    order = {str(s.dolly_id): s.order for s in imp.scenes.all()} if imp else {}
    groups: dict[tuple, list[str]] = {}
    for sh in (Shot.objects.filter(project=p, approved_at__gte=start, approved_at__lte=end)
               .select_related("approved_by").order_by("order")):
        groups.setdefault((str(sh.scene_id), sh.approved_at, sh.approved_by.username if sh.approved_by_id else None), []).append(sh.slug)
    out = []
    for (sid, at, by), slugs in groups.items():
        where = f"scene {order[sid] + 1}" if sid in order else "a scene"
        out.append({"kind": "shot_list", "what": f"Approved the shot list of {where}: {', '.join(slugs)}",
                    "target": f"scenes/script/{sid}", "state": "approved", "by": by, "at": at})
    return out


def scene_changes(p, imp) -> list[dict]:
    """The scenes an import added, changed or removed (unchanged and first imports left out), in script order, each
    changed scene with the shots whose lines it touched (their saved text no longer matches this import's)."""
    from dolly_core.shots import range_hash
    from .shots import elements_of
    out = []
    shots: dict[str, list] = {}
    for sh in Shot.objects.filter(project=p).order_by("order"):
        shots.setdefault(str(sh.scene_id), []).append(sh)
    for sc in imp.scenes.exclude(change__in=["unchanged", "first"]).prefetch_related("elements").order_by("order"):
        touched = []
        if sc.change == "changed":
            els = elements_of(sc)
            touched = [sh.slug for sh in shots.get(str(sc.dolly_id), [])
                       if sh.end >= len(els) or range_hash(els, sh.start, sh.end) != sh.text_hash]
        out.append({"id": str(sc.dolly_id), "change": sc.change, "order": sc.order, "heading": sc.heading,
                    "moved": sc.previous_order is not None and sc.previous_order != sc.order, "shots": touched})
    for r in imp.removed.order_by("previous_order"):
        out.append({"id": str(r.dolly_id), "change": "removed", "order": r.previous_order, "heading": r.heading,
                    "moved": False, "shots": [sh.slug for sh in shots.get(str(r.dolly_id), [])]})
    return out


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
