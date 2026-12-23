"""Fix-round campaigns: run after run until every score reaches the target (the owner's request, 2026-12-23).

A campaign is a fix-rounds job with ``params.campaign`` ({"target": 8, "max_runs": n}). When a run stops short of
the target (its rounds stopped improving, or ran out), the next run starts from the best version found so far, which
is still only a proposal. Each run's agent works by scripts or by computer use (a live Blender on a virtual screen):
after a scripts run the next one tries computer use, and from then on each run uses whichever mode has gained more
per round. It ends at the target, at max_runs, when the month's budget is spent, at a run's own spending caps, or
after two failed runs in a row. Nothing is applied: every round is a proposal for the filmmaker.
"""
from __future__ import annotations

import logging

from jobs.models import Job

from .models import Review

log = logging.getLogger(__name__)
CONTINUE_ON = ("no_improvement", "rounds", "no_change", "no_issues")
MODES = ("scripts", "computer_use")


def _rank(ai: dict | None) -> tuple:
    from dolly_core.rounds import rank
    return rank(ai or {}, None)


def _best(job: Job, start: Review | None) -> Review | None:
    """The best-ranked review among the run's rounds and the review it started from."""
    rows = list(Review.objects.filter(item__changeset__job=job).order_by("created", "id"))
    if start is not None:
        rows.insert(0, start)
    rows = [r for r in rows if (r.ai or {}).get("verdict")]
    return max(rows, key=lambda r: (_rank(r.ai), -rows.index(r))) if rows else None


def gain_per_round(job: Job) -> float | None:
    """How much a run raised the mean score per round it ran, from where it started to its best round."""
    from dolly_core.rounds import focus_score
    start = Review.objects.filter(pk=(job.params or {}).get("review")).first()
    best = _best(job, start)
    n = len((job.result or {}).get("rounds") or [])
    if start is None or best is None or not n:
        return None
    return ((focus_score(best.ai, None) or 0) - (focus_score(start.ai, None) or 0)) / n


def next_mode(history: list[dict]) -> str:
    """Scripts first; then computer use once; then whichever has gained more per round (ties keep computer use)."""
    tried = {h["control"] for h in history}
    if "computer_use" not in tried:
        return "computer_use" if history else "scripts"
    mean = lambda m: (lambda g: sum(g) / len(g) if g else float("-inf"))([h["gain"] for h in history if h["control"] == m and h["gain"] is not None])
    return "computer_use" if mean("computer_use") >= mean("scripts") else "scripts"


def on_rounds_finished(job: Job) -> Job | None:
    """After a campaign's run ends (done or failed): start the next run, or record why the campaign ended."""
    from dolly_core.rounds import target_met
    from jobs.budget import month
    from jobs.services import start_job
    params = dict(job.params or {})
    camp = dict(params.get("campaign") or {})
    if not camp:
        return None
    result = job.result or {}
    history = list(camp.get("history") or [])
    failed = job.status == Job.Status.FAILED
    history.append({"job": job.id, "control": params.get("control") or "scripts", "failed": failed,
                    "stopped": result.get("stopped"), "rounds": len(result.get("rounds") or []),
                    "gain": None if failed else gain_per_round(job)})
    start = Review.objects.filter(pk=params.get("review")).first()
    best = start if failed else _best(job, start)
    ended = None
    if best is not None and target_met(best.ai or {}, float(camp.get("target", 8))):
        ended = "target_met"
    elif len(history) >= int(camp.get("max_runs", 12)):
        ended = "max_runs"
    elif failed and len(history) >= 2 and history[-2].get("failed"):
        ended = "two_failures"
    elif not failed and result.get("stopped") not in CONTINUE_ON:
        ended = result.get("stopped") or "stopped"           # its own spending caps, or the target
    elif month(job.project)["over"]:
        ended = "budget"
    elif best is None:
        ended = "no_review"
    camp.update(history=history, ended=ended)
    if ended:
        Job.objects.filter(pk=job.pk).update(params=dict(params, campaign=camp))
        return None
    mode = (params.get("control") or "scripts") if failed else next_mode(history)
    nxt_params = {"review": best.id, "focus": params.get("focus") or [], "rounds": params.get("rounds") or 40,
                  "cap": {k: v for k, v in (params.get("cap") or {}).items() if k in ("target", "patience", "gpu_minutes", "usage_usd")},
                  "provider": params.get("provider") or {"kind": "claude_code"}, "control": mode,
                  "campaign": dict(camp, history=history, previous=job.id)}
    try:
        nxt = start_job(job.project, "character.rounds", user=job.created_by, target=job.target,
                        provider=(params.get("provider") or {}).get("kind", "claude_code"), params=nxt_params)
    except ValueError as err:                    # e.g. the file was approved since; the best round no longer applies
        camp["ended"] = f"couldn't continue: {err}"
        Job.objects.filter(pk=job.pk).update(params=dict(params, campaign=camp))
        return None
    camp["next"] = nxt.id
    Job.objects.filter(pk=job.pk).update(params=dict(params, campaign=camp))
    log.info("campaign on %s: run %d (%s) from review %s", job.target, len(history) + 1, mode, best.id)
    return nxt
