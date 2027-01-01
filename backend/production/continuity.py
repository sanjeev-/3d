"""Continuity checks across a scene's shots (VISION.md, "At feature scale"), from data Dolly already has: each shot's
Scene sheet (what its .blend links and contains) and the script. Report only: nothing is changed, and nothing here
is a creative judgement; each issue says what differs and where.

- wardrobe: a character's file (which character .blend a shot links, or a local/appended copy) changes between
  consecutive shots of a scene;
- presence: a character speaks on screen in a shot's script lines but isn't in its file; or is in the shots either
  side of one but not in it (they may have left frame: shown as a note);
- time of day: the scene heading says one time and the set file a shot links is named for another (e.g. the heading
  says NIGHT, the shot links lounge_day.blend). Dolly can only tell when a set file's name says its time.
- screen direction, positions: see crossings() and mark_moves();
- eyelines: see eyelines(): the line between two characters crossed when one (or both) of them is off screen, so a
  look toward the other flips sides across a cut;
- props: a local object (not the set's own, not a floor) that moves more than PROP_MOVED between consecutive shots on
  the same set, or that is in the shots either side of one but not in it;
- dialogue timing: a recorded take that runs longer than its shot, past a cut, or within 0.2 s of one (timing.py).
"""
from __future__ import annotations

import json
import math
import re

from dolly_core.camera import project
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


CHEST = 1.3              # m above a character's mark: where its body is in frame, for which side of frame it's on
EDGE = 1.05              # past this (frame half-widths from the centre) a character is out of frame
SAME_SPOT = 0.06         # characters closer than this across the frame don't have a side relative to each other


MOVED = 0.5              # m across the floor: a mark that moves more than this between shots is noted


def sets_of(sheet: dict) -> frozenset:
    """The set files a shot links (its settings/ libraries): marks compare across shots only on the same set."""
    return frozenset(p for p in (project_path(lib) or "" for lib in sheet.get("libraries") or []) if p.startswith("settings/"))


def may_travel(c: dict) -> bool:
    """Whether anything keyed on the character's rig could move it across the floor in its shot. A sheet that says
    so (a clip's ``moves``) is taken at its word; otherwise any clip that spans frames might (a walk, a body take),
    and a one-frame action is a held pose."""
    for clip in c.get("clips") or []:
        if clip.get("muted"):
            continue
        if "moves" in clip:
            if clip["moves"]:
                return True
            continue
        r = clip.get("range")
        if not r or r[1] > r[0]:
            return True
    return False


def mark_moves(a: tuple, b: tuple) -> list[dict]:
    """Characters whose mark moves more than MOVED across the floor from shot a to shot b (each (slug, sheet)),
    when both shots are on the same set and neither keys anything that could walk them there."""
    (sa, ha), (sb, hb) = a, b
    if not sets_of(ha) or sets_of(ha) != sets_of(hb):
        return []
    marks = lambda h: {c["name"]: c for c in h.get("characters") or [] if c.get("mark")}
    ma, mb = marks(ha), marks(hb)
    out = []
    for name in sorted(set(ma) & set(mb)):
        (xa, ya, _), (xb, yb, _) = ma[name]["mark"], mb[name]["mark"]
        d = ((xb - xa) ** 2 + (yb - ya) ** 2) ** 0.5
        if d > MOVED and not may_travel(ma[name]) and not may_travel(mb[name]):
            out.append({"character": name, "distance": round(d, 2),
                        "message": f"{name}'s mark moves {d:.1f} m between {sa} and {sb}."})
    return out


PROP_MOVED = 0.3         # m: a local prop whose footprint centre moves more than this between shots is noted


def props_of(sheet: dict) -> dict:
    """{name: (x, y) footprint centre} of the shot's own objects: local (a linked object is the set's, the same in
    every shot that links it), not a floor or backdrop."""
    out = {}
    for o in (sheet.get("plan") or {}).get("objects") or []:
        if o.get("linked") or o.get("floor") or not o.get("min") or not o.get("max"):
            continue
        out[o["name"]] = ((o["min"][0] + o["max"][0]) / 2, (o["min"][1] + o["max"][1]) / 2)
    return out


def prop_moves(a: tuple, b: tuple) -> list[dict]:
    """Local props whose footprint centre moves more than PROP_MOVED from shot a to shot b (each (slug, sheet)), on the
    same set."""
    (sa, ha), (sb, hb) = a, b
    if not sets_of(ha) or sets_of(ha) != sets_of(hb):
        return []
    pa, pb = props_of(ha), props_of(hb)
    out = []
    for name in sorted(set(pa) & set(pb)):
        d = ((pb[name][0] - pa[name][0]) ** 2 + (pb[name][1] - pa[name][1]) ** 2) ** 0.5
        if d > PROP_MOVED:
            out.append({"prop": name, "distance": round(d, 2),
                        "message": f"“{name}” moves {d:.1f} m between {sa} and {sb} (fine if someone moves it)."})
    return out


def prop_gaps(a: tuple, b: tuple, c: tuple) -> list[dict]:
    """Local props in shots a and c but not in b, the three on the same set."""
    (sa, ha), (sb, hb), (sc, hc) = a, b, c
    if not sets_of(ha) or not sets_of(ha) == sets_of(hb) == sets_of(hc):
        return []
    pb = props_of(hb)
    return [{"prop": n, "message": f"“{n}” is in {sa} and {sc} but not in {sb}."}
            for n in sorted(set(props_of(ha)) & set(props_of(hc))) if n not in pb]


def camera_setups(sheet: dict) -> list[dict]:
    """The camera set-ups a shot file cuts between, in order (its camera-bound markers), else its active camera."""
    cams = {c["name"]: c for c in sheet.get("cameras") or [] if c.get("location") and c.get("rotation_euler")}
    out = []
    for sh in sheet.get("shots") or []:
        cam = cams.get(sh.get("camera"))
        if cam and not (out and out[-1]["name"] == cam["name"]):
            out.append(cam)
    if not out:
        out = [c for c in cams.values() if c.get("active")][:1]
    return out


def screen_x(sheet: dict, cam: dict, canon) -> dict:
    """{character: where it is across the frame (-1 left edge .. 1 right edge)} for the characters in frame."""
    res = sheet.get("resolution") or (1920, 804)
    cam = {"sensor_width": 36.0, "lens": 50.0, **cam}
    out = {}
    for c in sheet.get("characters") or []:
        m = c.get("mark")
        if not m:
            continue
        x, _ = project([m[0], m[1], m[2] + CHEST], cam, res)
        if abs(x) <= EDGE:
            out[canon(c["name"])] = x
    return out


def crossings(a: tuple, b: tuple) -> list[dict]:
    """Pairs of characters who swap sides of frame between set-up a and set-up b: each (label, {name: x})."""
    (la, xa), (lb, xb) = a, b
    both = sorted(set(xa) & set(xb))
    out = []
    for i, m in enumerate(both):
        for n in both[i + 1:]:
            da, db = xa[m] - xa[n], xb[m] - xb[n]
            if abs(da) < SAME_SPOT or abs(db) < SAME_SPOT or (da > 0) == (db > 0):
                continue
            side = lambda d: "left" if d < 0 else "right"
            out.append({"pair": [m, n], "message": f"{m} is screen {side(da)} of {n} in {la} and screen {side(db)} in {lb}: "
                                                   f"the camera crosses the line between them."})
    return out


IN_LINE = 0.2           # |sideways| / distance below this: the two stand nearly in line with the lens, no side to read


def sideways(sheet: dict, cam: dict, canon) -> tuple[dict, set]:
    """({character: camera-space x of its chest, metres to the right of the lens's axis}, {characters in frame}) for
    every character with a mark, in frame or not: where one would have to look, across the frame, to see another."""
    from dolly_core.camera import euler_matrix
    import numpy as np
    res = sheet.get("resolution") or (1920, 804)
    cam = {"sensor_width": 36.0, "lens": 50.0, **cam}
    m = euler_matrix(cam["rotation_euler"])
    side, seen = {}, set()
    for c in sheet.get("characters") or []:
        mk = c.get("mark")
        if not mk:
            continue
        pt = [mk[0], mk[1], mk[2] + CHEST]
        local = m.T @ (np.asarray(pt, float) - np.asarray(cam["location"], float))
        name = canon(c["name"])
        side[name] = (float(local[0]), float(local[2]))
        x, _ = project(pt, cam, res)
        if abs(x) <= EDGE:
            seen.add(name)
    return side, seen


def eyelines(a: tuple, b: tuple) -> list[dict]:
    """Across a cut from set-up a to set-up b, each (label, (sideways, in frame)): two characters in both files, at
    least one of them in frame each time and not both in frame both times (that's crossings()), whose look toward
    each other flips sides of frame: a close-up of Mira looking screen right at Viktor, then one looking screen left."""
    (la, (sa, fa)), (lb, (sb, fb)) = a, b
    both = sorted(set(sa) & set(sb))
    side = lambda d: "left" if d < 0 else "right"
    out = []
    for i, m in enumerate(both):
        for n in both[i + 1:]:
            if not ({m, n} & fa and {m, n} & fb) or {m, n} <= (fa & fb):
                continue
            look = []                                 # m -> n, sideways in each set-up, relative to their distance
            for sd in (sa, sb):
                (xm, zm), (xn, zn) = sd[m], sd[n]
                dist = math.hypot(xn - xm, zn - zm)
                look.append((xn - xm) / dist if dist > 1e-6 else 0.0)
            da, db = look
            if abs(da) < IN_LINE or abs(db) < IN_LINE or (da > 0) == (db > 0):
                continue
            x = m if m in fa else n                     # who we see looking, in each set-up
            y = m if m in fb else n
            ox, oy = (n if x == m else m), (n if y == m else m)
            dx, dy = (da if x == m else -da), (db if y == m else -db)
            if x == y:
                msg = (f"{x} looks screen {side(dx)} toward {ox} in {la} and screen {side(dy)} in {lb}: "
                       f"the eyelines don't match (the camera crosses the line between them).")
            else:
                msg = (f"{x} looks screen {side(dx)} toward {ox} in {la}, and {y} looks screen {side(dy)} toward {oy} in {lb}: "
                       f"looking at each other across a cut, they should look opposite ways (the camera crosses the line between them).")
            out.append({"pair": [m, n], "message": msg})
    return out


def check(p, store, scene_filter: str | None = None, files: dict | None = None) -> dict:
    """``files``: check the project as these files are (an earlier revision's, for What changed), with today's script
    and shot list; default the head revision's."""
    imp = current_import(p)
    if not imp:
        return {"script_imported": False, "scenes": [], "issues": 0}
    if files is None:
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
        # screen direction: across every cut, inside a shot file and from one shot file to the next
        setups = []                                  # (shot, label, {name: x}) in cut order
        for slug in checked:
            cams = camera_setups(sheets[slug])
            for cam in cams:
                label = f"{slug} ({cam['name']})" if len(cams) > 1 else slug
                setups.append((slug, label, screen_x(sheets[slug], cam, canon)))
        for (sa, la, xa), (sb, lb, xb) in zip(setups, setups[1:]):
            for x in crossings((la, xa), (lb, xb)):
                issues.append({"kind": "screen_direction", "severity": "warning", "character": " and ".join(x["pair"]),
                               "shots": [sa] if sa == sb else [sa, sb], "message": x["message"]})
        # eyelines: the same line, crossed while one of the two is off screen (a close-up and its reverse)
        looks = []
        for slug in checked:
            cams = camera_setups(sheets[slug])
            for cam in cams:
                looks.append((slug, f"{slug} ({cam['name']})" if len(cams) > 1 else slug, sideways(sheets[slug], cam, canon)))
        for (sa, la, xa), (sb, lb, xb) in zip(looks, looks[1:]):
            for x in eyelines((la, xa), (lb, xb)):
                issues.append({"kind": "eyeline", "severity": "note", "character": " and ".join(x["pair"]),
                               "shots": [sa] if sa == sb else [sa, sb], "message": x["message"]})
        # positions: a mark that moves between consecutive shots on the same set, with nothing keyed to explain it
        named = {slug: dict(sheets[slug], characters=[dict(c, name=canon(c["name"])) for c in sheets[slug].get("characters") or []])
                 for slug in checked}
        for a, b in zip(checked, checked[1:]):
            for x in mark_moves((a, named[a]), (b, named[b])):
                issues.append({"kind": "position", "severity": "note", "character": x["character"], "shots": [a, b],
                               "message": x["message"]})
        # props: a shot's own objects that move, or go missing, between shots on the same set
        for a, b in zip(checked, checked[1:]):
            for x in prop_moves((a, sheets[a]), (b, sheets[b])):
                issues.append({"kind": "prop", "severity": "note", "character": None, "prop": x["prop"], "shots": [a, b],
                               "message": x["message"]})
        for a, b, c in zip(checked, checked[1:], checked[2:]):
            for x in prop_gaps((a, sheets[a]), (b, sheets[b]), (c, sheets[c])):
                issues.append({"kind": "prop", "severity": "note", "character": None, "prop": x["prop"], "shots": [a, b, c],
                               "message": x["message"]})
        # dialogue timing: a recorded take that doesn't fit its shot's frames
        from .performance import read as read_perf
        from .timing import shot_issues
        for slug in checked:
            issues += shot_issues(read_perf(p, slug, files)["items"], sheets[slug], slug, canon)
        order = {"warning": 0, "note": 1}
        issues.sort(key=lambda i: (order[i["severity"]], [s.slug for s in mine].index(i["shots"][0])))
        out.append({"id": sid, "order": sc.order, "heading": sc.heading, "time_of_day": sc.time_of_day,
                    "checked": checked, "unchecked": unchecked, "issues": issues})
    return {"script_imported": True, "scenes": out, "issues": sum(len(s["issues"]) for s in out)}


AREAS_CHECKED = ("scenes/", "characters/", "settings/")       # what continuity reads from the files


def _issue_key(i: dict) -> tuple:
    """The same issue in two checks: what it is and where (not its message, whose numbers can shift a little)."""
    return (i["kind"], i.get("character"), i.get("prop"), tuple(i["shots"]))


def since(p, store, start, end) -> dict:
    """For What changed: continuity issues new or gone over the window, by scene, checking the files at the window's
    start and at its end against today's script and shot list. An issue in a shot that wasn't checked at the start
    (no file or no sheet yet) is new but ``first_check``; one whose shots aren't checked any more isn't counted as
    gone. {"scenes": [{"id", "order", "heading", "new": [issue], "gone": [issue]}], "new", "gone"}. Report only."""
    empty = {"scenes": [], "new": 0, "gone": 0}
    revs = list(p.revisions.filter(created__gte=start, created__lte=end).order_by("number"))
    if not revs or current_import(p) is None:
        return empty
    base = p.revisions.filter(number__lt=revs[0].number).order_by("-number").first()
    then = files_at(p, base.number) if base else {}
    now = files_at(p, revs[-1].number)
    seen = lambda f: {k: v for k, v in f.items() if k.startswith(AREAS_CHECKED)}
    if seen(then) == seen(now):
        return empty
    # What changed refreshes every minute: the two checks (every shot's sheet read twice) are kept for up to five
    # minutes per pair of revisions, script import, newest sheet and shot list (an edit to a shot's range can lag)
    from django.core.cache import cache
    newest = DerivedFile.objects.filter(project=p, kind="sheet").order_by("-id").values_list("id", flat=True).first()
    shots = ",".join(f"{s}:{a}-{b}" for s, a, b in Shot.objects.filter(project=p).order_by("order").values_list("slug", "start", "end"))
    import hashlib
    key = (f"continuity-since:{p.pk}:{base.number if base else 0}:{revs[-1].number}:{current_import(p).id}:{newest}:"
           + hashlib.sha1(shots.encode()).hexdigest()[:12])
    hit = cache.get(key)
    if hit is not None:
        return hit
    out = _since(p, store, then, now)
    cache.set(key, out, 300)
    return out


def _since(p, store, then: dict, now: dict) -> dict:
    before = {sc["id"]: sc for sc in check(p, store, files=then)["scenes"]}
    out, n_new, n_gone = [], 0, 0
    for sc in check(p, store, files=now)["scenes"]:
        was = before.get(sc["id"]) or {"issues": [], "checked": []}
        old = {_issue_key(i) for i in was["issues"]}
        cur = {_issue_key(i) for i in sc["issues"]}
        new = [dict(i, first_check=not set(i["shots"]) <= set(was["checked"])) for i in sc["issues"] if _issue_key(i) not in old]
        gone = [i for i in was["issues"] if _issue_key(i) not in cur and set(i["shots"]) <= set(sc["checked"])]
        if new or gone:
            out.append({"id": sc["id"], "order": sc["order"], "heading": sc["heading"], "new": new, "gone": gone})
            n_new, n_gone = n_new + len(new), n_gone + len(gone)
    return {"scenes": out, "new": n_new, "gone": n_gone}


NEW_HOURS = 24                      # the Board marks a continuity issue that is new in this long


def mark_new(p, store, result: dict, hours: int = NEW_HOURS) -> dict:
    """For the Board: tag each issue of a ``check`` result ``new`` when it came in over the last ``hours`` (``since``,
    cached), and count them (``result["new"]``, warnings in ``result["new_warnings"]``). Report only."""
    from django.utils import timezone
    import datetime as dt
    end = timezone.now()
    fresh = {sc["id"]: {_issue_key(i) for i in sc["new"]} for sc in since(p, store, end - dt.timedelta(hours=hours), end)["scenes"]}
    n = w = 0
    for sc in result.get("scenes", []):
        keys = fresh.get(sc["id"], set())
        for i in sc["issues"]:
            i["new"] = _issue_key(i) in keys
            n += i["new"]
            w += i["new"] and i["severity"] == "warning"
    result["new"], result["new_warnings"], result["new_hours"] = n, w, hours
    return result
