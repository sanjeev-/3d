import re

from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response

from changes.models import Changeset, ChangesetItem
from dolly_core.config import store_from_env
from jobs.models import Job
from jobs.services import start_job
from jobs.views import JobSerializer
from projects.models import RevisionFile
from projects.revisions import files_at
from screenplay.services import current_import
from screenplay.views import project_for
from .models import DerivedFile, DismissedProposal, Render, Shot
from .proposals import proposals_for, spec_from_proposal
from .services import AREAS, catalog, match_characters, match_settings, save_spec, slugify

# Blender work runs only through agent harnesses (Claude Code or Codex); keep in step with workers/dolly_worker/providers.py
AGENTS = ("claude_code", "codex", "scripted")
CONTROLS = ("scripts", "computer_use")      # computer_use adds a live GUI Blender on a virtual screen + screen tools
KINDS = {"characters": "character", "sets": "setting"}   # the UI says "Sets"; files live under settings/ (scene .blends link there by path)
SPEC_FIELDS = {
    "character": ["name", "aliases", "summary", "age", "build", "skin", "hair", "face", "wardrobe", "palette", "notes"],
    "setting": ["name", "aliases", "summary", "era", "mood", "palette", "lighting", "dressing", "notes"],
}


def _entries(p, kind, store):
    files = files_at(p) if p.head_revision else {}
    entries = catalog(p, kind, store, files)
    hashes = [e["blend_hash"] for e in entries if e["blend_hash"]]
    derived = {(d.source_hash, d.kind): d.blob for d in DerivedFile.objects.filter(project=p, source_hash__in=hashes)}
    target_jobs = {f"{AREAS[kind]}/{e['slug']}" for e in entries}
    open_jobs = {}
    for j in Job.objects.filter(project=p, target__in=target_jobs).exclude(status__in=list(Job.FINISHED)).order_by("created"):
        open_jobs.setdefault(j.target, []).append({"id": j.id, "type": j.type, "status": j.status})
    pending = {}
    for it in ChangesetItem.objects.filter(changeset__project=p, state="pending").select_related("changeset"):
        pending[it.changeset.target] = pending.get(it.changeset.target, 0) + 1
    for e in entries:
        t = f"{AREAS[kind]}/{e['slug']}"
        e["target"] = t
        e["preview"] = derived.get((e["blend_hash"], "preview"))
        e["has_inspect"] = (e["blend_hash"], "inspect") in derived
        e["jobs"] = open_jobs.get(t, [])
        e["pending_changes"] = pending.get(t, 0)
        if kind == "character":
            from dolly_core.voices import readiness
            e["voice"] = e["spec"].get("voice") if isinstance(e["spec"].get("voice"), dict) else None
            e["voice_status"] = readiness(e["voice"])
        base = e["spec"].get("base") if kind == "character" else None
        if isinstance(base, dict) and base.get("path"):
            now = files.get(base["path"])
            e["base"] = {"type": base.get("type"), "path": base["path"], "missing": now is None,
                         "updated": now is not None and now != base.get("hash")}
    return entries


@api_view(["GET", "POST"])
def collection(request, slug, area):
    """GET: the project's characters/settings, cross-checked with the screenplay. POST {name}: add one (spec only)."""
    kind = KINDS[area]
    p = project_for(request, slug)
    store = store_from_env()
    if request.method == "POST":
        name = (request.data.get("name") or "").strip()
        if not name:
            return Response({"detail": "name is required"}, status=status.HTTP_400_BAD_REQUEST)
        new_slug = slugify(name)
        if any(e["slug"] == new_slug for e in catalog(p, kind, store)):
            return Response({"detail": f"{name} already exists"}, status=status.HTTP_400_BAD_REQUEST)
        aliases = [a for a in request.data.get("aliases", []) if isinstance(a, str)]
        rev = save_spec(p, kind, new_slug, {"name": name.title() if name.isupper() else name, "aliases": aliases},
                        request.user, store)
        return Response({"slug": new_slug, "revision": rev}, status=status.HTTP_201_CREATED)
    entries = _entries(p, kind, store)
    if kind == "character":                            # each character's review at a glance, for the whole list at once
        from .review import blend_of, statuses
        wanted = {f"characters/{e['slug']}": (e["blend_hash"], ((e["spec"].get("approved_look") or {}).get("hash")))
                  for e in entries if e["blend"] == blend_of(f"characters/{e['slug']}")}
        got = statuses(p, wanted)
        for e in entries:
            e["review"] = got.get(f"characters/{e['slug']}")
    imp = current_import(p)
    script = {"imported": bool(imp), "source": imp.source if imp else None}
    if imp:
        from screenplay.views import import_payload
        payload = import_payload(imp)
        if kind == "character":
            m = match_characters(entries, payload["characters"])
        else:
            m = match_settings(entries, payload["locations"])
        for e in entries:
            e["in_script"] = m["matched"].get(e["slug"])
        script["missing"] = m["missing"]
        if kind == "character":                        # each character's lines recorded, from one pass over the script
            from .dialogue import dialogue_counts
            counts = dialogue_counts(p, entries, store, files_at(p) if p.head_revision else {})
            for e in entries:
                e["dialogue"] = counts.get(e["slug"])
        dismissed = {d.key: d for d in DismissedProposal.objects.filter(project=p, kind=kind)}
        props = proposals_for(kind, entries, payload)
        script["proposals"] = [x for x in props if x["key"] not in dismissed]
        script["dismissed"] = [{"key": x["key"], "name": x["name"],
                                "by": dismissed[x["key"]].dismissed_by.username if dismissed[x["key"]].dismissed_by else None}
                               for x in props if x["key"] in dismissed]
    base_models = [p_ for p_ in (files_at(p) if p.head_revision else {}) if p_.startswith("style/base/") and p_.endswith(".blend")]
    return Response({"kind": kind, "items": entries, "script": script, "base_models": base_models,
                     "spec_fields": SPEC_FIELDS[kind]})


@api_view(["PUT"])
def spec(request, slug, area, item):
    kind = KINDS[area]
    p = project_for(request, slug)
    store = store_from_env()
    if not any(e["slug"] == item for e in catalog(p, kind, store)):
        return Response(status=status.HTTP_404_NOT_FOUND)
    data = request.data.get("spec")
    if not isinstance(data, dict) or not str(data.get("name", "")).strip():
        return Response({"detail": "spec needs a name"}, status=status.HTTP_400_BAD_REQUEST)
    form = {k: data[k] for k in SPEC_FIELDS[kind] if k in data}
    form["aliases"] = [a for a in form.get("aliases", []) if isinstance(a, str) and a.strip()]
    # the form edits only its own fields; keep what jobs and approvals recorded (base, approved_look, script)
    entry = next(e for e in catalog(p, kind, store) if e["slug"] == item)
    clean = {**entry["spec"], **form}
    rev = save_spec(p, kind, item, clean, request.user, store)
    return Response({"revision": rev, "spec": clean})


def _proposal(p, kind, key, store):
    imp = current_import(p)
    if not imp:
        return None
    from screenplay.views import import_payload
    return next((x for x in proposals_for(kind, _entries(p, kind, store), import_payload(imp)) if x["key"] == key), None)


@api_view(["POST"])
def proposal_approve(request, slug, area, key):
    """Approve a proposal from the script: writes the character's or set's spec (name, the script's own lines) and
    nothing else. No .blend is made; that's a separate step you start (Create from base, or Blender)."""
    kind = KINDS[area]
    p = project_for(request, slug)
    store = store_from_env()
    prop = _proposal(p, kind, key, store)
    if not prop:
        return Response({"detail": "The script no longer needs this, or it already exists."}, status=status.HTTP_404_NOT_FOUND)
    spec_ = spec_from_proposal(kind, prop)
    new_slug = slugify(spec_["name"])
    if any(e["slug"] == new_slug for e in catalog(p, kind, store)):
        return Response({"detail": f"There's already a {KINDS[area]} called {spec_['name']}: add “{prop['name']}” "
                                   f"to its aliases instead."}, status=status.HTTP_400_BAD_REQUEST)
    rev = save_spec(p, kind, new_slug, spec_, request.user, store)
    DismissedProposal.objects.filter(project=p, kind=kind, key=key).delete()
    return Response({"slug": new_slug, "revision": rev, "spec": spec_}, status=status.HTTP_201_CREATED)


@api_view(["POST", "DELETE"])
def proposal_dismiss(request, slug, area, key):
    """POST: dismiss a proposal (it leaves the list; nothing is created). DELETE: restore it."""
    kind = KINDS[area]
    p = project_for(request, slug)
    if request.method == "DELETE":
        DismissedProposal.objects.filter(project=p, kind=kind, key=key).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    prop = _proposal(p, kind, key, store_from_env())
    if not prop:
        return Response(status=status.HTTP_404_NOT_FOUND)
    DismissedProposal.objects.get_or_create(project=p, kind=kind, key=key,
                                            defaults={"name": prop["name"], "dismissed_by": request.user})
    return Response({"key": key}, status=status.HTTP_201_CREATED)


# ---------- shot notes and approvals ----------

@api_view(["GET", "POST"])
def shot_notes(request, slug, shot):
    """GET: the shot's notes (open first) and its approval. POST {"text"}: add a note."""
    from .models import ShotNote
    from .shotnotes import payload
    p = project_for(request, slug)
    if request.method == "POST":
        text = str(request.data.get("text", "")).strip()
        if not text:
            return Response({"detail": "Write the note first."}, status=status.HTTP_400_BAD_REQUEST)
        ShotNote.objects.create(project=p, shot=shot, text=text[:4000], author=request.user)
        return Response(payload(p, shot), status=status.HTTP_201_CREATED)
    return Response(payload(p, shot))


@api_view(["POST"])
def shot_note_resolve(request, slug, shot, note_id):
    """{"resolved": true|false}: resolve a note, or reopen it."""
    from django.utils import timezone as tz
    from .models import ShotNote
    from .shotnotes import payload
    p = project_for(request, slug)
    n = get_object_or_404(ShotNote, project=p, shot=shot, pk=note_id)
    if request.data.get("resolved", True):
        n.resolved_by, n.resolved_at = request.user, tz.now()
    else:
        n.resolved_by, n.resolved_at = None, None
    n.save(update_fields=["resolved_by", "resolved_at"])
    return Response(payload(p, shot))


@api_view(["GET", "POST"])
def shot_camera(request, slug, shot):
    """GET: what the script says about this shot's framing (the cut line, size, angle, who it's on, and Dolly's
    guesses where it's silent), and the latest proposal job. POST: propose that camera set-up on the shot file, as a
    change you review."""
    from jobs.models import Job
    from .models import Shot
    from .shots import camera_mark, elements_of, script_scene
    p = project_for(request, slug)
    if request.method == "GET":
        s = Shot.objects.filter(project=p, slug=shot).first()
        sc = script_scene(p, s.scene_id) if s else None
        if sc is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        j = Job.objects.filter(project=p, type="shot.camera", target=f"scenes/{shot}").order_by("-created").first()
        return Response(dict(camera_mark(s, elements_of(sc)),
                             job=j and {"id": j.id, "status": j.status, "message": j.last_message, "error": j.error}))
    try:
        job = start_job(p, "shot.camera", user=request.user, target=f"scenes/{shot}", params={"shot": shot})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["POST", "DELETE"])
def shot_approve(request, slug, shot):
    """POST: approve the shot as its file is now (cleared when the file changes). DELETE: withdraw the approval."""
    from .shotnotes import approve, payload, withdraw
    p = project_for(request, slug)
    if request.method == "DELETE":
        withdraw(p, shot)
        return Response(payload(p, shot))
    try:
        approve(p, shot, request.user)
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(payload(p, shot))


# ---------- a character's dialogue (lines, shots, voice, recorded takes) ----------
@api_view(["GET"])
def dialogue(request, slug, item):
    from .dialogue import character_dialogue
    p = project_for(request, slug)
    d = character_dialogue(p, item)
    if d is None:
        return Response(status=status.HTTP_404_NOT_FOUND)
    d["lip_sync_each_usd"] = _lip_sync_each(p)
    return Response(d)


def _lip_sync_each(p) -> float | None:
    """What one lip sync has cost lately: the median estimate of the project's last ten finished perf.apply jobs
    (jobs.budget), for the Dialogue panel's "Lip sync N takes". None before the first."""
    from jobs.budget import estimate
    from projects import settings as ps
    rates = {k: ps.get(p, k) for k in ("gpu_usd_per_hour", "cpu_usd_per_core_hour")}
    done = sorted(estimate(j, rates) for j in Job.objects.filter(project=p, type="perf.apply", status=Job.Status.DONE,
                                                                started__isnull=False).order_by("-finished")[:10])
    return round(done[len(done) // 2], 4) if done else None


@api_view(["POST"])
def dialogue_lipsync(request, slug, item):
    """Lip sync the character's takes that have none: POST {"takes": [{"shot", "item"}]}, the ones the Dialogue panel
    offered. Starts one perf.apply per take (lip sync at the take's start frame), each landing as its own change to the
    shot for you to approve; a take that's no longer without lip sync (approved, waiting for you, applying) or has no
    transcript is skipped, with why. With "again": true, takes whose lip sync (approved or waiting) doesn't follow its
    voice are lip synced again instead (the new one follows the audio); the others are skipped. Nothing is applied
    without approval."""
    from .dialogue import LIP_SYNC_TODO, character_dialogue
    p = project_for(request, slug)
    d = character_dialogue(p, item)
    if d is None:
        return Response(status=status.HTTP_404_NOT_FOUND)
    asked = [(str(t.get("shot", "")), str(t.get("item", ""))) for t in request.data.get("takes") or [] if isinstance(t, dict)]
    if not asked:
        return Response({"detail": "takes is required"}, status=status.HTTP_400_BAD_REQUEST)
    takes = {(t["shot"], t["item"]): t for t in d["takes"]}
    again = request.data.get("again") is True
    started, skipped = [], []
    for shot, it in asked:
        t = takes.get((shot, it))
        off = t is not None and t["lip_sync"]["state"] in ("approved", "pending") and (t["lip_sync"].get("voice") or {}).get("ok") is False
        why = ("not one of this character's takes" if t is None
               else "no transcript yet" if not t["transcribed"]
               else (None if off else "its lip sync follows the voice" if t["lip_sync"]["state"] in ("approved", "pending")
                     else {"applying": "already lip syncing"}.get(t["lip_sync"]["state"], "it has no lip sync to redo")) if again
               else {"approved": "already lip synced", "pending": "its lip sync is waiting for you",
                     "applying": "already lip syncing"}.get(t["lip_sync"]["state"]) if t["lip_sync"]["state"] not in LIP_SYNC_TODO
               else None)
        if why:
            skipped.append({"shot": shot, "item": it, "why": why})
            continue
        try:
            job = start_job(p, "perf.apply", user=request.user, target=f"scenes/{shot}",
                            params={"shot": shot, "item": it, "start_frame": t["start_frame"]})
        except ValueError as err:
            skipped.append({"shot": shot, "item": it, "why": str(err)})
            continue
        started.append({"shot": shot, "item": it, "job": job.id})
        p.refresh_from_db()
    return Response({"started": started, "skipped": skipped}, status=status.HTTP_201_CREATED if started else status.HTTP_200_OK)


@api_view(["GET"])
def scene_dialogue(request, slug, scene_id):
    """Every line in a script scene, whoever speaks it, with its shot and takes: the scene's recording sheet."""
    from .dialogue import scene_dialogue as lines_of
    p = project_for(request, slug)
    return Response(lines_of(p, _script_scene_or_404(p, scene_id)))


# ---------- character voices (dolly_core.voices) ----------
def _voice_commit(p, item, spec, store, user, message, put=None, remove=()):
    import json as _json
    files = files_at(p)
    new = dict(files, **(put or {}))
    for path in remove:
        new.pop(path, None)
    new[f"characters/{item}/character.json"] = store.put_bytes(_json.dumps(spec, indent=1, sort_keys=True).encode())
    from projects.revisions import commit
    return commit(p, new, message, getattr(user, "username", None) or "dolly", expected_parent=p.head_revision, store=store).number


def _voice_payload(spec, rev, p=None):
    from dolly_core.voices import KNOWN_PROVIDERS, PROVIDERS, readiness
    v = spec.get("voice") if isinstance(spec.get("voice"), dict) else None
    files = files_at(p) if p is not None and p.head_revision else {}
    return {"voice": v, "status": readiness(v), "revision": rev,
            "files": [{"path": r, "hash": files.get(r), "name": r.rsplit("/", 1)[1]} for r in (v or {}).get("recordings", [])],
            "providers": [{"name": k, "label": l, "connected": k in PROVIDERS} for k, l in KNOWN_PROVIDERS.items()]}


def _character(p, item, store):
    return next((e for e in catalog(p, "character", store) if e["slug"] == item), None)


@api_view(["GET", "PUT"])
def voice(request, slug, item):
    """GET: the character's voice, what it still needs, and the providers. PUT {"voice": {kind, provider, voice_id,
    recordings, notes}}: save it in character.json (a revision)."""
    from dolly_core.voices import clean_voice
    p = project_for(request, slug)
    store = store_from_env()
    e = _character(p, item, store)
    if e is None:
        return Response(status=status.HTTP_404_NOT_FOUND)
    spec_ = dict(e["spec"]) or {"name": e["name"], "aliases": []}
    if request.method == "GET":
        return Response(_voice_payload(spec_, p.head_revision, p))
    prefix = f"characters/{item}/voice/"
    try:
        v = clean_voice(request.data.get("voice"), prefix)
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    files = files_at(p)
    if any(r not in files for r in v["recordings"]):
        return Response({"detail": "A recording isn't in the project; upload it first."}, status=status.HTTP_400_BAD_REQUEST)
    if spec_.get("voice") == v:
        return Response(_voice_payload(spec_, p.head_revision, p))
    spec_["voice"] = v
    rev = _voice_commit(p, item, spec_, store, request.user, f"Voice for {e['name']}: {v['kind']}")
    p.refresh_from_db()
    return Response(_voice_payload(spec_, rev, p))


@api_view(["POST"])
@parser_classes([MultiPartParser])
def voice_recordings(request, slug, item):
    """Upload recordings (files[]) to characters/<item>/voice/ and add them to the voice (a recorded voice if it had
    none), in one revision."""
    from dolly_core.voices import RECORDING_EXTS
    from .performance import put_upload, safe_name
    p = project_for(request, slug)
    store = store_from_env()
    e = _character(p, item, store)
    if e is None:
        return Response(status=status.HTTP_404_NOT_FOUND)
    ups = request.FILES.getlist("files")
    if not ups or any(not u.name.lower().endswith(RECORDING_EXTS) for u in ups):
        return Response({"detail": "Choose audio files (WAV, MP3, M4A, AAC, AIFF or FLAC)."}, status=status.HTTP_400_BAD_REQUEST)
    put = {f"characters/{item}/voice/{safe_name(u.name)}": put_upload(u) for u in ups}
    spec_ = dict(e["spec"]) or {"name": e["name"], "aliases": []}
    v = dict(spec_.get("voice") or {"kind": "recorded", "provider": "", "voice_id": "", "recordings": [], "notes": ""})
    v["recordings"] = list(dict.fromkeys([*v.get("recordings", []), *put]))
    spec_["voice"] = v
    rev = _voice_commit(p, item, spec_, store, request.user, f"Voice recordings for {e['name']}: {len(put)}", put=put)
    p.refresh_from_db()
    return Response(_voice_payload(spec_, rev, p), status=status.HTTP_201_CREATED)


@api_view(["POST"])
def voice_recording_remove(request, slug, item):
    """{"path"}: remove one recording (the file and its place in the voice), in one revision."""
    p = project_for(request, slug)
    store = store_from_env()
    e = _character(p, item, store)
    path = str(request.data.get("path", ""))
    if e is None or not path.startswith(f"characters/{item}/voice/"):
        return Response(status=status.HTTP_404_NOT_FOUND)
    spec_ = dict(e["spec"])
    v = dict(spec_.get("voice") or {})
    if path not in v.get("recordings", []) and path not in files_at(p):
        return Response(status=status.HTTP_404_NOT_FOUND)
    v["recordings"] = [r for r in v.get("recordings", []) if r != path]
    spec_["voice"] = v
    rev = _voice_commit(p, item, spec_, store, request.user, f"Remove a voice recording from {e['name']}", remove=[path])
    p.refresh_from_db()
    return Response(_voice_payload(spec_, rev, p))


@api_view(["POST"])
def run(request, slug, area, item, what):
    """what = update (agent job with {instructions}) | preview (render + inspect, cached per file version)."""
    kind = KINDS[area]
    p = project_for(request, slug)
    target = f"{AREAS[kind]}/{item}"
    try:
        if what == "update":
            instructions = (request.data.get("instructions") or "").strip()
            if not instructions:
                return Response({"detail": "Say what should change."}, status=status.HTTP_400_BAD_REQUEST)
            provider = request.data.get("provider") or {"kind": "claude_code"}
            if not isinstance(provider, dict) or provider.get("kind") not in AGENTS:
                return Response({"detail": f"agent must be one of {', '.join(AGENTS)}"}, status=status.HTTP_400_BAD_REQUEST)
            provider = {k: provider[k] for k in ("kind", "model", "cost_cap_usd", "steps", "summary") if k in provider}
            control = request.data.get("control") or "scripts"
            if control not in CONTROLS:
                return Response({"detail": f"control must be one of {', '.join(CONTROLS)}"}, status=status.HTTP_400_BAD_REQUEST)
            job = start_job(p, f"agent.{kind}", user=request.user, target=target, provider=provider["kind"],
                            params={"instructions": instructions, "provider": provider, "control": control})
        elif what == "preview":
            job = start_job(p, "derive.preview", user=request.user, target=target)
        else:
            return Response(status=status.HTTP_404_NOT_FOUND)
    except ValueError as e:
        return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def inspect(request, slug, area, item):
    kind = KINDS[area]
    p = project_for(request, slug)
    store = store_from_env()
    e = next((e for e in catalog(p, kind, store) if e["slug"] == item), None)
    if not e or not e["blend_hash"]:
        return Response(status=status.HTTP_404_NOT_FOUND)
    d = DerivedFile.objects.filter(project=p, source_hash=e["blend_hash"], kind="inspect").first()
    if not d:
        return Response(status=status.HTTP_204_NO_CONTENT)
    import json
    return Response(json.loads(store.get_bytes(d.blob)))


@api_view(["GET"])
def blob(request, slug, h):
    """Redirect to a short-lived S3 link for a blob that belongs to this project (a file, a derivative or a preview)."""
    p = project_for(request, slug)
    owned = (RevisionFile.objects.filter(revision__project=p, sha256=h).exists()
             or DerivedFile.objects.filter(project=p, blob=h).exists()
             or ChangesetItem.objects.filter(Q(preview_before=h) | Q(preview_after=h) | Q(new_hash=h) | Q(motion_before=h)
                                             | Q(motion_after=h), changeset__project=p).exists()
             or Render.objects.filter(Q(outputs__mp4=h) | Q(outputs__mov=h) | Q(outputs__poster=h) | Q(outputs__wav=h), project=p).exists()
             or _in_review(p, h) or _in_style_checks(p, h))
    if not owned:
        return Response(status=status.HTTP_404_NOT_FOUND)
    store = store_from_env()
    if request.query_params.get("stream"):
        # for fetch()/XHR (the Draft GLB): same origin, so no S3 CORS rule is needed. Blobs are content-addressed and
        # never change, so the browser may cache them forever.
        from django.http import StreamingHttpResponse
        obj = store.s3.get_object(Bucket=store.bucket, Key=store.blob_key(h))
        resp = StreamingHttpResponse(obj["Body"].iter_chunks(1 << 20), content_type="application/octet-stream")
        resp["Content-Length"] = str(obj["ContentLength"])
        resp["Cache-Control"] = "private, max-age=31536000, immutable"
        return resp
    kinds = {"mp4": "video/mp4", "mov": "video/quicktime", "wav": "audio/wav", "mp3": "audio/mpeg", "m4a": "audio/mp4",
             "json": "application/json", "csv": "text/csv", "png": "image/png", "jpg": "image/jpeg"}
    return HttpResponseRedirect(store.presigned_url(h, content_type=kinds.get(request.query_params.get("as", ""))))


def _in_style_checks(p, h) -> bool:
    from .models import ReferenceStill, StyleComparison
    return (ReferenceStill.objects.filter(project=p, blob=h).exists()
            or StyleComparison.objects.filter(Q(candidate=h) | Q(heat_map=h), reference__project=p).exists())


def _in_review(p, h) -> bool:
    """A review render (videos, stills, expressions) of this project."""
    from .models import Review
    for r in Review.objects.filter(project=p).only("renders"):
        rd = r.renders or {}
        if h in (rd.get("videos") or {}).values() or h in (rd.get("expressions") or {}).values() \
                or any(h in v for v in (rd.get("stills") or {}).values()):
            return True
    return False


# ---------- scenes (phase 4a) ----------
MAX_AUTO_PREPARE = 3


def _scene_entries(p, store, request=None):
    from .services import scene_inputs, scene_source
    files = files_at(p) if p.head_revision else {}
    entries = catalog(p, "scene", store, files)
    sources = {e["slug"]: scene_source(scene_inputs(files, e["slug"])) for e in entries if e["blend"]}
    derived = {(d.source_hash, d.kind): d.blob
               for d in DerivedFile.objects.filter(project=p, source_hash__in=list(sources.values()))}
    running = {j.target for j in Job.objects.filter(project=p, type="derive.scene").exclude(status__in=list(Job.FINISHED))}
    imp = current_import(p)
    script = {str(s.dolly_id): s for s in imp.scenes.all()} if imp else {}
    shot_scene = {sh.slug: str(sh.scene_id) for sh in Shot.objects.filter(project=p)}
    started = 0
    for e in entries:
        t = f"scenes/{e['slug']}"
        src = sources.get(e["slug"])
        e.update(target=t, source=src, thumb=derived.get((src, "thumb")), sheet=derived.get((src, "sheet")),
                 glb=derived.get((src, "glb")))
        e["preparing"] = t in running
        if src and not e["sheet"] and not e["preparing"] and request is not None and started < MAX_AUTO_PREPARE:
            try:                                           # opening Scenes prepares anything not ready (a few at a time)
                start_job(p, "derive.scene", user=request.user, target=t)
                e["preparing"], started = True, started + 1
            except ValueError:
                pass
        links = [x for x in e["spec"].get("script_scenes", []) if isinstance(x, str)]
        if e["slug"] in shot_scene and shot_scene[e["slug"]] not in links:      # a shot file belongs to its shot's scene
            links = [shot_scene[e["slug"]], *links]
        e["script_scenes"] = [{"id": x, "order": script[x].order, "heading": script[x].heading} for x in links if x in script]
        e["status"] = "ready" if e["sheet"] else ("preparing" if e["preparing"] else ("no .blend" if not e["blend"] else "not prepared"))
    return entries, imp


@api_view(["GET"])
def scenes(request, slug):
    """Scenes in screenplay order (the script is the source of truth), each with the scene files linked to it, plus
    any scene files not linked to the script yet."""
    from .shots import elements_of, shot_dict
    p = project_for(request, slug)
    entries, imp = _scene_entries(p, store_from_env(), request)
    script = []
    if imp:
        files = files_at(p)
        by_slug = {e["slug"]: e for e in entries}
        shots = {}
        for sh in Shot.objects.filter(project=p):
            shots.setdefault(str(sh.scene_id), []).append(sh)
        files_for = {}
        for e in entries:
            for link in e["script_scenes"]:
                files_for.setdefault(link["id"], []).append(e["slug"])
        breakdown = running_breakdowns(p)
        # one query each for every shot's pending review and running job (not one request per shot from the page)
        pending = {}
        for it in ChangesetItem.objects.filter(changeset__project=p, state="pending", changeset__target__startswith="scenes/").select_related("changeset"):
            pending[it.changeset.target] = pending.get(it.changeset.target, 0) + 1
        from .models import Render
        latest_render = {}
        for r in Render.objects.filter(project=p).select_related("job").order_by("created"):
            latest_render[r.shot] = r
        jobs_by_target = {}
        for j in Job.objects.filter(project=p, type="agent.shot").order_by("created"):
            jobs_by_target[j.target] = {"id": j.id, "status": j.status, "message": j.last_message, "error": j.error}
        for sc in imp.scenes.prefetch_related("elements"):
            sid = str(sc.dolly_id)
            els = elements_of(sc)
            mine = shots.get(sid, [])
            in_shots = {x.slug for x in mine}
            script.append({"id": sid, "order": sc.order, "heading": sc.heading, "location": sc.location,
                           "time_of_day": sc.time_of_day, "characters": sc.characters,
                           "scene_files": [f for f in files_for.get(sid, []) if f not in in_shots],
                           "shots": [dict(shot_dict(p, sc, x, els, files, by_slug), pending_changes=pending.get(f"scenes/{x.slug}", 0),
                                          job=jobs_by_target.get(f"scenes/{x.slug}"),
                                          render=latest_render.get(x.slug) and render_dict(latest_render[x.slug], by_slug.get(x.slug, {}).get("source")))
                                     for x in mine],
                           "breaking_down": sid in breakdown, "lines": len(els)})
    in_any_shot = set(Shot.objects.filter(project=p).values_list("slug", flat=True))
    unlinked = [e["slug"] for e in entries if not e["script_scenes"] and e["slug"] not in in_any_shot]
    return Response({"items": entries, "script_imported": bool(imp), "script": script, "unlinked": unlinked})


@api_view(["GET"])
def scene_detail(request, slug, item):
    """The scene, its Scene sheet (if prepared) and its linked screenplay scenes with their text."""
    import json as _json
    p = project_for(request, slug)
    store = store_from_env()
    entries, imp = _scene_entries(p, store)
    e = next((x for x in entries if x["slug"] == item), None)
    if not e:
        return Response(status=status.HTTP_404_NOT_FOUND)
    sheet = _json.loads(store.get_bytes(e["sheet"])) if e["sheet"] else None
    script = []
    if imp:
        by_id = {str(s.dolly_id): s for s in imp.scenes.prefetch_related("elements")}
        for link in e["script_scenes"]:
            sc = by_id[link["id"]]
            script.append({"id": link["id"], "order": sc.order, "heading": sc.heading,
                           "elements": [{"type": el.type, "text": el.text} for el in sc.elements.all()]})
    choices = [{"id": str(s.dolly_id), "order": s.order, "heading": s.heading} for s in imp.scenes.all()] if imp else []
    sh = Shot.objects.filter(project=p, slug=item).first()
    shot = sh and {"scene_id": str(sh.scene_id), "start": sh.start, "end": sh.end, "title": sh.title, "size": sh.size,
                   "order": sh.order, "characters": sh.characters}
    return Response({**e, "sheet_data": sheet, "script": script, "script_choices": choices, "shot": shot})


@api_view(["POST"])
def scene_prepare(request, slug, item):
    p = project_for(request, slug)
    try:
        job = start_job(p, "derive.scene", user=request.user, target=f"scenes/{item}")
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["PUT"])
def scene_links(request, slug, item):
    """Link a scene .blend to the screenplay scenes it covers: {"script_scenes": [dolly_id, ...]} (a new revision)."""
    p = project_for(request, slug)
    store = store_from_env()
    e = next((x for x in catalog(p, "scene", store) if x["slug"] == item), None)
    if not e:
        return Response(status=status.HTTP_404_NOT_FOUND)
    ids = request.data.get("script_scenes")
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
        return Response({"detail": "script_scenes must be a list of scene ids"}, status=status.HTTP_400_BAD_REQUEST)
    spec_ = dict(e["spec"], script_scenes=ids[:50])
    rev = save_spec(p, "scene", item, spec_, request.user, store)
    return Response({"revision": rev, "spec": spec_})



@api_view(["POST"])
def scene_apply(request, slug, item):
    """Write pending Scene-workspace edits into the .blend: {"edits": [...], "source": <the version they were made on>}."""
    p = project_for(request, slug)
    try:
        job = start_job(p, "scene.apply_edits", user=request.user, target=f"scenes/{item}",
                        params={"edits": request.data.get("edits"), "source": request.data.get("source")})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def scene_look(request, slug, item):
    """A Look frame: {"camera", "frame", "edits": [...pending], "source"}; the job's result has the PNG."""
    p = project_for(request, slug)
    try:
        job = start_job(p, "render.look", user=request.user, target=f"scenes/{item}",
                        params={k: request.data.get(k) for k in ("camera", "frame", "edits", "source")})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)



# ---------- shots (script scene -> shot list -> shot files) ----------
def running_breakdowns(p) -> set:
    return {j.target.split("/", 1)[1] for j in Job.objects.filter(project=p, type="script.shots").exclude(status__in=list(Job.FINISHED))}


def _script_scene_or_404(p, scene_id):
    from .shots import script_scene
    sc = script_scene(p, scene_id)
    if sc is None:
        from django.http import Http404
        raise Http404("no such script scene")
    return sc


@api_view(["GET", "PUT"])
def scene_shots(request, slug, scene_id):
    """GET: the scene's script lines and its shot list. PUT {"shots": [{start, end, title, size, characters,
    description, slug?}], "approve": bool}: replace the breakdown (shots with files keep their slug). PUT {"approve":
    true, "as_proposed": version}: approve the list as it stands (What changed's Waiting for you), refused (409) when
    it changed since that ``version`` was read."""
    from .shots import approve_as_proposed, breakdown_version, cast_of, elements_of, save_breakdown, shot_dict
    p = project_for(request, slug)
    sc = _script_scene_or_404(p, scene_id)
    if request.method == "PUT" and "as_proposed" in request.data:
        if not request.data.get("approve"):
            return Response({"detail": "as_proposed only approves: send approve: true."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            approve_as_proposed(p, sc, str(request.data.get("as_proposed") or ""), user=request.user)
        except LookupError as err:
            return Response({"detail": str(err)}, status=status.HTTP_409_CONFLICT)
        except ValueError as err:
            return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    elif request.method == "PUT":
        shots = request.data.get("shots")
        if not isinstance(shots, list):
            return Response({"detail": "shots must be a list"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            save_breakdown(p, sc, shots, approve=bool(request.data.get("approve")), user=request.user)
        except (ValueError, TypeError, KeyError) as err:
            return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    els = elements_of(sc)
    files = files_at(p) if p.head_revision else {}
    entries = {e["slug"]: e for e in _scene_entries(p, store_from_env())[0]}
    return Response({"id": str(sc.dolly_id), "order": sc.order, "heading": sc.heading, "elements": els, "cast": cast_of(els),
                     "shots": [shot_dict(p, sc, x, els, files, entries) for x in Shot.objects.filter(project=p, scene_id=sc.dolly_id)],
                     "breaking_down": str(sc.dolly_id) in running_breakdowns(p), "version": breakdown_version(p, sc)})


@api_view(["POST"])
def scene_shots_propose(request, slug, scene_id):
    """Propose a breakdown: {"via": "claude"} (a job; Claude reads the scene) or {"via": "rules"} (instant: cut at the
    script's own shot lines, else at each speaker)."""
    from .shots import propose_rules
    p = project_for(request, slug)
    sc = _script_scene_or_404(p, scene_id)
    if request.data.get("via") == "rules":
        try:
            propose_rules(p, sc)
        except ValueError as err:
            return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"ok": True})
    try:
        job = start_job(p, "script.shots", user=request.user, target=f"script/{sc.dolly_id}")
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def shot_create(request, slug, shot):
    """Create the shot's file with an agent job (Claude Code by default): link the set and the shot's characters, and
    place the characters from the script. Needs the set and every character to exist."""
    p = project_for(request, slug)
    sh = get_object_or_404(Shot, project=p, slug=shot)
    provider = request.data.get("provider") or {"kind": "claude_code"}
    if provider.get("kind") not in AGENTS:
        return Response({"detail": f"provider must be one of {AGENTS}"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        job = start_job(p, "agent.shot", user=request.user, target=f"scenes/{sh.slug}", provider=provider["kind"],
                        params={"shot": sh.id, "instructions": str(request.data.get("instructions", ""))[:4000],
                                "provider": provider})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)



# ---------- style (phase 9) ----------
def _style_payload(p, store):
    from .style import read
    files = files_at(p) if p.head_revision else {}
    d = read(p, store, files)
    hashes = [b["hash"] for b in d["base_models"]]
    from .review import statuses
    import json as _json
    approved = (_json.loads(store.get_bytes(files["style/style.json"])).get("approved_bases") or {}) if "style/style.json" in files else {}
    derived = {(x.source_hash, x.kind): x.blob for x in DerivedFile.objects.filter(project=p, source_hash__in=hashes)}
    running = {j.target for j in Job.objects.filter(project=p, type="derive.preview").exclude(status__in=list(Job.FINISHED))}
    users = {}
    for e in catalog(p, "character", store, files):
        b = e["spec"].get("base")
        if isinstance(b, dict) and b.get("path"):
            users.setdefault(b["path"], []).append(e["name"])
    reviews = statuses(p, {f"style/base/{b['type']}": (b["hash"], (approved.get(b["type"]) or {}).get("hash")) for b in d["base_models"]})
    for b in d["base_models"]:
        b["preview"] = derived.get((b["hash"], "preview"))
        b["previewing"] = f"style/base/{b['type']}" in running
        b["characters"] = users.get(b["path"], [])
        b["review"] = reviews[f"style/base/{b['type']}"]
    from projects.models import Project
    d["clone_sources"] = [{"slug": x.slug, "title": x.title} for x in Project.objects.filter(org=p.org).exclude(slug=p.slug).order_by("title")
                          if x.head_revision and any(k.startswith("style/") for k in files_at(x))]
    return d


@api_view(["GET", "PUT"])
def style_view(request, slug):
    """GET: the style. PUT {"style": {name, palette, rules}?, "guide": str?}: save (a revision)."""
    from .style import save as save_style
    p = project_for(request, slug)
    store = store_from_env()
    if request.method == "PUT":
        try:
            save_style(p, store, request.user, style=request.data.get("style"), guide=request.data.get("guide"), message="Edit style")
        except (ValueError, TypeError, AttributeError) as err:
            return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        p.refresh_from_db()
    return Response(_style_payload(p, store))


@api_view(["POST"])
@parser_classes([MultiPartParser])
def style_base_upload(request, slug):
    """Add or replace a base model: multipart {type: "adult", file: <.blend>}. Its preview renders right after."""
    from .style import put_upload, save as save_style
    p = project_for(request, slug)
    store = store_from_env()
    type_ = slugify(request.data.get("type", ""))
    f = request.FILES.get("file")
    if not type_ or not f or not f.name.endswith(".blend"):
        return Response({"detail": "Give the base model a name and a .blend file."}, status=status.HTTP_400_BAD_REQUEST)
    h = put_upload(store, f)
    save_style(p, store, request.user, put={f"style/base/{type_}.blend": h}, message=f"Base model: {type_}")
    p.refresh_from_db()
    try:
        start_job(p, "derive.preview", user=request.user, target=f"style/base/{type_}")
    except ValueError:
        pass
    return Response(_style_payload(p, store), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@parser_classes([MultiPartParser])
def style_ref_upload(request, slug):
    """Add reference images: multipart files[]=<image>."""
    from .style import put_upload, save as save_style
    p = project_for(request, slug)
    store = store_from_env()
    put = {}
    for f in request.FILES.getlist("files"):
        name = re.sub(r"[^A-Za-z0-9._ -]", "_", f.name)[:120]
        if not name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            return Response({"detail": f"{f.name}: only PNG, JPEG or WebP images."}, status=status.HTTP_400_BAD_REQUEST)
        put[f"style/refs/{name}"] = put_upload(store, f)
    if not put:
        return Response({"detail": "Choose one or more images."}, status=status.HTTP_400_BAD_REQUEST)
    save_style(p, store, request.user, put=put, message=f"Reference images: {len(put)}")
    p.refresh_from_db()
    return Response(_style_payload(p, store), status=status.HTTP_201_CREATED)


@api_view(["POST"])
def style_remove(request, slug):
    """{"path": "style/refs/x.png" | "style/base/adult.blend"}: remove one style file (a revision)."""
    from .style import save as save_style
    p = project_for(request, slug)
    store = store_from_env()
    path = str(request.data.get("path", ""))
    if not path.startswith(("style/refs/", "style/base/")) or path not in (files_at(p) if p.head_revision else {}):
        return Response({"detail": "No such style file."}, status=status.HTTP_400_BAD_REQUEST)
    save_style(p, store, request.user, remove=[path], message=f"Remove {path}")
    p.refresh_from_db()
    return Response(_style_payload(p, store))


@api_view(["POST"])
def style_clone(request, slug):
    """{"from": "<project slug>"}: replace this project's style with a deep copy of that project's."""
    from projects.models import Project
    from .style import clone
    p = project_for(request, slug)
    store = store_from_env()
    src = Project.objects.filter(org=p.org, slug=request.data.get("from")).first()
    if src is None or src.slug == p.slug:
        return Response({"detail": "Choose another project in your studio."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        clone(p, src, store, request.user)
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    p.refresh_from_db()
    return Response(_style_payload(p, store))


@api_view(["POST"])
def from_base(request, slug, item):
    """Create characters/<item>/<item>.blend from a base model: {"base": "adult", "name"?}. A short CPU job copies the
    base into Dolly's character-file convention; characters copy their base (they don't link it) and record which
    version they came from, for Rebase later."""
    p = project_for(request, slug)
    entry = next((e for e in catalog(p, "character", store_from_env()) if e["slug"] == item), None)
    name = (entry or {}).get("name") or str(request.data.get("name") or "").strip() or None
    try:
        job = start_job(p, "character.from_base", user=request.user, target=f"characters/{item}",
                        params={"base": str(request.data.get("base", "")), "name": name})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def rebase(request, slug, item):
    """Bring a newer base model into a character: an agent job whose result you review like any other change."""
    p = project_for(request, slug)
    store = store_from_env()
    files = files_at(p)
    entry = next((e for e in catalog(p, "character", store, files) if e["slug"] == item), None)
    base = (entry or {}).get("spec", {}).get("base") or {}
    now = files.get(base.get("path", ""))
    if not entry or not entry["blend"] or not now:
        return Response({"detail": "This character wasn't created from a base model that still exists."}, status=status.HTTP_400_BAD_REQUEST)
    if now == base.get("hash"):
        return Response({"detail": "The base model hasn't changed since this character was made."}, status=status.HTTP_400_BAD_REQUEST)
    provider = request.data.get("provider") or {"kind": "claude_code"}
    try:
        job = start_job(p, "agent.character", user=request.user, target=f"characters/{item}", provider=provider.get("kind", ""),
                        params={"provider": provider, "rebase_to": now, "instructions": ""})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


# ---------- shot performance: dialogue audio, face takes, body reference (DOLLY.md 4e) ----------
def _shot_sheet(p, shot, latest=True):
    import json as _json
    from .services import scene_inputs, scene_source
    files = files_at(p) if p.head_revision else {}
    d = DerivedFile.objects.filter(project=p, source_hash=scene_source(scene_inputs(files, shot)), kind="sheet").first()
    if d is None and latest:                                 # re-preparing after a change: the last version's sheet
        d = (DerivedFile.objects.filter(project=p, kind="sheet", job__target=f"scenes/{shot}").order_by("-created").first())
    return _json.loads(store_from_env().get_bytes(d.blob)) if d else None


def _perf_payload(p, shot):
    from .performance import read
    d = read(p, shot)
    jobs = {}
    for j in Job.objects.filter(project=p, type__startswith="perf.", target__startswith=f"scenes/{shot}").order_by("created"):
        key = (j.params or {}).get("item")
        jobs.setdefault(key, []).append({"id": j.id, "type": j.type, "status": j.status, "message": j.last_message, "error": j.error})
    files = files_at(p) if p.head_revision else {}
    applied_jobs = [a["job"] for it in d["items"] for a in it.get("applied", [])]
    states = {}                                           # job -> its change's state (pending, approved, rejected, conflict)
    for ci in ChangesetItem.objects.filter(changeset__job_id__in=applied_jobs).select_related("changeset"):
        states[ci.changeset.job_id] = ci.state
    for it in d["items"]:
        it["jobs"] = jobs.get(it["id"], [])[-4:]
        it["blobs"] = {k: files.get(v) for k, v in it["files"].items() if v}
        it["applied"] = [dict(a, state=states.get(a["job"], "pending")) for a in it.get("applied", [])]
    sheet = _shot_sheet(p, shot)
    from .timing import fit, needs_reapply, propose_start
    for it in d["items"]:
        if it["kind"] == "audio":                         # how the take sits in the shot's frames (timing.py)
            it["fit"] = {k: v for k, v in fit(it, sheet, shot).items() if k in ("state", "message", "speech", "shot_seconds")}
            it["start_proposal"] = propose_start(it, sheet)   # a proposal: only Approve moves the take
            it["reapply"] = needs_reapply(it)
    chars = [{"collection": c["collection"], "name": c["name"]} for c in (sheet or {}).get("characters", [])]
    return {"items": d["items"], "characters": chars, "fps": (sheet or {}).get("fps", 24)}


@api_view(["GET"])
def performance(request, slug, shot):
    return Response(_perf_payload(project_for(request, slug), shot))


@api_view(["POST"])
@parser_classes([MultiPartParser])
def performance_upload(request, slug, shot, kind):
    """kind = audio (one audio file) | face (Live Link Face: the .csv, plus its .mov and take.json if you have them) |
    reference (a video of the performance). Multipart: files[], character (its CHAR collection), start_frame."""
    import json as _json
    from .performance import AUDIO, VIDEO, folder, new_id, put_upload, read, safe_name, write
    p = project_for(request, slug)
    if f"scenes/{shot}/{shot}.blend" not in (files_at(p) if p.head_revision else {}):
        return Response({"detail": f"{shot} has no shot file yet."}, status=status.HTTP_400_BAD_REQUEST)
    sheet = _shot_sheet(p, shot)
    chars = {c["collection"]: c["name"] for c in (sheet or {}).get("characters", [])}
    character = request.data.get("character", "")
    if character not in chars:
        return Response({"detail": "Choose a character in this shot."}, status=status.HTTP_400_BAD_REQUEST)
    ups = request.FILES.getlist("files")
    by = lambda exts: next((u for u in ups if u.name.lower().endswith(exts)), None)
    if kind == "audio" and not by(AUDIO):
        return Response({"detail": "Choose an audio file (WAV, MP3, M4A, AAC or AIFF)."}, status=status.HTTP_400_BAD_REQUEST)
    if kind == "face" and not by((".csv",)):
        return Response({"detail": "Choose the take's .csv from Live Link Face (and its .mov to watch it in Dolly)."}, status=status.HTTP_400_BAD_REQUEST)
    if kind == "reference" and not by(VIDEO):
        return Response({"detail": "Choose a video (MOV or MP4)."}, status=status.HTTP_400_BAD_REQUEST)
    if kind not in ("audio", "face", "reference"):
        return Response(status=status.HTTP_404_NOT_FOUND)
    id_ = new_id()
    base = folder(shot, kind, id_)
    put, fl, info = {}, {}, {}
    for u in ups:
        n = u.name.lower()
        role = ("source" if kind == "audio" and n.endswith(AUDIO) else "csv" if n.endswith(".csv") else
                "video" if n.endswith(VIDEO) else "take" if n.endswith(".json") else None)
        if role is None or role in fl:
            continue
        path = f"{base}/{safe_name(u.name)}"
        put[path] = put_upload(u)
        fl[role] = path
        if role == "take":
            try:
                u.seek(0)
                info["take_fps"] = float(_json.loads(u.read()).get("videoTargetFrameRate", 60))
            except Exception:                                # noqa: BLE001 (optional metadata)
                pass
    main = fl.get("source") or fl.get("csv") or fl.get("video")
    d = read(p, shot)
    it = {"id": id_, "kind": kind, "name": main.rsplit("/", 1)[1], "character": character, "character_name": chars[character],
          "start_frame": int(request.data.get("start_frame") or 1), "files": fl, "transcript": None, "info": info}
    d["items"].append(it)
    write(p, shot, d, request.user, f"{kind.title()} for {shot}: {it['name']}", put=put)
    p.refresh_from_db()
    params = {"shot": shot, "item": id_}
    t = f"scenes/{shot}/performance/{id_}"
    try:
        if kind == "audio":
            start_job(p, "perf.transcribe", user=request.user, target=t, params=params)
        if "video" in fl:
            start_job(p, "perf.prepare", user=request.user, target=t, params=dict(params))
        if kind == "reference":
            start_job(p, "perf.capture", user=request.user, target=t, params=dict(params))
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_perf_payload(p, shot), status=status.HTTP_201_CREATED)


@api_view(["POST"])
def performance_apply(request, slug, shot, item):
    """Lip sync from an audio item, or a face take, onto its character: {start_frame?, head?, include_audio?}."""
    p = project_for(request, slug)
    params = {"shot": shot, "item": item, **{k: request.data[k] for k in ("start_frame", "head", "include_audio", "gains") if k in request.data}}
    try:
        job = start_job(p, "perf.apply", user=request.user, target=f"scenes/{shot}", params=params)
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def performance_start(request, slug, shot, item):
    """Approve the proposed start frame for a dialogue take (timing.propose_start): POST {"start_frame": the frame
    proposed}. Writes the take's start_frame as a revision; applied lip sync stays where it was until applied again.
    Refused when the proposal changed (the take, the shot or its sheet did) since it was shown."""
    from .performance import item as find, write
    from .timing import propose_start
    p = project_for(request, slug)
    d = _perf_payload(p, shot)
    it = next((x for x in d["items"] if x["id"] == item), None)
    if it is None:
        return Response(status=status.HTTP_404_NOT_FOUND)
    prop = propose_start(it, _shot_sheet(p, shot))
    try:
        asked = int(request.data.get("start_frame"))
    except (TypeError, ValueError):
        return Response({"detail": "Send the start frame you approve."}, status=status.HTTP_400_BAD_REQUEST)
    if prop is None or prop["start_frame"] != asked:
        return Response({"detail": "The proposal changed since you looked: check the take's timing again."}, status=status.HTTP_409_CONFLICT)
    from .performance import read
    spec = read(p, shot)
    raw = find(spec, item)
    was = int(raw.get("start_frame") or 1)
    raw["start_frame"] = asked
    write(p, shot, spec, request.user, f"Start {raw['name']} at frame {asked} in {shot} (was {was})")
    p.refresh_from_db()
    out = _perf_payload(p, shot)
    out["note"] = (f"{raw['name']} now starts at frame {asked}. Its lip sync was applied at frame {prop['from']}: "
                   f"apply it again to move it." if raw.get("applied") else f"{raw['name']} now starts at frame {asked}.")
    return Response(out)


@api_view(["POST"])
def shot_eyes(request, slug, shot):
    """POST {"character": its CHAR collection}: propose blinks and eye movement for a character in this shot, layered
    over its face (dolly_core.eyes; a change to review)."""
    p = project_for(request, slug)
    if f"scenes/{shot}/{shot}.blend" not in (files_at(p) if p.head_revision else {}):
        return Response({"detail": f"{shot} has no shot file yet."}, status=status.HTTP_400_BAD_REQUEST)
    chars = {c["collection"]: c["name"] for c in (_shot_sheet(p, shot) or {}).get("characters", [])}
    character = request.data.get("character", "")
    if character not in chars:
        return Response({"detail": "Choose a character in this shot."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        job = start_job(p, "perf.eyes", user=request.user, target=f"scenes/{shot}",
                        params={"shot": shot, "character": character, "character_name": chars[character]})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def performance_retarget(request, slug, shot, item):
    """Make keyframes from a body reference's capture (a proposal comes later, when you apply them). Optional body
    {"trim": [first, last] (captured frames), "smoothing": 0-3 (1 = default), "foot_lock": bool, "hands_off_body": bool,
    "toes_clear": bool}: technical
    settings for the transfer, checked here (dolly_core.retarget.tuning) and recorded with the keys."""
    from dolly_core.retarget import tuning
    p = project_for(request, slug)
    body = request.data if isinstance(request.data, dict) else {}
    try:
        options = tuning({k: body.get(k) for k in ("trim", "smoothing", "foot_lock", "hands_off_body", "toes_clear")})
        job = start_job(p, "perf.retarget", user=request.user, target=f"scenes/{shot}/performance/{item}",
                        params={"shot": shot, "item": item, "options": options})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
def performance_remove(request, slug, shot, item):
    """Remove an item from the list and its files from the project (applied keys in the shot stay)."""
    from .performance import item as find, read, write
    p = project_for(request, slug)
    d = read(p, shot)
    it = find(d, item)
    if it is None:
        return Response(status=status.HTTP_404_NOT_FOUND)
    d["items"] = [x for x in d["items"] if x["id"] != item]
    prefix = f"scenes/{shot}/performance/{it['kind']}/{item}/"
    write(p, shot, d, request.user, f"Remove {it['name']} from {shot}", remove=tuple(x for x in files_at(p) if x.startswith(prefix)))
    p.refresh_from_db()
    return Response(_perf_payload(p, shot))


# ---------- rendering and export to DaVinci Resolve ----------
def render_dict(r, current_source=None):
    from .models import Render  # noqa: F401
    j = r.job
    st = j.status if j else "failed"
    return {"id": r.id, "shot": r.shot, "quality": r.quality, "first": r.first, "last": r.last, "fps": r.fps,
            "status": "done" if r.outputs.get("mov") else st, "progress": j.progress if j else None,
            "message": j.last_message if j else "", "error": j.error if j else "", "job": j.id if j else None,
            "outputs": r.outputs, "created": r.created, "stale": current_source is not None and r.source != current_source,
            "on_twos": r.on_twos}


def _start_render(p, user, shot, quality, on_twos=None):
    """on_twos: True/False from the Render checkbox, or None for Style's setting."""
    from .models import Render
    params = {"quality": quality} if on_twos is None else {"quality": quality, "on_twos": on_twos}
    job = start_job(p, "render.shot", user=user, target=f"scenes/{shot}", params=params)
    pr = job.params
    return Render.objects.create(project=p, shot=shot, quality=quality, source=pr["source"], first=pr["first"], last=pr["last"],
                                 fps=pr["fps"], job=job, on_twos=pr["on_twos"])


def _current_source(p, shot):
    from .services import scene_inputs, scene_source
    return scene_source(scene_inputs(files_at(p) if p.head_revision else {}, shot))


@api_view(["GET", "POST"])
def shot_renders(request, slug, shot):
    """GET: this shot's renders, newest first. POST {"quality": "preview" | "final"}: render it."""
    from .models import Render
    p = project_for(request, slug)
    if request.method == "POST":
        try:
            _start_render(p, request.user, shot, request.data.get("quality", "preview"), request.data.get("on_twos"))
        except ValueError as err:
            return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    src = _current_source(p, shot)
    return Response([render_dict(r, src) for r in Render.objects.filter(project=p, shot=shot).select_related("job")[:20]],
                    status=status.HTTP_201_CREATED if request.method == "POST" else status.HTTP_200_OK)


def _scene_shots_with_files(p, scene_id):
    files = files_at(p) if p.head_revision else {}
    return [sh for sh in Shot.objects.filter(project=p, scene_id=scene_id).order_by("order")
            if f"scenes/{sh.slug}/{sh.slug}.blend" in files]


@api_view(["POST"])
def scene_render(request, slug, scene_id):
    """Render every shot of a script scene that has a file: {"quality", "only_missing": true} (skip shots whose
    current version already has a render of that quality)."""
    from .models import Render
    p = project_for(request, slug)
    quality = request.data.get("quality", "preview")
    started, skipped = [], []
    for sh in _scene_shots_with_files(p, scene_id):
        src = _current_source(p, sh.slug)
        have = Render.objects.filter(project=p, shot=sh.slug, quality=quality, source=src).exclude(job__status="failed").exists()
        if request.data.get("only_missing", True) and have:
            skipped.append(sh.slug)
            continue
        try:
            _start_render(p, request.user, sh.slug, quality, request.data.get("on_twos"))
            started.append(sh.slug)
        except ValueError as err:
            skipped.append(f"{sh.slug} ({err})")
    return Response({"started": started, "skipped": skipped}, status=status.HTTP_201_CREATED)


def best_render(p, shot):
    """For an edit: the newest Final render of the shot's current version, else its newest Final, else its newest
    Preview (renders that finished)."""
    from .models import Render
    src = _current_source(p, shot)
    done = [r for r in Render.objects.filter(project=p, shot=shot).select_related("job") if r.outputs.get("mov")]
    for test in (lambda r: r.quality == "final" and r.source == src, lambda r: r.quality == "final",
                 lambda r: r.source == src, lambda r: True):
        r = next((x for x in done if test(x)), None)
        if r:
            return r, src
    return None, src


@api_view(["GET"])
def scene_export(request, slug, scene_id):
    """What an export to DaVinci Resolve contains: the scene's shots in order, each with its best render (a signed
    download URL for its ProRes .mov). The Mac helper downloads them and writes the timeline files."""
    from .shots import script_scene
    p = project_for(request, slug)
    sc = script_scene(p, scene_id)
    if sc is None:
        return Response(status=status.HTTP_404_NOT_FOUND)
    store = store_from_env()
    shots, missing = [], []
    for sh in Shot.objects.filter(project=p, scene_id=scene_id).order_by("order"):
        r, src = best_render(p, sh.slug)
        if r is None:
            missing.append(sh.slug)
            continue
        shots.append({"slug": sh.slug, "title": sh.title, "order": sh.order, "quality": r.quality, "stale": r.source != src,
                      "first": r.first, "last": r.last, "frames": r.last - r.first + 1, "fps": r.fps,
                      "mov": r.outputs["mov"], "url": store.presigned_url(r.outputs["mov"], seconds=7200, content_type="video/quicktime"),
                      "has_audio": bool(r.outputs.get("wav")), "width": r.outputs.get("width"), "height": r.outputs.get("height")})
    fps = shots[0]["fps"] if shots else 24
    return Response({"project": p.slug, "title": p.title, "scene": {"id": str(sc.dolly_id), "order": sc.order, "heading": sc.heading},
                     "fps": fps, "shots": shots, "missing": missing})


# ---------- character review (base models first) ----------
REVIEW_TARGET = re.compile(r"^(style/base|characters)/[-\w]+$")


def review_dict(r):
    rj, aj = r.render_job, r.ai_job
    state = ("approved" if r.approved_at else "reviewed" if r.ai.get("verdict") else
             "failed" if (rj and rj.status == "failed") or (aj and aj.status == "failed") else
             "reviewing" if aj else "rendering")
    return {"id": r.id, "target": r.target, "blend_hash": r.blend_hash, "notes": r.notes, "renders": r.renders, "ai": r.ai,
            "state": state, "created": r.created, "approved_by": r.approved_by.username if r.approved_by else None,
            "approved_at": r.approved_at, "error": (rj.error if rj and rj.status == "failed" else "") or (aj.error if aj and aj.status == "failed" else ""),
            "message": (aj.last_message if aj else rj.last_message if rj else ""), "progress": (aj or rj).progress if (aj or rj) else None,
            "item": r.item_id, "fix_of": r.fix_of_id,
            "refs_used": (aj.params or {}).get("refs") if aj else None}    # the reference images its AI review was given


@api_view(["GET", "POST"])
def reviews(request, slug):
    """GET ?target=style/base/adult: its reviews, newest first, and whether the current version is reviewed; the
    reference images a review is judged against (``refs``; each review's ``refs_used``: those its AI review was given).
    POST {"target", "notes"?}: review the current version (renders, then the AI review)."""
    from .models import Review
    from .review import blend_of
    p = project_for(request, slug)
    target = request.data.get("target") if request.method == "POST" else request.query_params.get("target", "")
    if not REVIEW_TARGET.match(target or ""):
        return Response({"detail": "target is style/base/<type> or characters/<slug>"}, status=status.HTTP_400_BAD_REQUEST)
    if request.method == "POST":
        try:
            job = start_job(p, "review.render", user=request.user, target=target)
        except ValueError as err:
            return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        Review.objects.create(project=p, target=target, blend_hash=job.params["blend_hash"], notes=str(request.data.get("notes", ""))[:2000],
                              render_job=job)
    files = files_at(p) if p.head_revision else {}
    current = files.get(blend_of(target))
    from .review import _versions, issue_ages, issue_changes
    reviews = list(Review.objects.filter(project=p, target=target).select_related("render_job", "ai_job", "approved_by", "fix_of")[:20])
    ages = issue_ages(reviews, _versions(p, target))
    rows = [dict(review_dict(r), current=r.blend_hash == current, issue_changes=issue_changes(r), issue_age=ages[r.id])
            for r in reviews]
    from .review import history, refs_listed, rounds_of
    return Response({"target": target, "current": current, "reviews": rows, "history": history(p, target, current),
                     "refs": refs_listed(files, target),
                     "rounds": rounds_of(p, target)},
                    status=status.HTTP_201_CREATED if request.method == "POST" else status.HTTP_200_OK)


@api_view(["POST"])
def motion_tests(request, slug):
    """POST {"target": style/base/<type> | characters/<slug>}: propose a turn in place and a talk on its rig, next to
    its walk (a change to review)."""
    p = project_for(request, slug)
    target = request.data.get("target") or ""
    if not REVIEW_TARGET.match(target):
        return Response({"detail": "target is style/base/<type> or characters/<slug>"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        job = start_job(p, "character.motion_tests", user=request.user, target=target)
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def review_approve(request, slug, review_id):
    from .models import Review
    from .review import approve
    p = project_for(request, slug)
    r = get_object_or_404(Review, project=p, pk=review_id)
    try:
        rev = approve(r, request.user)
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_409_CONFLICT)
    return Response({"revision": rev, "review": review_dict(r)})


@api_view(["POST"])
def review_fix(request, slug, review_id):
    """{"issues": [indexes], "extra"?, "provider"?}: an agent job that fixes the chosen issues (a change you review)."""
    from .models import Review
    from .review import fix_instructions
    p = project_for(request, slug)
    r = get_object_or_404(Review, project=p, pk=review_id)
    try:
        text = fix_instructions(r, [int(i) for i in request.data.get("issues", [])], str(request.data.get("extra", "")))
        provider = request.data.get("provider") or {"kind": "claude_code"}
        job = start_job(p, "agent.character", user=request.user, target=r.target, provider=provider.get("kind", ""),
                        params={"instructions": text, "provider": provider, "review": r.id})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def review_rounds(request, slug, review_id):
    """{"focus": [aspects], "rounds"?: 3, "cap"?: {"gpu_minutes", "usage_usd"}, "provider"?}: fix rounds from this
    review, on Modal with nothing needed from the Mac. Each round arrives as a change with its own review."""
    from .models import Review
    p = project_for(request, slug)
    r = get_object_or_404(Review, project=p, pk=review_id)
    provider = request.data.get("provider") or {"kind": "claude_code"}
    try:
        job = start_job(p, "character.rounds", user=request.user, target=r.target, provider=provider.get("kind", ""),
                        params={"review": r.id, "focus": list(request.data.get("focus") or []),
                                "rounds": request.data.get("rounds") or 3, "cap": request.data.get("cap") or {},
                                "provider": provider})
    except (ValueError, TypeError) as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


# ---------- version history (characters, sets, base models, shots) ----------
VERSIONED = re.compile(r"^(scenes|characters|settings)/([-\w]+)/\2\.blend$|^style/base/[-\w]+\.blend$")


def _refresh_after_restore(p, user, path):
    area, slug = path.split("/")[0], path.split("/")[1]
    try:
        if area == "scenes":
            start_job(p, "derive.scene", user=user, target=f"scenes/{slug}")
        elif area in ("characters", "settings"):
            start_job(p, "derive.preview", user=user, target=f"{area}/{slug}")
        else:
            start_job(p, "derive.preview", user=user, target=path[:-len(".blend")])
    except ValueError:
        pass


@api_view(["GET"])
def file_versions(request, slug):
    """?path=characters/viktor/viktor.blend: its last 10 versions, newest first, each with its preview (if rendered),
    its latest review verdict and whether that version was approved."""
    from .models import Review
    from .versions import versions
    p = project_for(request, slug)
    path = request.query_params.get("path", "")
    if not VERSIONED.match(path):
        return Response({"detail": "Versions are kept for shot, character, set and base-model .blend files."}, status=status.HTTP_400_BAD_REQUEST)
    vs = versions(p, path)
    hashes = [v["hash"] for v in vs]
    previews = {d.source_hash: d.blob for d in DerivedFile.objects.filter(project=p, source_hash__in=hashes, kind="preview")}
    target = path[:-len(".blend")] if path.startswith("style/") else "/".join(path.split("/")[:2])
    reviews = {}
    for r in Review.objects.filter(project=p, target=target, blend_hash__in=hashes).order_by("created"):
        cur = reviews.setdefault(r.blend_hash, {"verdict": None, "approved": False, "review": None})
        cur["verdict"] = r.ai.get("verdict") or cur["verdict"]
        cur["approved"] = cur["approved"] or bool(r.approved_at)
        cur["review"] = r.id
    for v in vs:
        v["preview"] = previews.get(v["hash"])
        v.update(reviews.get(v["hash"], {"verdict": None, "approved": False, "review": None}))
    return Response({"path": path, "versions": vs})


@api_view(["POST"])
def file_restore(request, slug):
    """{"path", "hash"}: make that earlier version current again (a new revision; restoring is reversible)."""
    from .versions import restore
    p = project_for(request, slug)
    path, h = str(request.data.get("path", "")), str(request.data.get("hash", ""))
    if not VERSIONED.match(path):
        return Response({"detail": "Bad path."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        rev = restore(p, path, h, request.user)
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    p.refresh_from_db()
    _refresh_after_restore(p, request.user, path)
    return Response({"revision": rev})


@api_view(["POST"])
def version_preview(request, slug):
    """{"path", "hash"}: render a preview of an earlier version of a character, set or base model (cached by hash)."""
    p = project_for(request, slug)
    path, h = str(request.data.get("path", "")), str(request.data.get("hash", ""))
    if not VERSIONED.match(path) or path.startswith("scenes/"):
        return Response({"detail": "Previews of old versions are for characters, sets and base models."}, status=status.HTTP_400_BAD_REQUEST)
    target = path[:-len(".blend")] if path.startswith("style/") else "/".join(path.split("/")[:2])
    try:
        job = start_job(p, "derive.preview", user=request.user, target=target, params={"version": h})
    except ValueError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def review_board(request, slug):
    """Every shot of every scene, in script order: latest render, status (no_file, needs_review, ready, rendered) and
    pending approvals. Filter on the page; this returns everything."""
    from .board import board
    return Response(board(project_for(request, slug)))


@api_view(["GET"])
def activity(request, slug):
    """What changed in the last ?hours=24 (1 to 720): revisions, approvals, renders, agent and review work, script
    imports."""
    import datetime as dt
    from django.utils import timezone
    from .activity import since
    try:
        hours = max(1, min(720, int(request.query_params.get("hours", 24))))
    except ValueError:
        return Response({"detail": "hours is a whole number"}, status=status.HTTP_400_BAD_REQUEST)
    return Response(dict(since(project_for(request, slug), timezone.now() - dt.timedelta(hours=hours)), hours=hours))


@api_view(["GET"])
def waiting_for_you(request, slug):
    """Everything waiting for the filmmaker's answer (production.waiting): changes to review, proposed start frames,
    proposed shots, characters and sets the script needs, open notes. Read-only."""
    from .waiting import waiting
    return Response(waiting(project_for(request, slug)))


@api_view(["GET"])
def continuity(request, slug):
    """Continuity issues across each scene's shots (?scene=<id> for one): wardrobe, presence, time of day, screen direction,
    positions, props, dialogue timing; each tagged ``new`` when it came in over the last day. Report only."""
    from .continuity import check, mark_new
    p, store = project_for(request, slug), store_from_env()
    return Response(mark_new(p, store, check(p, store, request.query_params.get("scene") or None)))


# ---------- golden-image style checks (dolly_core.stylecheck) ----------
REFERENCE_TARGET = re.compile(r"^(characters|settings)/[-\w]+$|^style/base/[-\w]+$")
VIEW = re.compile(r"^[a-z0-9_]{1,60}$")


def reference_dict(r):
    last = r.comparisons.first()
    return {"id": r.id, "target": r.target, "view": r.view, "blob": r.blob, "width": r.width, "height": r.height,
            "source_hash": r.source_hash, "notes": r.notes, "approved_by": r.approved_by.username if r.approved_by else None,
            "created": r.created, "retired_at": r.retired_at, "comparisons": r.comparisons.count(),
            "latest": last and comparison_dict(last)}


def comparison_dict(c):
    return {"id": c.id, "reference": c.reference_id, "candidate": c.candidate, "source_hash": c.source_hash, "metrics": c.metrics,
            "heat_map": c.heat_map, "created": c.created, "by": c.created_by.username if c.created_by else None}


def _png_upload(request):
    """The uploaded PNG ("file"), or a PNG already in the project ("blob": its hash). Returns (bytes, hash) or raises."""
    from dolly_core import png
    store = store_from_env()
    if request.FILES.get("file"):
        data = request.FILES["file"].read()
        png.read(data)                                        # refuse anything that isn't a PNG we can compare
        return data, store.put_bytes(data)
    h = str(request.data.get("blob", ""))
    p = project_for(request, request.resolver_match.kwargs["slug"])
    if not h or not RevisionFile.objects.filter(revision__project=p, sha256=h).exists():
        raise ValueError("Upload a PNG, or give the hash of a PNG in the project.")
    data = store.get_bytes(h)
    png.read(data)
    return data, h


@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, JSONParser])
def references(request, slug):
    """GET ?target=: the approved reference stills (?all=1 includes retired ones). POST multipart {target, view, file,
    source_hash?, notes?}: approve a still as the reference for that view (the previous one is retired)."""
    from django.db import transaction
    from django.utils import timezone
    from dolly_core import png
    from .models import ReferenceStill
    p = project_for(request, slug)
    if request.method == "POST":
        target, view = str(request.data.get("target", "")), str(request.data.get("view", "")).strip().lower()
        if not REFERENCE_TARGET.match(target) or not VIEW.match(view):
            return Response({"detail": "target is characters/<slug>, settings/<slug> or style/base/<type>; view is a short name like three_quarter"},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            data, h = _png_upload(request)
        except (ValueError, png.PNGError) as err:
            return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        img = png.read(data)
        with transaction.atomic():
            ReferenceStill.objects.filter(project=p, target=target, view=view, retired_at__isnull=True).update(retired_at=timezone.now())
            r = ReferenceStill.objects.create(project=p, target=target, view=view, blob=h, height=img.shape[0], width=img.shape[1],
                                              source_hash=str(request.data.get("source_hash", ""))[:64],
                                              notes=str(request.data.get("notes", ""))[:2000], approved_by=request.user)
        return Response(reference_dict(r), status=status.HTTP_201_CREATED)
    qs = ReferenceStill.objects.filter(project=p).select_related("approved_by").prefetch_related("comparisons")
    if t := request.query_params.get("target"):
        qs = qs.filter(target=t)
    if not request.query_params.get("all"):
        qs = qs.filter(retired_at__isnull=True)
    return Response([reference_dict(r) for r in qs])


@api_view(["DELETE"])
def reference_retire(request, slug, ref_id):
    from django.utils import timezone
    from .models import ReferenceStill
    p = project_for(request, slug)
    r = get_object_or_404(ReferenceStill, project=p, pk=ref_id)
    if not r.retired_at:
        r.retired_at = timezone.now()
        r.save(update_fields=["retired_at"])
    return Response(reference_dict(r))


@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, JSONParser])
def reference_compare(request, slug, ref_id):
    """GET: this reference's comparisons, newest first. POST {file | blob, source_hash?}: compare a still with it
    (scores and a heat map; report only)."""
    from dolly_core import png
    from dolly_core.stylecheck import compare
    from .models import ReferenceStill, StyleComparison
    p = project_for(request, slug)
    r = get_object_or_404(ReferenceStill, project=p, pk=ref_id)
    if request.method == "GET":
        return Response([comparison_dict(c) for c in r.comparisons.select_related("created_by")[:50]])
    try:
        data, h = _png_upload(request)
    except (ValueError, png.PNGError) as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    store = store_from_env()
    metrics, heat = compare(store.get_bytes(r.blob), data)
    c = StyleComparison.objects.create(reference=r, candidate=h, source_hash=str(request.data.get("source_hash", ""))[:64],
                                       metrics=metrics, heat_map=store.put_bytes(heat), created_by=request.user)
    return Response(comparison_dict(c), status=status.HTTP_201_CREATED)


# ---------- Approved and Latest versions (production.latest) ----------
@api_view(["GET"])
def versions_of(request, slug):
    """GET ?target=style/base/<type>: the Approved version (the file now) and the Latest (newest pending proposal)."""
    from .latest import versions
    p = project_for(request, slug)
    target = request.query_params.get("target", "")
    if not REVIEW_TARGET.match(target):
        return Response({"detail": "target is style/base/<type> or characters/<slug>"}, status=status.HTTP_400_BAD_REQUEST)
    return Response(dict(versions(p, target), target=target))


@api_view(["POST"])
def versions_approve(request, slug):
    """POST {"target", "item"}: make the Latest version the Approved one (and its look, if its review is done)."""
    from .latest import approve_latest, versions
    p = project_for(request, slug)
    target = request.data.get("target") or ""
    if not REVIEW_TARGET.match(target):
        return Response({"detail": "target is style/base/<type> or characters/<slug>"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        item = approve_latest(p, target, int(request.data.get("item")), request.user)
    except (ChangesetItem.DoesNotExist, TypeError, ValueError) as err:
        return Response({"detail": str(err) or "no such version"}, status=status.HTTP_400_BAD_REQUEST)
    if item.state == ChangesetItem.State.CONFLICT:
        return Response({"detail": "The file changed since this version was made; it can't be applied as is."},
                        status=status.HTTP_409_CONFLICT)
    return Response(dict(versions(p, target), target=target, state=item.state))


@api_view(["POST"])
def refresh_versions(request, slug):
    """POST: propose Dolly's upgrades (dolly_core.upgrades) that each base model doesn't have yet, as Latest versions."""
    from .latest import refresh
    p = project_for(request, slug)
    return Response({"results": refresh(p, user=request.user)})
