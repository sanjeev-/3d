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
from .timing import current_sheet, fit, needs_reapply, propose_start

EXTENSION = re.compile(r"\((V\.?O\.?|O\.?S\.?|O\.?C\.?|ON PHONE|PRE-?LAP|FILTERED)\)", re.I)


def _keys(entry: dict) -> set[str]:
    return {norm(k) for k in [entry["slug"], entry["name"], *entry["aliases"]] if k}


def character_dialogue(project, slug: str) -> dict | None:
    """None when there's no such character. Lines: {"scene", "scene_number", "heading", "element", "cue", "extension",
    "parenthetical", "text", "before": the line it answers {cue, text} (someone else's, just before) | None,
    "shot": {slug, title, has_file, seconds: its length (the Scene sheet's when timed, else the script's estimate),
    timed} | None, "takes": [...]}."""
    from .models import Shot
    from .performance import read as read_perf
    store = store_from_env()
    files = files_at(project) if project.head_revision else {}
    entry = next((e for e in catalog(project, "character", store, files) if e["slug"] == slug), None)
    if entry is None:
        return None
    keys = _keys(entry)
    voice = entry["spec"].get("voice") if isinstance(entry["spec"].get("voice"), dict) else None
    out = {"character": {"slug": slug, "name": entry["name"]}, "voice": voice, "voice_status": readiness(voice),
           "imported": False, "lines": [], "timing": [], "takes": []}
    imp = current_import(project)
    if imp is None:
        return out
    out["imported"] = True
    shots_by_scene: dict = {}
    for sh in Shot.objects.filter(project=project).order_by("order"):
        shots_by_scene.setdefault(str(sh.scene_id), []).append(sh)
    perf_cache: dict = {}
    sheet_cache: dict = {}

    def sheet_of(shot_slug: str) -> dict | None:
        if shot_slug not in sheet_cache:
            sheet_cache[shot_slug] = current_sheet(project, store, files, shot_slug)
        return sheet_cache[shot_slug]

    def takes_in(shot_slug: str) -> list[dict]:
        """The shot's dialogue audio items for this character (performance.json)."""
        if shot_slug not in perf_cache:
            items = read_perf(project, shot_slug, files)["items"]
            perf_cache[shot_slug] = [i for i in items if i.get("kind") == "audio"
                                     and (norm(i.get("character_name", "")) in keys
                                          or norm(i.get("character", "").replace("CHAR •", "")) in keys)]
        return perf_cache[shot_slug]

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
            if speaker not in keys:
                continue
            shot = next((s for s in shots_by_scene.get(str(sc.dolly_id), []) if s.start <= i <= s.end), None)
            line = {"scene": str(sc.dolly_id), "scene_number": sc.order + 1, "heading": sc.heading, "element": i,
                    "cue": cue, "extension": (m.group(1).upper().replace(".", "") if (m := EXTENSION.search(cue)) else ""),
                    "parenthetical": paren, "text": el.text, "shot": None, "takes": [],
                    "before": {"cue": before["cue"], "text": before["text"]} if before and before["speaker"] not in keys else None}
            paren = ""
            if shot:
                has_file = f"scenes/{shot.slug}/{shot.slug}.blend" in files
                fr = ((sheet_of(shot.slug) if has_file else None) or {}).get("frame_range")
                timed = bool(fr and len(fr) == 2)
                fps = float(((sheet_of(shot.slug) if has_file else None) or {}).get("fps") or DEFAULT_FPS)
                frames = (int(fr[1]) - int(fr[0]) + 1) if timed else int(shot.frames or 0)
                line["shot"] = {"slug": shot.slug, "title": shot.title, "has_file": has_file,
                                "seconds": round(frames / fps, 1) if frames else None, "timed": timed}
                for it in takes_in(shot.slug) if has_file else []:
                    tr = it.get("transcript") or {}
                    heard = next((l for l in tr.get("lines", []) if l.get("element") == i), None)
                    line["takes"].append({"item": it["id"], "name": it["name"], "transcribed": bool(tr),
                                          "heard": round(float(heard["matched"]), 2) if heard and heard.get("matched") else 0.0,
                                          "start": heard.get("start") if heard else None,
                                          "fit": {k: v for k, v in fit(it, sheet_of(shot.slug), shot.slug, entry["name"]).items()
                                                  if k in ("state", "message")}})
            out["lines"].append(line)
    lines = out["lines"]
    out["counts"] = {"lines": len(lines), "scenes": len({l["scene"] for l in lines}),
                     "in_shots": sum(1 for l in lines if l["shot"]),
                     "with_file": sum(1 for l in lines if l["shot"] and l["shot"]["has_file"]),
                     "recorded": sum(1 for l in lines if any(t["heard"] > 0 for t in l["takes"]))}
    seen = set()                                        # each take, once: against its shot, and what's proposed
    for l in lines:
        for t in l["takes"]:
            shot = l["shot"]["slug"]
            if (shot, t["item"]) in seen:
                continue
            seen.add((shot, t["item"]))
            if t["fit"]["message"]:
                out["timing"].append({"shot": shot, "item": t["item"], "name": t["name"], **t["fit"]})
            it = next(x for x in takes_in(shot) if x["id"] == t["item"])
            sheet = sheet_of(shot)
            out["takes"].append({"shot": shot, "item": t["item"], "name": t["name"], "start_frame": int(it.get("start_frame") or 1),
                                 "scene_number": l["scene_number"], "fit": fit(it, sheet, shot, entry["name"]),
                                 "start_proposal": propose_start(it, sheet), "reapply": needs_reapply(it)})
    return out
