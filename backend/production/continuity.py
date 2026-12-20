"""Continuity checks across a scene's shots (VISION.md, "At feature scale"), from data Dolly already has: each shot's
Scene sheet (what its .blend links and contains) and the script. Report only: nothing is changed, and nothing here
is a creative judgement; each issue says what differs and where.

- wardrobe: a character's file (which character .blend a shot links, or a local/appended copy) changes between
  consecutive shots of a scene;
- presence: a character speaks on screen in a shot's script lines but isn't in its file; or is in the shots either
  side of one but not in it (they may have left frame: shown as a note);
- time of day: the scene heading says one time and the set file a shot links is named for another (e.g. the heading
  says NIGHT, the shot links lounge_day.blend). Dolly can only tell when a set file's name says its time.
"""
from __future__ import annotations

import json
import re

from dolly_core.scenes import scene_inputs, scene_source
from projects.revisions import files_at
from screenplay.services import current_import

from .models import DerivedFile, Shot
from .services import catalog, norm
from .shots import elements_of, file_of

OFF_SCREEN = re.compile(r"\((?:V\.O\.|O\.S\.|O\.C\.|PRE-LAP|FILTERED)\)", re.I)
TIME_WORDS = ("NIGHT", "DAY", "MORNING", "EVENING", "AFTERNOON", "DAWN", "DUSK", "SUNSET", "SUNRISE")
SAME_AS_BEFORE = {"CONTINUOUS", "LATER", "MOMENTS LATER", "SAME TIME"}


def project_path(lib: str | None) -> str | None:
    """'//../../characters/viktor/viktor.blend' -> 'characters/viktor/viktor.blend'."""
    if not lib:
        return None
    p = lib[2:] if lib.startswith("//") else lib
    while p.startswith("../"):
        p = p[3:]
    return p


def on_screen_speakers(elements: list[dict]) -> list[str]:
    out = []
    for e in elements:
        if e["type"] == "character" and not OFF_SCREEN.search(e["text"]):
            from dolly_core.screenplay.model import cue_name
            n = cue_name(e["text"])
            if n and n not in out:
                out.append(n)
    return out


def time_in(path: str | None) -> str | None:
    if not path:
        return None
    words = set(re.split(r"[^A-Z]+", path.rsplit("/", 1)[-1].upper()))
    return next((t for t in TIME_WORDS if t in words), None)


def _key(c: dict) -> tuple:
    return (c.get("source"), project_path(c.get("library")))


def _describe(c: dict) -> str:
    lib = project_path(c.get("library"))
    return f"{lib}, {c.get('source')}" if lib else f"a {c.get('source') or 'local'} copy in the shot file"


def check(p, store, scene_filter: str | None = None) -> dict:
    imp = current_import(p)
    if not imp:
        return {"script_imported": False, "scenes": [], "issues": 0}
    files = files_at(p) if p.head_revision else {}
    names = {}                                       # any spelling of a character -> one name
    for e in catalog(p, "character", store, files):
        for k in [e["slug"], e["name"], *e["aliases"]]:
            names[norm(k)] = e["name"]
    canon = lambda n: names.get(norm(n), n.title() if n.isupper() else n)
    shots = list(Shot.objects.filter(project=p).order_by("order"))
    sources = {sh.slug: scene_source(scene_inputs(files, sh.slug)) for sh in shots if file_of(sh.slug) in files}
    sheet_blobs = {d.source_hash: d.blob for d in DerivedFile.objects.filter(project=p, kind="sheet", source_hash__in=list(sources.values()))}
    out = []
    for sc in imp.scenes.prefetch_related("elements"):
        sid = str(sc.dolly_id)
        if scene_filter and sid != scene_filter:
            continue
        els = elements_of(sc)
        mine = [s for s in shots if str(s.scene_id) == sid]
        checked, unchecked, issues = [], [], []
        sheets = {}
        for sh in mine:
            blob = sheet_blobs.get(sources.get(sh.slug, ""))
            if not blob:
                unchecked.append({"shot": sh.slug, "why": "no shot file" if sh.slug not in sources else "not prepared"})
                continue
            try:
                sheets[sh.slug] = json.loads(store.get_bytes(blob))
            except Exception:                        # noqa: BLE001 (a sheet we can't read is just unchecked)
                unchecked.append({"shot": sh.slug, "why": "sheet unreadable"})
                continue
            checked.append(sh.slug)
        present = {slug: {canon(c["name"]): c for c in sheets[slug].get("characters", [])} for slug in checked}
        # wardrobe: the character's file changes between consecutive checked shots
        for a, b in zip(checked, checked[1:]):
            for name, ca in present[a].items():
                cb = present[b].get(name)
                if cb and _key(ca) != _key(cb):
                    issues.append({"kind": "wardrobe", "severity": "warning", "character": name, "shots": [a, b],
                                   "message": f"{name}'s file changes between {a} ({_describe(ca)}) and {b} ({_describe(cb)})."})
        # presence: speaks on screen but not in the file; or in the shots either side but not this one
        for sh in mine:
            if sh.slug not in present:
                continue
            for n in on_screen_speakers(els[sh.start:sh.end + 1]):
                if canon(n) not in present[sh.slug]:
                    issues.append({"kind": "missing", "severity": "warning", "character": canon(n), "shots": [sh.slug],
                                   "message": f"{canon(n)} speaks on screen in {sh.slug}'s lines but isn't in its file."})
        for a, b, c in zip(checked, checked[1:], checked[2:]):
            for name in set(present[a]) & set(present[c]):
                if name not in present[b] and not any(i["kind"] == "missing" and i["shots"] == [b] and i["character"] == name for i in issues):
                    issues.append({"kind": "gap", "severity": "note", "character": name, "shots": [a, b, c],
                                   "message": f"{name} is in {a} and {c} but not in {b} (fine if they're out of frame)."})
        # time of day: the heading against the time a linked set file is named for
        heading_time = (sc.time_of_day or "").upper()
        if heading_time and heading_time not in SAME_AS_BEFORE:
            for slug in checked:
                for lib in sheets[slug].get("libraries", []):
                    path = project_path(lib) or ""
                    t = time_in(path) if path.startswith("settings/") else None
                    if t and t != heading_time:
                        issues.append({"kind": "time_of_day", "severity": "warning", "character": None, "shots": [slug],
                                       "message": f"The heading says {heading_time}; {slug} links {path} ({t})."})
        order = {"warning": 0, "note": 1}
        issues.sort(key=lambda i: (order[i["severity"]], [s.slug for s in mine].index(i["shots"][0])))
        out.append({"id": sid, "order": sc.order, "heading": sc.heading, "time_of_day": sc.time_of_day,
                    "checked": checked, "unchecked": unchecked, "issues": issues})
    return {"script_imported": True, "scenes": out, "issues": sum(len(s["issues"]) for s in out)}
