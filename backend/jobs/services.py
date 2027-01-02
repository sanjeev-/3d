"""Starting jobs, applying worker events, and spotting stuck jobs."""
from __future__ import annotations

import datetime as dt
import json
import logging
import time
from typing import Callable, Dict, Optional

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Job, JobEvent

log = logging.getLogger(__name__)

# job type -> (Modal app, function). Real agent/Blender job types join this as they're built.
JOB_TYPES: Dict[str, tuple[str, str]] = {
    "demo.sleep": ("dolly-workers", "demo_sleep"),
    "agent.character": ("dolly-workers", "agent_job"),
    "agent.setting": ("dolly-workers", "agent_job"),
    "derive.preview": ("dolly-workers", "derive_preview"),
    "derive.scene": ("dolly-workers", "derive_scene"),
    "scene.apply_edits": ("dolly-workers", "apply_scene"),
    "render.look": ("dolly-workers", "look_frame"),
    "script.shots": ("dolly-workers", "shot_breakdown"),
    "agent.shot": ("dolly-workers", "agent_job"),
    "character.from_base": ("dolly-workers", "character_from_base"),
    "perf.transcribe": ("dolly-workers", "perf_transcribe"),
    "perf.prepare": ("dolly-workers", "perf_prepare"),
    "perf.capture": ("dolly-workers", "perf_capture"),
    "perf.apply": ("dolly-workers", "perf_apply"),
    "perf.retarget": ("dolly-workers", "perf_retarget"),
    "shot.camera": ("dolly-workers", "shot_camera"),
    "character.rounds": ("dolly-workers", "character_rounds"),
    "render.shot": ("dolly-workers", "render_shot"),
    "review.render": ("dolly-workers", "review_render"),
    "review.ai": ("dolly-workers", "review_ai"),
    "change.motion": ("dolly-workers", "change_motion"),
    "character.motion_tests": ("dolly-workers", "motion_tests"),
    "character.contact_ease": ("dolly-workers", "contact_ease"),
    "perf.eyes": ("dolly-workers", "perf_eyes"),
}
# job type -> (project, target, params, store) -> extra spawn kwargs. Workers never read the database, so everything
# a job needs (its input files as {path: hash}, the spec, the style guide) is resolved here when it starts.
BUILDERS: Dict[str, Callable] = {}
STUCK_AFTER = dt.timedelta(minutes=3)        # running with no heartbeat this long -> stuck
QUEUED_STUCK_AFTER = dt.timedelta(minutes=10)
QUEUED_CHECK_AFTER = dt.timedelta(minutes=1)  # a queued job this old is checked with Modal, so a crash shows quickly


def record(job: Job, type_: str, **data) -> None:
    """An event Django itself observed (seq 0), so the job's history is complete in one place."""
    JobEvent.objects.create(job=job, seq=0, type=type_, ts=timezone.now(), data=data)


def modal_spawn(app: str, fn: str, **kwargs) -> str:
    import modal
    return modal.Function.from_name(app, fn).spawn(**kwargs).object_id


def start_job(project, type_: str, user=None, target: str = "", params: Optional[dict] = None,
              retry_of: Optional[Job] = None, spawn: Optional[Callable[..., str]] = None, provider: str = "") -> Job:
    """Resolve the job's inputs (a bad target raises ValueError before anything is recorded), record it, spawn it."""
    if type_ not in JOB_TYPES:
        raise ValueError(f"unknown job type {type_!r}")
    params = dict(params or {})
    kwargs = BUILDERS[type_](project, target, params) if type_ in BUILDERS else dict(params)
    job = Job.objects.create(project=project, type=type_, target=target, params=params, created_by=user,
                             retry_of=retry_of, provider=provider or (params.get("provider") or {}).get("kind", ""))
    record(job, "queued", by=getattr(user, "username", None))
    app, fn = JOB_TYPES[type_]
    spawn = spawn or modal_spawn                 # looked up at call time, so tests can patch modal_spawn
    try:
        job.modal_call_id = spawn(app, fn, job_id=job.id, **kwargs)
        job.save(update_fields=["modal_call_id", "updated"])
    except Exception as e:                                   # Modal unreachable, app not deployed, ...
        job.status, job.error, job.finished = Job.Status.FAILED, f"could not start: {e}", timezone.now()
        job.save(update_fields=["status", "error", "finished", "updated"])
        record(job, "failed", error=job.error)
    return job


def apply_event(ev: dict) -> bool:
    """Apply one worker event (from SQS). Idempotent: a repeated (job, seq) is ignored. Returns True if new."""
    try:
        job = Job.objects.get(pk=ev["job_id"])
    except Job.DoesNotExist:
        log.warning("event for unknown job %s", ev.get("job_id"))
        return False
    ts = dt.datetime.fromtimestamp(ev["ts"], tz=dt.timezone.utc)
    data = ev.get("data") or {}
    try:
        with transaction.atomic():
            JobEvent.objects.create(job=job, seq=ev["seq"], type=ev["type"], ts=ts, data=data)
    except IntegrityError:
        return False
    kind = ev["type"]
    if job.status in Job.FINISHED and kind not in ("done", "failed", "cancelled"):
        return True                                          # late heartbeat after the end: keep it, don't reopen
    job.last_heartbeat = max(filter(None, [job.last_heartbeat, ts]))
    if msg := data.get("message"):
        job.last_message = msg[:300]
    if (p := data.get("progress")) is not None:
        job.progress = p
    if (c := data.get("cost_usd")) is not None:
        job.cost_usd = c
    if kind == "started":
        job.started = job.started or ts
        job.status = Job.Status.RUNNING
    elif kind in ("heartbeat", "message_received"):
        if job.status in (Job.Status.QUEUED, Job.Status.STUCK):
            job.status = Job.Status.RUNNING
    elif kind == "proposal":
        from changes.services import from_proposal
        from_proposal(job, data)
    elif kind == "done":
        job.finished, job.progress, job.result = ts, 1.0, data
        job.last_message = job.last_message or "done"
        has_pending = hasattr(job, "changeset") and job.changeset.items.filter(state="pending").exists()
        job.status = Job.Status.WAITING_APPROVAL if has_pending else Job.Status.DONE
        if data.get("cost_usd") is not None:
            job.cost_usd = data["cost_usd"]
        if job.type == "scene.apply_edits":
            from production.scenes_apply import commit_applied
            commit_applied(job, data)
        if job.type == "review.render":
            from production.review import on_render_done
            on_render_done(job, data)
        if job.type == "review.ai":
            from production.review import on_ai_done
            on_ai_done(job, data)
        if job.type == "change.motion":
            from changes.services import on_motion_done
            on_motion_done(job, data)
        if job.type == "render.shot":
            from production.models import Render
            Render.objects.filter(job=job).update(outputs={k: data.get(k) for k in ("mp4", "mov", "wav", "poster", "gpus", "mov_bytes", "frames", "width", "height", "on_twos_applied", "drawings")})
        if job.type in ("perf.transcribe", "perf.prepare", "perf.capture", "perf.apply", "perf.retarget"):
            from production.performance import on_done
            on_done(job, data)
        if job.type == "character.from_base":
            from production.style import commit_from_base
            commit_from_base(job, data)
        if job.type == "script.shots":
            from production.shots import propose, script_scene
            sc = script_scene(job.project, job.target.split("/", 1)[1])
            try:
                if sc is None:
                    raise ValueError("the script scene is gone")
                propose(job.project, sc, data.get("shots") or [])
            except ValueError as err:
                job.status, job.error = Job.Status.FAILED, f"Couldn't save the proposed shots: {err}"
        if job.type == "render.look":
            from production.models import DerivedFile
            if data.get("ok") and data.get("png"):
                DerivedFile.objects.update_or_create(project=job.project, source_hash=f"look:{job.id}", kind="look",
                                                     defaults={"blob": data["png"], "job": job})
            else:
                job.status, job.error = Job.Status.FAILED, data.get("error") or "the Look render failed"
        if job.type in ("derive.preview", "derive.scene", "scene.apply_edits"):
            from production.models import DerivedFile
            for k in ("preview", "inspect", "sheet", "glb", "thumb"):
                if data.get(k) and data.get("source"):
                    DerivedFile.objects.update_or_create(project=job.project, source_hash=data["source"], kind=k,
                                                         defaults={"blob": data[k], "job": job})
    elif kind == "failed":
        job.status, job.finished, job.error = Job.Status.FAILED, ts, data.get("error", "")
    elif kind == "cancelled":
        job.status, job.finished = Job.Status.CANCELLED, ts
    job.save()
    if job.type == "character.rounds" and kind in ("done", "failed") and (job.params or {}).get("campaign"):
        from production.campaign import on_rounds_finished
        transaction.on_commit(lambda: on_rounds_finished(Job.objects.get(pk=job.pk)))
    return True


def modal_status(call_id: str) -> str:
    """'running', 'success' or 'failed' for a Modal function call."""
    import modal
    try:
        modal.FunctionCall.from_id(call_id).get(timeout=0)
        return "success"
    except TimeoutError:
        return "running"
    except Exception:
        return "failed"


def modal_error(call_id: str) -> str:
    """The exception a failed Modal call raised, for the job's error message."""
    if not call_id:
        return ""
    try:
        import modal
        modal.FunctionCall.from_id(call_id).get(timeout=0)
    except TimeoutError:
        return ""
    except Exception as e:
        return f"worker crashed: {type(e).__name__}: {str(e)[:500]}"
    return ""


def check_stuck(now=None, status_of: Callable[[str], str] = modal_status) -> list[str]:
    """Mark silent jobs stuck, and close jobs Modal says have ended without telling us. Returns affected job ids."""
    now = now or timezone.now()
    changed = []
    for job in Job.objects.filter(status__in=[Job.Status.RUNNING, Job.Status.QUEUED, Job.Status.STUCK]):
        last = job.last_heartbeat or job.created
        if job.status == Job.Status.QUEUED and QUEUED_CHECK_AFTER <= now - last < QUEUED_STUCK_AFTER and job.modal_call_id:
            if status_of(job.modal_call_id) != "failed":
                continue                                     # still starting (cold container, image pull): fine
            state = "failed"
        else:
            limit = STUCK_AFTER if job.status != Job.Status.QUEUED else QUEUED_STUCK_AFTER
            if now - last < limit:
                continue
            state = status_of(job.modal_call_id) if job.modal_call_id else "failed"
        if state == "failed":
            job.status, job.finished = Job.Status.FAILED, now
            job.error = job.error or modal_error(job.modal_call_id) or "the worker stopped without reporting (Modal reports the call failed)"
            record(job, "failed", error=job.error, detected_by="stuck check")
        elif state == "success" and job.status != Job.Status.DONE:
            # finished on Modal but its final event hasn't arrived (yet): keep it visible as stuck, not silently done
            if job.status != Job.Status.STUCK:
                job.status = Job.Status.STUCK
                record(job, "stuck", reason="Modal finished but no final event arrived")
        elif job.status != Job.Status.STUCK:
            job.status = Job.Status.STUCK
            record(job, "stuck", reason=f"no heartbeat for {int((now - last).total_seconds())} s")
        else:
            continue
        job.save()
        changed.append(job.id)
    return changed


def request_cancel(job: Job, store, user=None) -> None:
    """Ask the worker to stop at its next check (S3 inbox). It confirms with a 'cancelled' event."""
    if job.status in Job.FINISHED:
        return
    store.s3.put_object(Bucket=store.bucket, Key=f"{store.prefix}jobs/{job.id}/inbox/{time.time():.3f}.json",
                        Body=json.dumps({"type": "cancel", "by": getattr(user, "username", None)}).encode())
    job.cancel_requested = True
    job.save(update_fields=["cancel_requested", "updated"])
    record(job, "cancel_requested", by=getattr(user, "username", None))
