"""What changed: each shot's motion issues new or gone over a window (VISION.md, feature scale: "what changed since
yesterday", and the realism bar). Report only.

A shot's Scene sheet carries its characters' motion check (dolly_core.motioncheck, in ``sheet["motion"]``: foot
slides, pops, foot slaps, toe drags, stiff joints, a dead stare, the mouth against the voice). The shot's file at the
window's start and at its end are each matched to their sheet (by scene_source, as the Board and continuity do), and
their issues compared by kind, character and joint: new ones (``first_check`` when the shot wasn't measured at the
start) and gone ones (only when the shot is still measured).
"""
from __future__ import annotations

import json

from dolly_core.scenes import scene_inputs, scene_source
from projects.revisions import files_at

from .models import DerivedFile, Shot

CACHE_S = 300


def _key(coll: str, i: dict) -> tuple:
    return (coll, i.get("kind"), i.get("joint"))


def motion_at(p, store, files: dict) -> dict[str, dict]:
    """{shot: {CHAR collection: [issues]}} for every shot whose file at ``files`` has a Scene sheet with its motion
    measured; a shot with no sheet (or none readable) isn't in it."""
    shots = list(Shot.objects.filter(project=p).order_by("order").values_list("slug", flat=True))
    sources = {s: scene_source(scene_inputs(files, s)) for s in shots if f"scenes/{s}/{s}.blend" in files}
    blobs = {d.source_hash: d.blob for d in DerivedFile.objects.filter(project=p, kind="sheet", source_hash__in=list(sources.values()))}
    out = {}
    for s, src in sources.items():
        if src not in blobs:
            continue
        try:
            motion = json.loads(store.get_bytes(blobs[src])).get("motion")
        except Exception:                          # noqa: BLE001 (an unreadable sheet is just not measured)
            continue
        if motion is None:
            continue
        out[s] = {c: list(m.get("issues") or []) for c, m in motion.items() if not m.get("skipped")}
    return out


def since(p, store, start, end) -> dict:
    """{"shots": [{"shot", "order", "new": [issue + "character"], "gone": [...]}], "new", "gone"} over the window,
    shots in shot-list order. Cached five minutes per pair of revisions and newest sheet."""
    empty = {"shots": [], "new": 0, "gone": 0}
    revs = list(p.revisions.filter(created__gte=start, created__lte=end).order_by("number"))
    if not revs:
        return empty
    base = p.revisions.filter(number__lt=revs[0].number).order_by("-number").first()
    from django.core.cache import cache
    newest = DerivedFile.objects.filter(project=p, kind="sheet").order_by("-id").values_list("id", flat=True).first()
    key = f"motion-since:{p.pk}:{base.number if base else 0}:{revs[-1].number}:{newest}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    then = motion_at(p, store, files_at(p, base.number) if base else {})
    now = motion_at(p, store, files_at(p, revs[-1].number))
    order = {s: i for i, s in enumerate(Shot.objects.filter(project=p).order_by("order").values_list("slug", flat=True))}
    name = lambda coll: coll.split("•", 1)[-1].strip() if "•" in coll else coll
    out, n_new, n_gone = [], 0, 0
    for shot, chars in now.items():
        was = then.get(shot)
        old = {_key(c, i) for c, iss in (was or {}).items() for i in iss}
        cur = {_key(c, i) for c, iss in chars.items() for i in iss}
        new = [dict(i, character=name(c), first_check=was is None) for c, iss in chars.items() for i in iss if _key(c, i) not in old]
        gone = [dict(i, character=name(c)) for c, iss in (was or {}).items() for i in iss if _key(c, i) not in cur]
        if new or gone:
            out.append({"shot": shot, "order": order.get(shot, 0), "new": new, "gone": gone})
            n_new, n_gone = n_new + len(new), n_gone + len(gone)
    out.sort(key=lambda x: x["order"])
    res = {"shots": out, "new": n_new, "gone": n_gone}
    cache.set(key, res, CACHE_S)
    return res
