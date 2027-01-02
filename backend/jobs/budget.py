"""What the month's jobs cost, against the project's budget (VISION.md: about $100 a month for Modal and AI services).

Real spend is Modal compute; Dolly doesn't get Modal's bill, so it estimates it from each job's running time and the
machine it runs on (workers/app.py), at rates set in Meta (defaults near Modal's list prices). Claude use bills to the
Claude subscription, so ``Job.cost_usd`` (the API-equivalent figure the agent reports) is shown as plan usage, not as
spend. Everything here is an estimate and is labelled as one.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from decimal import Decimal

from django.utils import timezone

from .models import Job

# job type -> (GPUs, CPU cores) of the Modal function it runs on (keep in step with workers/app.py)
MACHINES = {
    "derive.preview": (1, 0), "render.look": (1, 0), "review.render": (1, 0), "change.motion": (1, 0),
    "derive.scene": (0, 4), "scene.apply_edits": (0, 4), "perf.apply": (0, 4), "shot.camera": (0, 4), "perf.capture": (0, 4), "render.shot": (0, 4),
    "agent.character": (0, 2), "agent.setting": (0, 2), "agent.shot": (0, 2), "agent.scene": (0, 2), "agent.style": (0, 2),
    "character.rebase": (0, 2), "character.from_base": (0, 2), "perf.prepare": (0, 2), "perf.retarget": (0, 2),
    "character.motion_tests": (0, 4), "character.contact_ease": (0, 4),
    "character.rounds": (0, 2),        # plus its rounds' review renders on a GPU (result.gpu_seconds, see extra_gpu_hours)
}
SMALL = (0, 0.125)                      # Modal's default function: a fraction of a core (API calls, sleeps)
MAX_CHUNKS = 8                          # render.shot's GPU chunks (workers/dolly_worker/render.py)


def render_gpus(job: Job) -> int:
    """render.shot fans out to GPU chunks of 24+ frames, at most 8, running for about as long as the shot job."""
    p = job.params or {}
    try:
        n = int(p.get("last", 0)) - int(p.get("first", 0)) + 1
    except (TypeError, ValueError):
        return 1
    return max(1, min(MAX_CHUNKS, math.ceil(n / 24)))


def seconds(job: Job, now=None) -> float:
    if not job.started:
        return 0.0
    end = job.finished or now or timezone.now()
    return max(0.0, (end - job.started).total_seconds())


def extra_gpu_hours(job: Job) -> float:
    """GPU time a job spent in calls of its own (fix rounds' review renders), as the worker reports it."""
    if job.type != "character.rounds":
        return 0.0
    try:
        return float((job.result or {}).get("gpu_seconds") or 0) / 3600
    except (TypeError, ValueError):
        return 0.0


def estimate(job: Job, rates: dict, now=None) -> float:
    """Estimated Modal spend for one job, in dollars."""
    gpus, cores = MACHINES.get(job.type, SMALL)
    if job.type == "render.shot":
        gpus = render_gpus(job)
    s = seconds(job, now)
    return (s / 3600 * (gpus * rates["gpu_usd_per_hour"] + cores * rates["cpu_usd_per_core_hour"])
            + extra_gpu_hours(job) * rates["gpu_usd_per_hour"])


def job_compute(job: Job, now=None) -> dict:
    """One job's estimated Modal spend and what it ran on, for the Jobs page: {usd, gpu_minutes, gpus, cores, minutes}."""
    from projects import settings as ps
    rates = {k: ps.get(job.project, k) for k in ("gpu_usd_per_hour", "cpu_usd_per_core_hour")}
    gpus, cores = MACHINES.get(job.type, SMALL)
    if job.type == "render.shot":
        gpus = render_gpus(job)
    s = seconds(job, now)
    return {"usd": round(estimate(job, rates, now), 4), "minutes": round(s / 60, 1), "gpus": gpus, "cores": cores,
            "gpu_minutes": round(gpus * s / 60 + extra_gpu_hours(job) * 60, 1)}


def month_start(now=None) -> dt.datetime:
    now = timezone.localtime(now or timezone.now())
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def pace(compute: float, start: dt.datetime, now: dt.datetime, budget: float) -> dict:
    """Where the month is heading at the spend so far: this month's estimate over the days gone, carried to the month's
    end. On the first day it's too early to say (``projected_usd`` None). ``over``: the pace passes the budget."""
    import calendar
    days = calendar.monthrange(start.year, start.month)[1]
    gone = max(0.0, (now - start).total_seconds() / 86400)
    last = (start + dt.timedelta(days=days - 1)).date()
    projected = round(compute / gone * days, 2) if gone >= 1 else None
    return {"projected_usd": projected, "days_gone": round(gone, 1), "days": days, "month_end": last.isoformat(),
            "over": bool(budget) and projected is not None and projected > budget}


# Modal's refusal when the workspace has reached its spend limit, as start_job records it ("could not start: ...").
# The wording isn't documented, so any mention of a spend, spending, billing or budget limit counts.
SPEND_LIMIT = re.compile(r"\b(spend|spending|billing|budget)\W+(limit|cap)", re.I)


def modal_refusing(project) -> dict | None:
    """Whether Modal is refusing to start jobs because its workspace's spend limit is reached: the jobs (of any project
    in the organisation, since they share the workspace) that failed to start with that error since the last job that
    did start, or None once one starts again. {"since", "last", "jobs", "error"}."""
    jobs = Job.objects.filter(project__org_id=project.org_id)
    started = jobs.exclude(modal_call_id="").order_by("-created").values_list("created", flat=True).first()
    refused = jobs.filter(status=Job.Status.FAILED, error__startswith="could not start:")
    if started is not None:
        refused = refused.filter(created__gt=started)
    hits = [j for j in refused.order_by("-created")[:50] if SPEND_LIMIT.search(j.error)]
    if not hits:
        return None
    return {"since": hits[-1].created, "last": hits[0].created, "jobs": len(hits), "error": hits[0].error[:300]}


def month(project, now=None) -> dict:
    from projects import settings as ps
    now = now or timezone.now()
    rates = {k: ps.get(project, k) for k in ("gpu_usd_per_hour", "cpu_usd_per_core_hour")}
    budget = ps.get(project, "budget_usd")
    start = month_start(now)
    jobs = list(Job.objects.filter(project=project, created__gte=start))
    by_type: dict[str, dict] = {}
    compute, plan = 0.0, Decimal("0")
    gpu_hours = 0.0
    for j in jobs:
        est = estimate(j, rates, now)
        compute += est
        plan += j.cost_usd or 0
        gpus, _ = MACHINES.get(j.type, SMALL)
        if j.type == "render.shot":
            gpus = render_gpus(j)
        gpu_hours += gpus * seconds(j, now) / 3600 + extra_gpu_hours(j)
        t = by_type.setdefault(j.type, {"type": j.type, "jobs": 0, "compute_usd": 0.0, "plan_usd": Decimal("0")})
        t["jobs"] += 1
        t["compute_usd"] += est
        t["plan_usd"] += j.cost_usd or 0
    rows = sorted(by_type.values(), key=lambda t: -t["compute_usd"])
    for t in rows:
        t["compute_usd"] = round(t["compute_usd"], 2)
        t["plan_usd"] = float(round(t["plan_usd"], 2))
    return {"month": start.strftime("%Y-%m"), "since": start, "budget_usd": budget, "compute_usd": round(compute, 2),
            "gpu_hours": round(gpu_hours, 2), "plan_usd": float(round(plan, 2)), "jobs": len(jobs),
            "used": round(compute / budget, 3) if budget else 0.0, "over": bool(budget) and compute >= budget,
            "rates": rates, "by_type": rows, "estimate": True,
            "pace": pace(round(compute, 2), start, timezone.localtime(now), budget),
            "modal_refusing": modal_refusing(project)}
