from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response

from accounts.models import orgs_for
from dolly_core.config import store_from_env
from dolly_core.screenplay.frameworks import FRAMEWORKS
from dolly_core.screenplay.model import Element, Scene, Screenplay, to_fountain
from projects.models import Project
from .models import BeatSheet, ScreenplayImport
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


@api_view(["GET"])
def frameworks(request):
    return Response({k: {"name": v["name"], "beats": [{"key": b[0], "name": b[1], "description": b[2]} for b in v["beats"]]}
                     for k, v in FRAMEWORKS.items()})


def blank_beats(framework):
    return [{"key": k, "name": n, "description": d, "notes": "", "scenes": []} for k, n, d in FRAMEWORKS[framework]["beats"]]


@api_view(["GET", "PUT"])
def beats(request, slug):
    """GET the project's beat sheet (a blank three-act one if none yet). PUT {framework, beats}: switching framework
    without beats starts that framework blank."""
    p = project_for(request, slug)
    sheet = BeatSheet.objects.filter(project=p).first()
    if request.method == "GET":
        if not sheet:
            return Response({"framework": "three_act", "beats": blank_beats("three_act"), "updated": None})
        return Response({"framework": sheet.framework, "beats": sheet.beats, "updated": sheet.updated})
    fw = request.data.get("framework", "three_act")
    if fw not in FRAMEWORKS:
        return Response({"detail": f"unknown framework {fw}"}, status=status.HTTP_400_BAD_REQUEST)
    items = request.data.get("beats")
    if items is None:
        items = blank_beats(fw)
    if not isinstance(items, list) or not all(isinstance(b, dict) and b.get("name") for b in items):
        return Response({"detail": "beats must be a list of {name, ...}"}, status=status.HTTP_400_BAD_REQUEST)
    clean = [{"key": str(b.get("key") or i), "name": str(b["name"])[:200], "description": str(b.get("description", ""))[:2000],
              "notes": str(b.get("notes", ""))[:10000], "scenes": [str(x) for x in b.get("scenes", [])][:200]}
             for i, b in enumerate(items)]
    sheet, _ = BeatSheet.objects.update_or_create(project=p, defaults={"framework": fw, "beats": clean,
                                                                      "updated_by": request.user})
    return Response({"framework": sheet.framework, "beats": sheet.beats, "updated": sheet.updated})
