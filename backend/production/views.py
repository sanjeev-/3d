from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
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
from .models import DerivedFile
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
    imp = current_import(p)
    script = {"imported": bool(imp), "source": imp.source if imp else None}
    if imp:
        from screenplay.views import import_payload
        payload = import_payload(imp)
        if kind == "character":
            m = match_characters(entries, payload["characters"])
            for e in entries:
                e["in_script"] = m["matched"].get(e["slug"])
            script["missing"] = m["missing"]
        else:
            m = match_settings(entries, payload["locations"])
            for e in entries:
                e["in_script"] = m["matched"].get(e["slug"])
            script["missing"] = m["missing"]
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
    clean = {k: data[k] for k in SPEC_FIELDS[kind] if k in data}
    clean["aliases"] = [a for a in clean.get("aliases", []) if isinstance(a, str) and a.strip()]
    rev = save_spec(p, kind, item, clean, request.user, store)
    return Response({"revision": rev, "spec": clean})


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
             or ChangesetItem.objects.filter(Q(preview_before=h) | Q(preview_after=h) | Q(new_hash=h), changeset__project=p).exists())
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
    return HttpResponseRedirect(store.presigned_url(h))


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
        e["script_scenes"] = [{"id": x, "order": script[x].order, "heading": script[x].heading} for x in links if x in script]
        e["status"] = "ready" if e["sheet"] else ("preparing" if e["preparing"] else ("no .blend" if not e["blend"] else "not prepared"))
    return entries, imp


@api_view(["GET"])
def scenes(request, slug):
    """Scenes in screenplay order (the script is the source of truth), each with the scene files linked to it, plus
    any scene files not linked to the script yet."""
    p = project_for(request, slug)
    entries, imp = _scene_entries(p, store_from_env(), request)
    script = []
    if imp:
        files_for = {}
        for e in entries:
            for link in e["script_scenes"]:
                files_for.setdefault(link["id"], []).append(e["slug"])
        script = [{"id": str(s.dolly_id), "order": s.order, "heading": s.heading, "location": s.location,
                   "time_of_day": s.time_of_day, "characters": s.characters, "scene_files": files_for.get(str(s.dolly_id), [])}
                  for s in imp.scenes.all()]
    unlinked = [e["slug"] for e in entries if not e["script_scenes"]]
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
    return Response({**e, "sheet_data": sheet, "script": script, "script_choices": choices})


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
