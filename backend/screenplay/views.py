from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response

from accounts.models import orgs_for
from dolly_core.config import store_from_env
from dolly_core.screenplay.model import Element, Scene, Screenplay, to_fountain
from projects.models import Project
from projects.revisions import files_at
from .models import ScreenplayImport
from .services import current_import, import_from_project, import_upload


def project_for(request, slug):
    return get_object_or_404(Project.objects.filter(org__in=orgs_for(request.user)), slug=slug)


def import_payload(imp: ScreenplayImport, with_scenes=True) -> dict:
    out = {"id": imp.id, "revision": imp.revision, "source": imp.source, "origin": imp.origin, "title": imp.title,
           "created": imp.created, "created_by": imp.created_by.username if imp.created_by else None,
           "summary": imp.summary}
    if with_scenes:
        out["scenes"] = [{
            "id": str(s.dolly_id), "order": s.order, "heading": s.heading, "int_ext": s.int_ext, "location": s.location,
            "time_of_day": s.time_of_day, "characters": s.characters, "change": s.change,
            "previous_order": s.previous_order, "diff": s.diff,
            "elements": [{"type": e.type, "text": e.text, "lint": e.lint} for e in s.elements.all()],
        } for s in imp.scenes.prefetch_related("elements")]
        out["removed"] = [{"id": str(r.dolly_id), "heading": r.heading, "previous_order": r.previous_order}
                          for r in imp.removed.all()]
        chars, locs = {}, {}
        for s in out["scenes"]:
            for c in s["characters"]:
                chars.setdefault(c, []).append(s["order"])
            if s["location"]:
                locs.setdefault(s["location"], []).append(s["order"])
        out["characters"] = [{"name": k, "scenes": v} for k, v in sorted(chars.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
        out["locations"] = [{"name": k, "scenes": v} for k, v in sorted(locs.items(), key=lambda kv: kv[1][0])]
    return out


@api_view(["GET"])
def screenplay(request, slug):
    imp = current_import(project_for(request, slug))
    if not imp:
        return Response(status=status.HTTP_204_NO_CONTENT)       # nothing imported yet
    return Response(import_payload(imp))


@api_view(["GET"])
def imports(request, slug):
    p = project_for(request, slug)
    return Response([import_payload(i, with_scenes=False) for i in p.screenplay_imports.all()[:50]])


@api_view(["POST"])
@parser_classes([MultiPartParser, JSONParser])
def do_import(request, slug):
    """JSON {"source": "project"} parses the .scriv already in the project's files; multipart with files[] and
    paths[] (from a folder picker) uploads a .scriv folder."""
    p = project_for(request, slug)
    store = store_from_env()
    try:
        if request.FILES:
            files = request.FILES.getlist("files")
            paths = request.data.getlist("paths")
            if len(files) != len(paths):
                return Response({"detail": "files and paths don't match"}, status=status.HTTP_400_BAD_REQUEST)
            imp = import_upload(p, store, [(path, f.read()) for path, f in zip(paths, files)], user=request.user)
        else:
            imp = import_from_project(p, store, user=request.user, package=request.data.get("package"))
    except ValueError as e:
        return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(import_payload(imp), status=status.HTTP_201_CREATED)


@api_view(["GET"])
def fountain(request, slug):
    imp = current_import(project_for(request, slug))
    if not imp:
        return Response({"detail": "No screenplay imported yet."}, status=status.HTTP_404_NOT_FOUND)
    sp = Screenplay(imp.title, [Scene(s.heading or None, [Element(e.type, e.text) for e in s.elements.all()])
                                for s in imp.scenes.prefetch_related("elements")])
    resp = HttpResponse(to_fountain(sp), content_type="text/plain; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{imp.title or slug}.fountain"'
    return resp


# ---------- script doctor (formatting and consistency only) and Save to Scrivener ----------
def _catalogs(p):
    from production.services import catalog
    store = store_from_env()
    files = files_at(p) if p.head_revision else {}
    return catalog(p, "character", store, files), catalog(p, "setting", store, files)


def _check_payload(p):
    from .doctor import check
    from .models import ScriptFix
    imp = current_import(p)
    if not imp:
        return None
    chars, sets = _catalogs(p)
    issues = check(imp, chars, sets)
    fixes = {f.issue_id: f for f in ScriptFix.objects.filter(project=p)}
    current = {(str(s.dolly_id), e.order): e for s in imp.scenes.prefetch_related("elements") for e in s.elements.all()}
    for i in issues:
        f = fixes.get(i["id"])
        i["state"] = f.status if f else ("open" if i["fix"] else "info")
    approved = []
    for f in fixes.values():
        if f.status != ScriptFix.Status.APPROVED:
            continue
        e = current.get((str(f.scene_id), f.element))
        approved.append({"issue_id": f.issue_id, "kind": f.kind, "message": f.message, "scene_id": str(f.scene_id),
                         "before": {"type": f.before_type, "text": f.before_text}, "after": {"type": f.after_type, "text": f.after_text},
                         "stale": e is None or e.text != f.before_text or e.type != f.before_type})
    saved = [{"issue_id": f.issue_id, "after": f.after_text, "revision": f.saved_revision}
             for f in ScriptFix.objects.filter(project=p, status=ScriptFix.Status.SAVED).order_by("-saved_revision")[:20]]
    return {"issues": issues, "approved": approved, "saved": saved, "scrivener_path": p.scrivener_path, "source": imp.source}


@api_view(["GET"])
def script_check(request, slug):
    d = _check_payload(project_for(request, slug))
    return Response(d) if d is not None else Response(status=status.HTTP_204_NO_CONTENT)


def _approve_fix(p, imp, issue, user, batch=""):
    from .models import ScriptElement, ScriptFix
    el = ScriptElement.objects.get(scene__imp=imp, scene__dolly_id=issue["scene_id"], order=issue["element"])
    ScriptFix.objects.update_or_create(project=p, issue_id=issue["id"], defaults=dict(
        kind=issue["kind"], scene_id=issue["scene_id"], element=issue["element"], before_type=el.type, before_text=el.text,
        after_type=issue["fix"]["type"], after_text=issue["fix"]["text"], source=el.source, message=issue["message"],
        status=ScriptFix.Status.APPROVED, approved_by=user, saved_revision=None, batch=batch))


@api_view(["POST"])
def script_fix_approve(request, slug):
    """Approve one formatting fix: {"issue_id"}. It waits, marked 'not yet in Scrivener', until Save to Scrivener."""
    from .doctor import check
    p = project_for(request, slug)
    imp = current_import(p)
    chars, sets = _catalogs(p)
    issue = next((i for i in check(imp, chars, sets) if i["id"] == request.data.get("issue_id")), None) if imp else None
    if issue is None or not issue["fix"]:
        return Response({"detail": "That fix isn't available any more (the script may have changed)."}, status=status.HTTP_400_BAD_REQUEST)
    _approve_fix(p, imp, issue, request.user)
    return Response(_check_payload(p))


@api_view(["POST"])
def script_fix_approve_group(request, slug):
    """Approve every open fix in a group: {"group"} (doctor.group_of: the same kind of change). Returns the check
    payload plus {"batch", "approved"}; DELETE /fixes/batch/<batch>/ undoes them together."""
    import uuid
    from django.db import transaction
    from .doctor import check
    from .models import ScriptFix
    p = project_for(request, slug)
    imp = current_import(p)
    if not imp:
        return Response(status=status.HTTP_404_NOT_FOUND)
    chars, sets = _catalogs(p)
    done = set(ScriptFix.objects.filter(project=p).values_list("issue_id", flat=True))
    group = [i for i in check(imp, chars, sets) if i.get("group") == request.data.get("group") and i["id"] not in done]
    if not group:
        return Response({"detail": "No open fixes like that (the script may have changed)."}, status=status.HTTP_400_BAD_REQUEST)
    batch = uuid.uuid4().hex
    with transaction.atomic():
        for issue in group:
            _approve_fix(p, imp, issue, request.user, batch)
    return Response({**_check_payload(p), "batch": batch, "approved": len(group)})


@api_view(["DELETE"])
def script_fix_undo_batch(request, slug, batch):
    """Undo an "Approve all like this": every fix of that batch not yet saved to Scrivener."""
    from .models import ScriptFix
    p = project_for(request, slug)
    n, _ = ScriptFix.objects.filter(project=p, batch=batch, status=ScriptFix.Status.APPROVED).delete()
    return Response({**_check_payload(p), "undone": n})


@api_view(["DELETE"])
def script_fix_undo(request, slug, issue_id):
    from .models import ScriptFix
    p = project_for(request, slug)
    ScriptFix.objects.filter(project=p, issue_id=issue_id, status=ScriptFix.Status.APPROVED).delete()
    return Response(_check_payload(p))


@api_view(["PUT"])
def scrivener_path(request, slug):
    """{"path": "/Users/me/Documents/My Film.scriv"} or "" to clear. Local only: where Save to Scrivener writes."""
    from pathlib import Path
    p = project_for(request, slug)
    path = str(request.data.get("path", "")).strip()
    if path:
        q = Path(path).expanduser()
        if not q.is_absolute() or q.suffix != ".scriv":
            return Response({"detail": "Give the full path to a .scriv folder."}, status=status.HTTP_400_BAD_REQUEST)
        if not (q / "Files" / "Data").is_dir() or not list(q.glob("*.scrivx")):
            return Response({"detail": f"{q} isn't a Scrivener project Dolly can read."}, status=status.HTTP_400_BAD_REQUEST)
        path = str(q)
    p.scrivener_path = path
    p.save(update_fields=["scrivener_path", "updated"])
    return Response({"scrivener_path": p.scrivener_path})


@api_view(["POST"])
def save_to_scrivener(request, slug):
    from .scrivener import SaveError, save
    p = project_for(request, slug)
    try:
        out = save(p, store_from_env(), request.user)
    except SaveError as err:
        return Response({"detail": str(err)}, status=status.HTTP_409_CONFLICT)
    return Response(out)
