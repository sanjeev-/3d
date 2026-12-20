"""Importing the screenplay from Scrivener."""
from __future__ import annotations

import tempfile
from pathlib import Path, PurePosixPath
from typing import Dict, Optional

from django.db import transaction

from dolly_core.screenplay.model import Screenplay, element_diff, match_scenes, read_scriv
from projects.models import Project
from projects.revisions import commit, files_at
from .models import RemovedScene, ScreenplayImport, ScriptElement, ScriptScene

SOURCE_ROOT = "screenplay/source/"


def scriv_packages(files: Dict[str, str]) -> list[str]:
    """Project paths of the .scriv packages in a revision, e.g. ['screenplay/source/POC.scriv']."""
    out = set()
    for p in files:
        parts = PurePosixPath(p).parts
        for i, part in enumerate(parts):
            if part.endswith(".scriv"):
                out.add("/".join(parts[: i + 1]))
                break
    return sorted(out)


# never part of the package Dolly keeps: Scrivener's open-file lock and Finder litter
LOCAL_ONLY = {"user.lock", ".DS_Store"}


def package_files(files: Dict[str, str], pkg: str) -> Dict[str, str]:
    """{path inside the package: hash} for one .scriv in a revision."""
    pre = pkg + "/"
    return {p[len(pre):]: h for p, h in files.items() if p.startswith(pre) and PurePosixPath(p).name not in LOCAL_ONLY}


def package_hash(pkg_files: Dict[str, str]) -> str:
    """One hash for a whole .scriv: what the Mac helper compares to tell whether either side changed."""
    import hashlib
    body = "\n".join(f"{p}={h}" for p, h in sorted(pkg_files.items()) if PurePosixPath(p).name not in LOCAL_ONLY)
    return hashlib.sha256(body.encode()).hexdigest()


def current_import(project: Project) -> Optional[ScreenplayImport]:
    return project.screenplay_imports.first()


@transaction.atomic
def record_import(project: Project, sp: Screenplay, *, revision: Optional[int], origin: str, user=None) -> ScreenplayImport:
    prev = current_import(project)
    old = []
    if prev:
        for s in prev.scenes.prefetch_related("elements"):
            els = [{"type": e.type, "text": e.text} for e in s.elements.all()]
            old.append({"id": s.dolly_id, "heading": s.heading, "order": s.order, "hash": s.text_hash, "elements": els,
                        "text": "\n".join(f"{e['type']}:{e['text']}" for e in els)})
    matches = match_scenes(old, sp.scenes) if old else [None] * len(sp.scenes)
    imp = ScreenplayImport.objects.create(project=project, revision=revision, source=sp.source, origin=origin,
                                          title=sp.title, created_by=user)
    counts = {"scenes": len(sp.scenes), "elements": len(sp.elements), "added": 0, "changed": 0, "unchanged": 0,
              "moved": 0, "removed": 0, "lint": sum(len(e.lint) for e in sp.elements)}
    used = set()
    for order, (scene, m) in enumerate(zip(sp.scenes, matches)):
        hp = scene.heading_parts()
        kw = dict(imp=imp, order=order, heading=scene.heading or "", int_ext=hp["int_ext"], location=hp["location"],
                  time_of_day=hp["time"], characters=scene.characters, text_hash=scene.hash)
        if not old:
            row = ScriptScene.objects.create(change=ScriptScene.Change.FIRST, **kw)
        elif m is None:
            row = ScriptScene.objects.create(change=ScriptScene.Change.ADDED, **kw)
            counts["added"] += 1
        else:
            o = old[m]
            used.add(m)
            same = o["hash"] == scene.hash
            row = ScriptScene.objects.create(
                dolly_id=o["id"], previous_order=o["order"],
                change=ScriptScene.Change.UNCHANGED if same else ScriptScene.Change.CHANGED,
                diff=[] if same else element_diff(o["elements"], scene.elements), **kw)
            counts["unchanged" if same else "changed"] += 1
            counts["moved"] += o["order"] != order
        ScriptElement.objects.bulk_create([
            ScriptElement(scene=row, order=i, type=e.type, text=e.text, lint=e.lint, source=e.source)
            for i, e in enumerate(scene.elements)])
    for j, o in enumerate(old):
        if j not in used:
            RemovedScene.objects.create(imp=imp, dolly_id=o["id"], heading=o["heading"], previous_order=o["order"])
            counts["removed"] += 1
    imp.summary = counts
    imp.save(update_fields=["summary"])
    return imp


def import_from_project(project: Project, store, user=None, package: Optional[str] = None) -> ScreenplayImport:
    """Parse the .scriv that's already in the project's current revision."""
    files = files_at(project)
    pkgs = scriv_packages(files)
    if not pkgs:
        raise ValueError("This project has no Scrivener project in its files yet. Upload a .scriv folder instead.")
    pkg = package or pkgs[0]
    if pkg not in pkgs:
        raise ValueError(f"No {pkg} in this project")
    with tempfile.TemporaryDirectory() as td:
        wanted = [p for p in files if p.startswith(pkg + "/")]
        store.materialize(files, Path(td), wanted)
        sp = read_scriv(Path(td) / pkg)
    return record_import(project, sp, revision=project.head_revision, origin="project", user=user)


def import_upload(project: Project, store, uploads: list[tuple[str, bytes]], user=None) -> ScreenplayImport:
    """A .scriv folder uploaded from the browser: [(relative path inside the chosen folder, bytes), ...].

    Its files replace that package under screenplay/source/ in a new project revision, then it's parsed.
    """
    roots = {PurePosixPath(p).parts[0] for p, _ in uploads}
    if len(roots) != 1 or not next(iter(roots)).endswith(".scriv"):
        raise ValueError("Choose a single .scriv folder.")
    root = next(iter(roots))
    for p, _ in uploads:
        if ".." in PurePosixPath(p).parts or p.startswith("/"):
            raise ValueError(f"Bad path in upload: {p}")
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        for p, data in uploads:
            dest = base / p
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        sp = read_scriv(base / root)                         # parse first: refuse junk before touching the project
        pkg_files, _ = store.upload_tree(base / root, skip={"user.lock"})
    current = files_at(project) if project.head_revision else {}
    prefix = SOURCE_ROOT + root + "/"
    merged = {p: h for p, h in current.items() if not p.startswith(prefix)}
    merged.update({prefix + p: h for p, h in pkg_files.items()})
    if merged != current:
        rev = commit(project, merged, f"Import {root} from Scrivener", getattr(user, "username", None) or "dolly",
                     expected_parent=project.head_revision, store=store)
        revision = rev.number
    else:
        revision = project.head_revision
    return record_import(project, sp, revision=revision, origin="upload", user=user)
