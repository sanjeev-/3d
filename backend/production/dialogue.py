"""A character's dialogue (VISION.md: voices and dialogue): every line the script gives them, in script order, with the
shot it falls in, the voice it would use and the recorded takes already uploaded for that shot, each with how it fits
the shot's frames (timing.py: too long, past a cut, close to one). Read-only: nothing
is generated or recorded here; it shows what is ready and what is missing. ``takes`` lists each recorded take once,
against its shot's cuts, with the start frame Dolly proposes when it doesn't fit (approved through the Performance
panel's endpoint, ``…/performance/<take>/start/``)."""
from __future__ import annotations

import re

from dolly_core.config import store_from_env
from dolly_core.screenplay.model import cue_name

from dolly_core.voices import readiness
from projects.revisions import files_at
from screenplay.services import current_import

from .services import catalog, norm
from .shots import DEFAULT_FPS
from .timing import SEVERITY, current_sheet, fit, needs_reapply, propose_start

EXTENSION = re.compile(r"\((V\.?O\.?|O\.?S\.?|O\.?C\.?|ON PHONE|PRE-?LAP|FILTERED)\)", re.I)


def _keys(entry: dict) -> set[str]:
    return {norm(k) for k in [entry["slug"], entry["name"], *entry["aliases"]] if k}


def character_dialogue(project, slug: str) -> dict | None:
    """None when there's no such character. Lines: {"scene", "scene_number", "heading", "element", "cue", "extension",
    "parenthetical", "text", "before": the line it answers {cue, text} (someone else's, just before) | None,
    "shot": {slug, title, has_file, seconds: its length (the Scene sheet's when timed, else the script's estimate),
    timed} | None, "takes": [...]}."""
    store = store_from_env()
    files = files_at(project) if project.head_revision else {}
    entry = next((e for e in catalog(project, "character", store, files) if e["slug"] == slug), None)
    if entry is None:
        return None
    return _dialogue(project, [entry], store, files)[slug]


def dialogue_counts(project, entries: list[dict], store, files: dict) -> dict[str, dict]:
    """For the Characters list, every character at once (one pass over the script, each shot's takes and sheet read
    once): {slug: {"lines", "recorded", "takes", "takes_off": takes that don't fit their shot (too long, past a cut),
    "takes_near": takes close to a cut, "no_lip_sync": takes with no lip sync approved or on its way}}. Empty when no
    script is imported."""
    out = {}
    for slug, d in _dialogue(project, entries, store, files, proposals=False).items():
        if not d["imported"]:
            return {}
        sev = [SEVERITY.get(t["fit"]["state"]) for t in d["takes"]]
        out[slug] = {"lines": d["counts"]["lines"], "recorded": d["counts"]["recorded"], "takes": len(d["takes"]),
                     "takes_off": sev.count("warning"), "takes_near": sev.count("note"),
                     "no_lip_sync": sum(1 for t in d["takes"] if t["lip_sync"]["state"] in LIP_SYNC_TODO)}
    return out


def scene_dialogue(project, sc) -> dict:
    """Every line in one script scene, whoever speaks it, in script order: the Dialogue panel's lines (shot, the line
    it answers, takes heard) with ``character`` {slug, name} (slug None for a cue with no character in the project
    yet: its lines can't have a take), for a scene's recording sheet with several actors. Read-only."""
    store = store_from_env()
    files = files_at(project) if project.head_revision else {}
    entries = catalog(project, "character", store, files)
    known = set().union(*(_keys(e) for e in entries)) if entries else set()
    extra, seen = [], set()
    for el in sc.elements.order_by("order"):                 # cues with no character yet still have lines to record
        if el.type == "character" and (n := norm(cue_name(el.text))) and n not in known and n not in seen:
            seen.add(n)
            extra.append({"slug": f"cue:{n}", "name": cue_name(el.text).title(), "aliases": [], "spec": {}})
    by = _dialogue(project, entries + extra, store, files, proposals=False)
    lines = []
    for e in entries + extra:
        for line in by[e["slug"]]["lines"]:
            if line["scene"] == str(sc.dolly_id):
                lines.append(dict(line, character={"slug": None if e["slug"].startswith("cue:") else e["slug"], "name": e["name"]}))
    lines.sort(key=lambda l: l["element"])
    recorded = sum(1 for l in lines if any(t["heard"] > 0 for t in l["takes"]))
    return {"scene": {"id": str(sc.dolly_id), "number": sc.order + 1, "heading": sc.heading},
            "imported": current_import(project) is not None, "lines": lines,
            "counts": {"lines": len(lines), "recorded": recorded, "characters": len({l["character"]["name"] for l in lines})}}


def dialogue_by_shot(project, store, files: dict) -> dict[str, dict[str, dict]]:
    """For the Board: each shot's lines by character, how many have a recorded take, and of those how many are lip
    synced (a take heard on the line has its lip sync approved) or still to lip sync (none approved or on its way), and
    how many have a lip sync (approved or waiting) whose mouth doesn't follow the take's voice:
    {shot: {name: {"lines", "recorded", "lip_synced", "to_lip_sync", "off_voice"}}}, from the same pass as the Dialogue panel
    (every character at once; no Scene sheets read: only whether a take was heard on the line). Only characters in the
    project: a cue with no character can't be recorded."""
    entries = catalog(project, "character", store, files)
    out: dict[str, dict[str, dict]] = {}
    for d in _dialogue(project, entries, store, files, proposals=False, sheets=False).values():
        sync = {(t["shot"], t["item"]): t["lip_sync"]["state"] for t in d["takes"]}
        off = {(t["shot"], t["item"]) for t in d["takes"] if t["lip_sync"]["state"] in ("pending", "approved")
               and (t["lip_sync"].get("voice") or {}).get("ok") is False}
        for line in d["lines"]:
            if line["shot"]:
                c = out.setdefault(line["shot"]["slug"], {}).setdefault(
                    d["character"]["name"], {"lines": 0, "recorded": 0, "lip_synced": 0, "to_lip_sync": 0, "off_voice": 0})
                c["lines"] += 1
                heard = [sync.get((line["shot"]["slug"], t["item"]), "none") for t in line["takes"] if t["heard"] > 0]
                if heard:
                    c["recorded"] += 1
                    c["lip_synced"] += "approved" in heard
                    c["to_lip_sync"] += all(x in LIP_SYNC_TODO for x in heard)
                    c["off_voice"] += any((line["shot"]["slug"], t["item"]) in off for t in line["takes"] if t["heard"] > 0)
    return out


def _dialogue(project, entries: list[dict], store, files: dict, proposals: bool = True, sheets: bool = True) -> dict[str, dict]:
    """Each character's dialogue (``character_dialogue``), by slug, from one pass over the script. ``proposals``:
    also each take's proposed start frame (the Dialogue panel's; the list doesn't need it). ``sheets``: read each
    shot's Scene sheet for its length and how its takes fit (the Board, which only counts recorded lines, doesn't)."""
    from .models import Shot
    from .performance import read as read_perf
    keys_of = {e["slug"]: _keys(e) for e in entries}
    outs = {}
    for e in entries:
        voice = e["spec"].get("voice") if isinstance(e["spec"].get("voice"), dict) else None
        outs[e["slug"]] = {"character": {"slug": e["slug"], "name": e["name"]}, "voice": voice, "voice_status": readiness(voice),
                           "imported": False, "lines": [], "timing": [], "takes": []}
    imp = current_import(project)
    if imp is None:
        return outs
    for o in outs.values():
        o["imported"] = True
    every_key = set().union(*keys_of.values()) if keys_of else set()
    shots_by_scene: dict = {}
    for sh in Shot.objects.filter(project=project).order_by("order"):
        shots_by_scene.setdefault(str(sh.scene_id), []).append(sh)
    perf_cache: dict = {}
    sheet_cache: dict = {}

    def sheet_of(shot_slug: str) -> dict | None:
        if not sheets:
            return None
        if shot_slug not in sheet_cache:
            sheet_cache[shot_slug] = current_sheet(project, store, files, shot_slug)
        return sheet_cache[shot_slug]

    def perf_items(shot_slug: str) -> list[dict]:
        if shot_slug not in perf_cache:
            perf_cache[shot_slug] = [i for i in read_perf(project, shot_slug, files)["items"] if i.get("kind") == "audio"]
        return perf_cache[shot_slug]

    def takes_in(shot_slug: str, keys: set[str]) -> list[dict]:
        """The shot's dialogue audio items for this character (performance.json)."""
        return [i for i in perf_items(shot_slug) if norm(i.get("character_name", "")) in keys
                or norm(i.get("character", "").replace("CHAR •", "")) in keys]

    for sc in imp.scenes.order_by("order").prefetch_related("elements"):
        speaker, cue, paren = None, "", ""
        said = None                                     # the scene's last line, for a line's cue (the recording sheet)
        for i, el in enumerate(sc.elements.order_by("order")):
            if el.type == "character":
                cue, paren = el.text.strip(), ""
                speaker = norm(cue_name(el.text))
                continue
            if el.type == "parenthetical":
                paren = el.text.strip()
                continue
            if el.type != "dialogue":
                speaker = None                          # action, a heading, a transition: the speech is over
                continue
            before, said = said, {"speaker": speaker, "cue": cue_name(cue) if cue else "", "text": el.text}
            if speaker not in every_key:
                paren = ""
                continue
            shot = next((s for s in shots_by_scene.get(str(sc.dolly_id), []) if s.start <= i <= s.end), None)
            for e in entries:
                keys = keys_of[e["slug"]]
                if speaker not in keys:
                    continue
                line = {"scene": str(sc.dolly_id), "scene_number": sc.order + 1, "heading": sc.heading, "element": i,
                        "cue": cue, "extension": (m.group(1).upper().replace(".", "") if (m := EXTENSION.search(cue)) else ""),
                        "parenthetical": paren, "text": el.text, "shot": None, "takes": [],
                        "before": {"cue": before["cue"], "text": before["text"]} if before and before["speaker"] not in keys else None}
                if shot:
                    has_file = f"scenes/{shot.slug}/{shot.slug}.blend" in files
                    fr = ((sheet_of(shot.slug) if has_file else None) or {}).get("frame_range")
                    timed = bool(fr and len(fr) == 2)
                    fps = float(((sheet_of(shot.slug) if has_file else None) or {}).get("fps") or DEFAULT_FPS)
                    frames = (int(fr[1]) - int(fr[0]) + 1) if timed else int(shot.frames or 0)
                    line["shot"] = {"slug": shot.slug, "title": shot.title, "has_file": has_file,
                                    "seconds": round(frames / fps, 1) if frames else None, "timed": timed}
                    for it in takes_in(shot.slug, keys) if has_file else []:
                        tr = it.get("transcript") or {}
                        heard = next((l for l in tr.get("lines", []) if l.get("element") == i), None)
                        line["takes"].append({"item": it["id"], "name": it["name"], "transcribed": bool(tr),
                                              "heard": round(float(heard["matched"]), 2) if heard and heard.get("matched") else 0.0,
                                              "start": heard.get("start") if heard else None,
                                              "fit": {k: v for k, v in fit(it, sheet_of(shot.slug), shot.slug, e["name"]).items()
                                                      if k in ("state", "message")}})
                outs[e["slug"]]["lines"].append(line)
            paren = ""
    for e in entries:
        out, keys = outs[e["slug"]], keys_of[e["slug"]]
        lines = out["lines"]
        out["counts"] = {"lines": len(lines), "scenes": len({l["scene"] for l in lines}),
                         "in_shots": sum(1 for l in lines if l["shot"]),
                         "with_file": sum(1 for l in lines if l["shot"] and l["shot"]["has_file"]),
                         "recorded": sum(1 for l in lines if any(t["heard"] > 0 for t in l["takes"]))}
        seen = set()                                    # each take, once: against its shot, and what's proposed
        for l in lines:
            for t in l["takes"]:
                shot = l["shot"]["slug"]
                if (shot, t["item"]) in seen:
                    continue
                seen.add((shot, t["item"]))
                if t["fit"]["message"]:
                    out["timing"].append({"shot": shot, "item": t["item"], "name": t["name"], **t["fit"]})
                it = next(x for x in takes_in(shot, keys) if x["id"] == t["item"])
                sheet = sheet_of(shot)
                out["takes"].append({"shot": shot, "item": t["item"], "name": t["name"], "start_frame": int(it.get("start_frame") or 1),
                                     "scene_number": l["scene_number"], "fit": fit(it, sheet, shot, e["name"]),
                                     "applied": it.get("applied") or [], "transcribed": bool((it.get("transcript") or {}).get("words")),
                                     **({"start_proposal": propose_start(it, sheet), "reapply": needs_reapply(it)} if proposals else {})})
    _lip_sync(project, [t for o in outs.values() for t in o["takes"]])
    return outs


LIP_SYNC_TODO = ("none", "rejected", "conflict")       # a take with nothing approved or on its way


def _lip_sync(project, takes: list[dict]) -> None:
    """Each take's lip sync (``take["lip_sync"]``, replacing its ``applied`` list): {"state": "none" | "applying" (a
    perf.apply job queued or running) | "pending" (applied, its change waiting for you) | "approved" | "rejected" |
    "conflict", "start_frame": where it was last applied, "voice": how its mouth reads against the take's voice, when
    that application was checked ({"ok", "from", "issues", "first", "skipped"})}, from its last application. One query for the changes, one
    for the jobs, whatever the number of takes."""
    from changes.models import ChangesetItem
    from jobs.models import Job
    if not takes:
        return
    jobs = [a["job"] for t in takes for a in t["applied"] if a.get("job")]
    items = {ci.changeset.job_id: ci for ci in
             ChangesetItem.objects.filter(changeset__job_id__in=jobs).select_related("changeset")} if jobs else {}
    states = {j: ci.state for j, ci in items.items()}
    running = {((j.params or {}).get("shot"), (j.params or {}).get("item")) for j in
               Job.objects.filter(project=project, type="perf.apply").exclude(status__in=list(Job.FINISHED))}
    for t in takes:
        last = t.pop("applied")[-1:] or [None]
        a = last[0]
        state = "applying" if (t["shot"], t["item"]) in running else (states.get(a["job"], "pending") if a else "none")
        t["lip_sync"] = {"state": state, "start_frame": a.get("start_frame") if a else None}
        voice = (((items[a["job"]].checks or {}).get("lipsync") or {}).get("voice")
                 if a and a.get("job") in items and state != "applying" else None)
        if voice:                                  # how its mouth reads against the take's voice (dolly_core.lipcheck)
            issues = voice.get("issues") or []
            t["lip_sync"]["voice"] = {"ok": bool(voice.get("ok")), "from": voice.get("from", "audio"), "issues": len(issues),
                                      "first": issues[0]["text"] if issues else "", "skipped": voice.get("skipped")}


def dialogue_since(project, start, end) -> list[dict]:
    """For What changed: the dialogue takes added to shots in the window, by character, from the revisions'
    ``performance.json`` before and after each one (a take is new when its id wasn't in the shot's file before), and
    each character's lines recorded at the window's start and end: [{"character": {slug, name} (slug None for a take
    whose character isn't in the project), "takes", "shots": [slugs, in the order recorded], "at": the latest,
    "recorded_before", "recorded", "lines"}], the latest first. Read-only."""
    import json

    from projects.models import RevisionFile
    from .performance import read as read_perf
    revs = list(project.revisions.filter(created__gte=start, created__lte=end).order_by("number"))
    if not revs:
        return []
    base = project.revisions.filter(number__lt=revs[0].number).order_by("-number").first()
    chain = ([base] if base else []) + revs
    perf: dict[int, dict[str, str]] = {r.id: {} for r in chain}       # each revision's performance.json files: {shot: hash}
    for rid, path, h in RevisionFile.objects.filter(revision__in=chain, area="scenes", path__endswith="/performance.json").values_list(
            "revision_id", "path", "sha256"):
        parts = path.split("/")
        if len(parts) == 3:
            perf[rid][parts[1]] = h
    store = store_from_env()
    blobs: dict[str, list[dict]] = {}

    def audio(h: str | None) -> list[dict]:
        if not h:
            return []
        if h not in blobs:
            try:
                blobs[h] = [i for i in json.loads(store.get_bytes(h)).get("items", []) if i.get("kind") == "audio"]
            except Exception:
                blobs[h] = []
        return blobs[h]

    added: list[tuple] = []                                           # (revision, shot, take)
    before = perf[base.id] if base else {}
    for r in revs:
        now = perf[r.id]
        for shot, h in now.items():
            if h != before.get(shot):
                old = {i.get("id") for i in audio(before.get(shot))}
                added += [(r, shot, i) for i in audio(h) if i.get("id") not in old]
        before = now
    if not added:
        return []
    files_end = files_at(project, revs[-1].number)
    entries = catalog(project, "character", store, files_end)
    keys_of = {e["slug"]: _keys(e) for e in entries}

    def who(take: dict) -> tuple[str | None, str]:
        for k in (take.get("character_name", ""), take.get("character", "").replace("CHAR •", "")):
            n = norm(k)
            for e in entries:
                if n and n in keys_of[e["slug"]]:
                    return e["slug"], e["name"]
        name = (take.get("character_name") or take.get("character", "").replace("CHAR •", "")).strip()
        return None, name or "No character"

    out: dict[tuple, dict] = {}
    for r, shot, take in added:
        slug, name = who(take)
        o = out.setdefault((slug, name), {"character": {"slug": slug, "name": name}, "takes": 0, "shots": [], "at": r.created})
        o["takes"] += 1
        o["at"] = max(o["at"], r.created)
        if shot not in o["shots"]:
            o["shots"].append(shot)
    # lines recorded at the start and at the end (the script as imported now; only whether each line was heard)
    now_d = _dialogue(project, entries, store, files_end, proposals=False, sheets=False)
    then_d = _dialogue(project, entries, store, files_at(project, base.number), proposals=False, sheets=False) if base else {}
    for (slug, _), o in out.items():
        d = now_d.get(slug)
        o["lines"] = d["counts"]["lines"] if d and d["imported"] else None
        o["recorded"] = d["counts"]["recorded"] if d and d["imported"] else None
        t = then_d.get(slug)
        o["recorded_before"] = t["counts"]["recorded"] if t and t["imported"] else (0 if o["recorded"] is not None else None)
    return sorted(out.values(), key=lambda o: o["at"], reverse=True)
