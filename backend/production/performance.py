"""A shot's performance material: dialogue audio, Live Link Face takes and body reference videos, per character.

    scenes/<shot>/performance.json                 {"items": [...]}
    scenes/<shot>/performance/<kind>/<id>/<file>   the uploads and what Dolly made from them

Item: {"id", "kind": "audio" | "face" | "reference", "name", "character" (its CHAR collection), "character_name",
       "start_frame", "files": {"source", "csv", "take", "video", "web", "audio", "capture", "overlay", "keys"},
       "transcript": {"words", "lines", "duration"} | null, "info": {...}}
Uploads start jobs (transcribe, prepare video, capture). A body capture becomes keyframes on request (perf.retarget:
keys.json, the rig controls' values per frame, with info.retarget its report). Applying lip sync, a face take or body
keyframes is a job whose result is a change to the shot you review. Nothing is invented: it's the recorded
performance, transferred.
"""
from __future__ import annotations

import json
import re
import secrets
import tempfile
from pathlib import Path

from dolly_core.config import store_from_env
from projects.revisions import commit, files_at

AUDIO = (".wav", ".mp3", ".m4a", ".aac", ".aif", ".aiff")
VIDEO = (".mov", ".mp4", ".m4v")


def spec_path(shot: str) -> str:
    return f"scenes/{shot}/performance.json"


def folder(shot: str, kind: str, id_: str) -> str:
    return f"scenes/{shot}/performance/{kind}/{id_}"


def read(project, shot: str, files=None) -> dict:
    files = files if files is not None else (files_at(project) if project.head_revision else {})
    h = files.get(spec_path(shot))
    return json.loads(store_from_env().get_bytes(h)) if h else {"items": []}


def write(project, shot: str, data: dict, user, message: str, put: dict | None = None, remove: tuple = ()) -> int:
    store = store_from_env()
    project.refresh_from_db()
    files = files_at(project)
    new = dict(files, **(put or {}))
    for p in remove:
        new.pop(p, None)
    new[spec_path(shot)] = store.put_bytes((json.dumps(data, indent=1) + "\n").encode())
    rev = commit(project, new, message, getattr(user, "username", None) or "dolly", expected_parent=project.head_revision, store=store)
    return rev.number


def item(data: dict, id_: str) -> dict | None:
    return next((i for i in data["items"] if i["id"] == id_), None)


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:120] or "file"


def put_upload(f) -> str:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "u"
        with open(p, "wb") as out:
            for chunk in f.chunks():
                out.write(chunk)
        return store_from_env().put_file(p)[0]


def new_id() -> str:
    return secrets.token_hex(3)


def shot_dialogue(project, shot_slug: str) -> list[dict]:
    """The shot's dialogue lines from the script: [{element, speaker, text}] (empty if the shot isn't in a breakdown)."""
    from dolly_core.screenplay.model import cue_name
    from .models import Shot
    from .shots import elements_of, script_scene
    sh = Shot.objects.filter(project=project, slug=shot_slug).first()
    sc = sh and script_scene(project, sh.scene_id)
    if not sc:
        return []
    els = elements_of(sc)
    out, speaker = [], None
    for i, e in enumerate(els):
        if e["type"] == "character":
            speaker = cue_name(e["text"])
        elif e["type"] == "dialogue" and sh.start <= i <= sh.end:
            out.append({"element": i, "speaker": speaker, "text": e["text"]})
    return out


def on_done(job, data: dict) -> None:
    """Write a performance job's result into performance.json (and its new files into the shot's folder)."""
    from jobs.models import Job
    p = job.params
    shot, id_ = p["shot"], p["item"]
    d = read(job.project, shot)
    it = item(d, id_)
    if it is None:
        return                                              # removed meanwhile
    put = {}
    base = folder(shot, it["kind"], id_)
    if job.type == "perf.transcribe":
        it["transcript"] = {"words": data.get("words", []), "lines": data.get("lines", []), "duration": data.get("duration")}
        msg = f"Transcript for {it['name']}"
    elif job.type == "perf.prepare":
        put[f"{base}/web.mp4"] = data["web"]
        it["files"]["web"] = f"{base}/web.mp4"
        if data.get("audio"):
            put[f"{base}/audio.wav"] = data["audio"]
            it["files"]["audio"] = f"{base}/audio.wav"
        msg = f"Prepared {it['name']}"
    elif job.type == "perf.apply":
        # where the take (or lip sync) landed in the shot, for the timeline; the change itself still waits for approval
        frames = int(data.get("frames") or 0)
        if frames <= 0:
            return
        start = int(p.get("applied_start") or p.get("start_frame") or it.get("start_frame") or 1)
        it.setdefault("applied", [])
        it["applied"] = [a for a in it["applied"] if a.get("job") != job.id] + [
            {"job": job.id, "start_frame": start, "frames": frames, "head": bool(data.get("head"))}]
        msg = f"Applied {it['name']} at frames {start}-{start + frames - 1} (waiting for approval)"
    elif job.type == "perf.retarget":
        put[f"{base}/keys.json"] = data["plan"]
        it["files"]["keys"] = f"{base}/keys.json"
        it.setdefault("info", {}).update(retarget=data.get("report") or {}, retarget_summary=data.get("summary") or "",
                                         retarget_options=data.get("options") or {})
        msg = f"Keyframes from {it['name']}"
    elif job.type == "perf.capture":
        put[f"{base}/capture.json"], put[f"{base}/overlay.mp4"] = data["capture"], data["overlay"]
        it["files"].update(capture=f"{base}/capture.json", overlay=f"{base}/overlay.mp4")
        it.setdefault("info", {})["capture_frames"] = data.get("frames")
        msg = f"Motion capture from {it['name']}"
    else:
        return
    try:
        write(job.project, shot, d, job.created_by, msg, put=put)
    except Exception as err:                                # noqa: BLE001 (report it on the job)
        job.status, job.error = Job.Status.FAILED, f"Couldn't save the result: {err}"
