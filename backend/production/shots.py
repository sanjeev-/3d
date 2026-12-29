"""Shot breakdowns per script scene, and what a shot needs before its file can be created.

A shot is a range of its script scene's elements (``dolly_core.shots``). Shot files are ``scenes/<slug>/<slug>.blend``.
Slugs never change once a shot has a file; new shots get numbers between their neighbours (sc01_sh010, sc01_sh015…).
"""
from __future__ import annotations

import re

from django.db import transaction
from django.utils import timezone

from dolly_core.config import store_from_env

from dolly_core.shots import cue_name, estimate_frames, heuristic_shots, range_hash, validate
from projects.revisions import files_at
from screenplay.services import current_import

from .models import Shot
from .services import catalog, match_characters, match_settings

DEFAULT_FPS = 24


def script_scene(project, scene_id):
    imp = current_import(project)
    if not imp:
        return None
    return imp.scenes.filter(dolly_id=scene_id).prefetch_related("elements").first()


def elements_of(sc) -> list[dict]:
    return [{"type": e.type, "text": e.text} for e in sc.elements.order_by("order")]


def cast_of(elements: list[dict]) -> list[str]:
    """Speaking characters, in order of first cue ("VIKTOR (O.S.)" -> "Viktor")."""
    seen = []
    for e in elements:
        if e["type"] == "character":
            n = cue_name(e["text"]).title()
            if n and n not in seen:
                seen.append(n)
    return seen


def file_of(slug: str) -> str:
    return f"scenes/{slug}/{slug}.blend"


def camera_mark(shot: Shot, els: list[dict]) -> dict:
    """What the script says about this shot's framing (dolly_core.camera.read_mark): from the writer's cut line (the
    shot's first marked cut), with Dolly's neutral guesses where it's silent. ``line`` is the line it read."""
    from dolly_core.camera import UNFRAMED, describe, read_mark
    from dolly_core.shots import is_cut
    last = min(shot.end, len(els) - 1)
    line = next((els[i]["text"] for i in range(shot.start, last + 1) if is_cut(els[i])), "")
    m = read_mark(line, shot.characters)
    return dict(m, line=line, reading=describe(m), unframed=UNFRAMED.get(m["size"]))


def _num(slug: str) -> int | None:
    m = re.search(r"sh(\d+)$", slug)
    return int(m.group(1)) if m else None


def _assign_slugs(scene_order: int, shots: list[dict], taken: set[str]) -> None:
    """Fill in missing slugs: numbers in steps of 10, or between the neighbours when inserting."""
    prefix = f"sc{scene_order + 1:02d}_sh"
    for i, s in enumerate(shots):
        if s.get("slug"):
            continue
        lo = next((_num(x["slug"]) for x in reversed(shots[:i]) if x.get("slug") and _num(x["slug"]) is not None), 0)
        hi = next((_num(x["slug"]) for x in shots[i + 1:] if x.get("slug") and _num(x["slug"]) is not None), None)
        n = lo + 10 if hi is None or lo + 10 < hi else (lo + hi) // 2
        while n == lo or f"{prefix}{n:03d}" in taken or (hi is not None and n >= hi):
            n += 1
            if hi is not None and n >= hi:            # no room left between the neighbours: take the next free number
                hi = None
        s["slug"] = f"{prefix}{n:03d}"
        taken.add(s["slug"])


def _overlap(a, b) -> int:
    return max(0, min(a["end"], b["end"]) - max(a["start"], b["start"]) + 1)


@transaction.atomic
def breakdown_version(project, sc) -> str:
    """A fingerprint of the scene's shot list as it stands (cuts, names, cast, status, and the script lines under each
    shot): Approve from elsewhere (What changed's Waiting for you) sends the one it was shown, and is refused when the
    list or its lines changed since."""
    import hashlib
    import json
    els = elements_of(sc)
    rows = [[x.slug, x.start, x.end, range_hash(els, x.start, x.end), x.title, x.size, x.characters, x.description, x.status]
            for x in Shot.objects.filter(project=project, scene_id=sc.dolly_id).order_by("order")]
    return hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:16]


def approve_as_proposed(project, sc, version: str, user=None) -> list[Shot]:
    """Approve the scene's shot list exactly as it stands (as the shot editor's Approve with nothing edited): refused
    (ValueError) when it changed since ``version`` was read, or when there's nothing proposed."""
    with transaction.atomic():
        if breakdown_version(project, sc) != version:
            raise LookupError("The proposed shots changed since you looked: open the shot list to check them again.")
        qs = Shot.objects.select_for_update().filter(project=project, scene_id=sc.dolly_id)
        if not qs.filter(status=Shot.Status.PROPOSED).exists():
            raise ValueError("Nothing in this scene's shot list is waiting for approval.")
        qs.filter(status=Shot.Status.PROPOSED).update(status=Shot.Status.APPROVED, approved_by=user, approved_at=timezone.now())
    return list(Shot.objects.filter(project=project, scene_id=sc.dolly_id).order_by("order"))


def save_breakdown(project, sc, shots: list[dict], approve: bool = False, user=None) -> list[Shot]:
    """Replace a scene's breakdown. Existing shots that already have a file keep their slug: each passes it to the new
    shot it overlaps most (or the payload names it explicitly with "slug"). The first time, scene files already linked
    to this script scene (scene.json, e.g. sh010) become its first shots."""
    els = elements_of(sc)
    errs = validate(shots, len(els))
    if errs:
        raise ValueError(" ".join(errs))
    files = files_at(project) if project.head_revision else {}
    old = list(Shot.objects.filter(project=project, scene_id=sc.dolly_id))
    shots = [dict(s) for s in shots]
    named = {s["slug"] for s in shots if s.get("slug")}
    if not old:
        linked = [e["slug"] for e in catalog(project, "scene", store_from_env(), files) if str(sc.dolly_id) in e["spec"].get("script_scenes", [])]
        for s, slug in zip([s for s in shots if not s.get("slug")], [x for x in linked if x not in named]):
            s["slug"] = slug
    else:
        for o in old:
            if file_of(o.slug) in files and o.slug not in named:
                best = max((s for s in shots if not s.get("slug")), key=lambda s: _overlap(s, {"start": o.start, "end": o.end}), default=None)
                if best is not None and _overlap(best, {"start": o.start, "end": o.end}):
                    best["slug"] = o.slug
    keep = {s["slug"] for s in shots if s.get("slug")}
    lost = [o.slug for o in old if file_of(o.slug) in files and o.slug not in keep]
    if lost:
        raise ValueError(f"Shots {', '.join(lost)} already have files; keep a shot for each of them.")
    taken = set(Shot.objects.filter(project=project).exclude(scene_id=sc.dolly_id).values_list("slug", flat=True)) | keep
    taken |= {p.split("/")[1] for p in files if p.startswith("scenes/") and p.count("/") >= 2}
    _assign_slugs(sc.order, shots, taken)
    Shot.objects.filter(project=project, scene_id=sc.dolly_id).delete()
    now = timezone.now() if approve else None              # approving the list approves every shot in it, now
    out = []
    for i, s in enumerate(shots):
        out.append(Shot.objects.create(
            project=project, scene_id=sc.dolly_id, order=i, slug=s["slug"], start=s["start"], end=s["end"],
            text_hash=range_hash(els, s["start"], s["end"]), title=str(s.get("title", ""))[:300], size=str(s.get("size", ""))[:40],
            characters=[str(c) for c in s.get("characters", [])][:20], description=str(s.get("description", ""))[:2000],
            frames=estimate_frames(els, s["start"], s["end"], DEFAULT_FPS),
            status=Shot.Status.APPROVED if approve else Shot.Status.PROPOSED,
            approved_by=user if approve else None, approved_at=now))
    return out


def keep_filed_cuts(project, sc, shots: list[dict]) -> list[dict]:
    """A proposal never undoes your decisions: every existing shot that has a file keeps its own cuts (the proposal is
    split at its start and just after its end)."""
    files = files_at(project) if project.head_revision else {}
    cuts = set()
    for o in Shot.objects.filter(project=project, scene_id=sc.dolly_id):
        if file_of(o.slug) in files:
            cuts |= {o.start, o.end + 1}
    out = []
    for s in shots:
        inner = sorted(c for c in cuts if s["start"] < c <= s["end"])
        bounds = [s["start"], *inner, s["end"] + 1]
        for k in range(len(bounds) - 1):
            piece = dict(s, start=bounds[k], end=bounds[k + 1] - 1)
            if k:
                piece.update(title=s.get("title", ""), slug=None)
            out.append(piece)
    return out


def propose(project, sc, shots: list[dict]) -> list[Shot]:
    return save_breakdown(project, sc, keep_filed_cuts(project, sc, shots))


def propose_rules(project, sc) -> list[Shot]:
    els = elements_of(sc)
    return propose(project, sc, heuristic_shots(els, cast_of(els)))


def needs(project, sc, shot: Shot, files=None) -> dict:
    """What creating this shot's file needs: the scene's set and every character in the shot, each with a .blend."""
    files = files if files is not None else files_at(project)
    sets = [s for s in catalog(project, "setting", None, files)]
    chars = [c for c in catalog(project, "character", store_from_env(), files)]
    m = match_settings(sets, [{"name": sc.location or sc.heading, "scenes": [sc.order]}])
    set_slug = next(iter(m["matched"]), None)
    set_entry = next((s for s in sets if s["slug"] == set_slug), None)
    cm = match_characters(chars, [{"name": n, "scenes": [sc.order]} for n in shot.characters])
    missing = [c["name"] for c in cm["missing"]]
    no_blend = [c["name"] for c in chars if c["slug"] in cm["matched"] and not c["blend"]]
    problems = []
    if not set_entry:
        problems.append(f"No set for “{sc.location or sc.heading}” yet (create it in Sets)")
    elif not set_entry["blend"]:
        problems.append(f"The set {set_entry['name']} has no .blend file yet")
    if missing:
        problems.append("Characters not created yet: " + ", ".join(missing))
    if no_blend:
        problems.append("Characters without a .blend file yet: " + ", ".join(no_blend))
    return {"set": set_entry and {"slug": set_entry["slug"], "name": set_entry["name"], "blend": set_entry["blend"]},
            "characters": [{"slug": c["slug"], "name": c["name"], "blend": c["blend"], "spec": c["spec"]}
                           for c in chars if c["slug"] in cm["matched"]],
            "problems": problems, "ok": not problems}


def shot_dict(project, sc, shot: Shot, els: list[dict], files: dict, entries: dict) -> dict:
    in_range = shot.end < len(els)
    stale = not in_range or range_hash(els, shot.start, shot.end) != shot.text_hash
    has_file = file_of(shot.slug) in files
    n = needs(project, sc, shot, files) if not has_file else None
    return {"id": shot.id, "slug": shot.slug, "order": shot.order, "start": shot.start, "end": shot.end,
            "title": shot.title, "size": shot.size, "characters": shot.characters, "description": shot.description,
            "frames": shot.frames, "status": shot.status, "script_changed": stale, "has_file": has_file,
            "file": entries.get(shot.slug), "needs": n, "camera": camera_mark(shot, els) if in_range else None,
            "approved_by": shot.approved_by.username if shot.approved_by_id else None, "approved_at": shot.approved_at}
