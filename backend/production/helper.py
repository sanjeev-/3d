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

SCRIV = re.compile(r"^screenplay/source/[^/]+\.scriv$")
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
    if SCRIV.match(path):                                   # a whole Scrivener project, to edit in Scrivener
        from screenplay.services import package_files, package_hash
        pkg = package_files(files, path)
        if not pkg:
            return Response({"detail": f"No {path} in this project."}, status=status.HTTP_400_BAD_REQUEST)
        store = store_from_env()
        return Response({"project": p.slug, "title": p.title, "revision": p.head_revision, "path": path, "package": True,
                         "base": package_hash(pkg), "files": pkg,
                         "urls": {h: store.presigned_url(h, seconds=3600) for h in set(pkg.values())}})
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


@api_view(["GET"])
def package_state(request, slug):
    """?path=screenplay/source/X.scriv -> {"base": its package hash now} (the helper polls this; cheap)."""
    from screenplay.services import package_files, package_hash
    p = project_for(request, slug)
    path = request.query_params.get("path", "")
    pkg = package_files(files_at(p) if p.head_revision else {}, path) if SCRIV.match(path) else {}
    if not pkg:
        return Response({"detail": f"No {path} in this project."}, status=status.HTTP_404_NOT_FOUND)
    return Response({"base": package_hash(pkg), "revision": p.head_revision})


@api_view(["POST"])
def save_package(request, slug):
    """{"path": "screenplay/source/X.scriv", "base", "files": {path inside: sha256}, "message"?}: the .scriv as it is on
    the Mac becomes a new revision, then the script is re-imported from it. Refused (409) if the package changed in
    Dolly since the helper fetched it (e.g. Save to Scrivener wrote fixes), so neither side is overwritten."""
    import hashlib
    from pathlib import PurePosixPath
    from screenplay.services import LOCAL_ONLY, import_from_project, package_files, package_hash
    from screenplay.views import import_payload
    p = project_for(request, slug)
    path, base = str(request.data.get("path", "")), str(request.data.get("base", ""))
    new = request.data.get("files") or {}
    if not SCRIV.match(path) or not isinstance(new, dict) or not new:
        return Response({"detail": "Bad package path or file list."}, status=status.HTTP_400_BAD_REQUEST)
    for rel, h in new.items():
        parts = PurePosixPath(str(rel)).parts
        if not HASH.match(str(h)) or not parts or ".." in parts or str(rel).startswith("/"):
            return Response({"detail": f"Bad entry {rel!r}."}, status=status.HTTP_400_BAD_REQUEST)
    new = {r: h for r, h in new.items() if PurePosixPath(r).name not in LOCAL_ONLY}
    store = store_from_env()
    p.refresh_from_db()
    files = files_at(p)
    current = package_files(files, path)
    if package_hash(current) != base:
        return Response({"detail": "The script changed in Dolly since you opened it in Scrivener (for example Save to "
                                   "Scrivener wrote approved fixes). Your copy wasn't synced. Update the local copy "
                                   "first; your edits are kept next to it.", "current": package_hash(current)},
                        status=status.HTTP_409_CONFLICT)
    known = set(files.values())
    for h in set(new.values()) - known:                     # only blobs Dolly hasn't seen: prove the bytes match
        if not store.has_blob(h):
            return Response({"detail": "Upload the files first."}, status=status.HTTP_400_BAD_REQUEST)
        if hashlib.sha256(store.get_bytes(h)).hexdigest() != h:
            return Response({"detail": "An uploaded file doesn't match its hash."}, status=status.HTTP_400_BAD_REQUEST)
    if new == current:
        return Response({"revision": p.head_revision, "unchanged": True, "base": base})
    merged = {k: v for k, v in files.items() if not k.startswith(path + "/")}
    merged.update({f"{path}/{r}": h for r, h in new.items()})
    try:
        commit(p, merged, str(request.data.get("message") or f"Saved {path.rsplit('/', 1)[1]} from Scrivener")[:200],
               request.user.username, expected_parent=p.head_revision, store=store, meta={"from": "scrivener"})
    except HeadConflict:
        return Response({"detail": "Someone saved at the same moment; try again."}, status=status.HTTP_409_CONFLICT)
    p.refresh_from_db()
    try:
        imp = import_from_project(p, store, user=request.user, package=path)
    except Exception as e:                                  # noqa: BLE001 (the files are saved; say why the script isn't)
        return Response({"revision": p.head_revision, "base": package_hash(new), "import_error": str(e)})
    return Response({"revision": p.head_revision, "base": package_hash(new), "import": import_payload(imp)})
