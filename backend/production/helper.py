"""The Mac helper's API (Phase 7): Open in Blender and Save to Dolly.

The helper runs on your Mac (127.0.0.1) and talks to Dolly with a token you pair from the browser. Files move straight
between the Mac and S3 through short-lived signed URLs, so the Mac never holds AWS keys. A save commits a new revision
only if the file is still the version you opened; otherwise it's refused and nothing is overwritten.
"""
import re

from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view
from rest_framework.response import Response

from dolly_core.config import store_from_env
from jobs.services import start_job
from projects.revisions import HeadConflict, commit, files_at
from screenplay.views import project_for

from .services import inputs_for, scene_inputs

EDITABLE = re.compile(r"^(scenes|characters|settings)/([-\w]+)/\2\.blend$|^style/base/[-\w]+\.blend$")
HASH = re.compile(r"^[0-9a-f]{64}$")


def _inputs(files: dict, path: str) -> dict:
    area, slug = path.split("/")[0], path.split("/")[1]
    if area == "scenes":
        return scene_inputs(files, slug)
    if area == "style":
        return {p: h for p, h in files.items() if p.startswith("style/")}
    return inputs_for(files, {"characters": "character", "settings": "setting"}[area], slug)


@api_view(["POST"])
def pair(request):
    """A fresh token for this user's helper (the browser hands it to the helper on 127.0.0.1). Replaces any old one."""
    Token.objects.filter(user=request.user).delete()
    t = Token.objects.create(user=request.user)
    return Response({"token": t.key, "api": request.build_absolute_uri("/api/"), "user": request.user.username})


@api_view(["GET"])
def checkout(request, slug):
    """?path=scenes/sc01_sh020/sc01_sh020.blend -> the file and everything it links, with signed download URLs."""
    p = project_for(request, slug)
    path = request.query_params.get("path", "")
    files = files_at(p) if p.head_revision else {}
    if not EDITABLE.match(path) or path not in files:
        return Response({"detail": "Only shot, character, set and base-model .blend files can be opened."}, status=status.HTTP_400_BAD_REQUEST)
    store = store_from_env()
    inputs = dict(_inputs(files, path), **{path: files[path]})
    return Response({"project": p.slug, "title": p.title, "revision": p.head_revision, "path": path, "base": files[path],
                     "files": inputs, "urls": {h: store.presigned_url(h, seconds=3600) for h in set(inputs.values())}})


@api_view(["POST"])
def upload_url(request, slug):
    """{"sha256"} -> {"exists": true} or {"url": <signed PUT>} for a file the helper is about to save."""
    project_for(request, slug)
    h = str(request.data.get("sha256", ""))
    if not HASH.match(h):
        return Response({"detail": "sha256 must be a hex digest"}, status=status.HTTP_400_BAD_REQUEST)
    store = store_from_env()
    if store.has_blob(h):
        return Response({"exists": True})
    return Response({"exists": False, "url": store.presigned_put(h)})


@api_view(["POST"])
def save(request, slug):
    """{"path", "sha256", "base", "message"?}: commit the uploaded file as a new revision, if the project still has
    the version you opened (``base``). 409 with the current hash if it changed meanwhile."""
    import hashlib
    p = project_for(request, slug)
    path, h, base = str(request.data.get("path", "")), str(request.data.get("sha256", "")), str(request.data.get("base", ""))
    if not EDITABLE.match(path) or not HASH.match(h):
        return Response({"detail": "Bad path or hash."}, status=status.HTTP_400_BAD_REQUEST)
    store = store_from_env()
    if not store.has_blob(h):
        return Response({"detail": "Upload the file first."}, status=status.HTTP_400_BAD_REQUEST)
    if hashlib.sha256(store.get_bytes(h)).hexdigest() != h:     # the signed PUT key is the hash; prove the bytes match
        return Response({"detail": "The uploaded file doesn't match its hash."}, status=status.HTTP_400_BAD_REQUEST)
    p.refresh_from_db()
    files = files_at(p)
    current = files.get(path)
    if current != base:
        return Response({"detail": "This file changed in Dolly since you opened it (an approved change, an Apply, or "
                                   "another save). Your save wasn't recorded; open it again from Dolly, or keep your "
                                   "copy under another name.", "current": current}, status=status.HTTP_409_CONFLICT)
    if current == h:
        return Response({"revision": p.head_revision, "unchanged": True})
    msg = str(request.data.get("message") or f"Saved {path} from Blender")[:200]
    try:
        rev = commit(p, dict(files, **{path: h}), msg, request.user.username, expected_parent=p.head_revision, store=store,
                     meta={"from": "blender"})
    except HeadConflict:
        return Response({"detail": "Someone saved at the same moment; try again."}, status=status.HTTP_409_CONFLICT)
    p.refresh_from_db()
    area, slug_ = path.split("/")[0], path.split("/")[1]
    try:                                                    # refresh what Dolly shows for it
        if area == "scenes":
            start_job(p, "derive.scene", user=request.user, target=f"scenes/{slug_}")
        elif area in ("characters", "settings"):
            start_job(p, "derive.preview", user=request.user, target=f"{area}/{slug_}")
        else:
            start_job(p, "derive.preview", user=request.user, target=path[:-len(".blend")])
    except ValueError:
        pass
    return Response({"revision": rev.number})
