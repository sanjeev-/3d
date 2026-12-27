"""Dialogue that doesn't fit its shot (VISION.md, voices and dialogue: "timing them"). A recorded take with a
transcript sits in its shot at a frame (where it was applied, else where it was uploaded to start); the shot's Scene
sheet gives the shot's frames and rate. A take whose speech runs longer than the shot, starts before it or runs past
its end, or starts or ends within NEAR_CUT of a cut, is named. Report only: nothing is moved or trimmed, and where
the line should sit is the filmmaker's call.
"""
from __future__ import annotations

import json

NEAR_CUT = 0.2          # s: speech this close to a cut is clipped by it, or reads as clipped


def take_start(item: dict) -> int:
    """The shot frame the take's audio starts on: where it was last applied (lip sync), else where it was uploaded."""
    applied = [a for a in item.get("applied") or [] if a.get("start_frame") is not None]
    return int(applied[-1]["start_frame"] if applied else item.get("start_frame") or 1)


def speech_span(transcript: dict | None) -> tuple[float, float] | None:
    """Seconds from the start of the take to its first and last spoken word (the words, else the script lines it
    matched, else the whole take). None when there's no transcript."""
    if not transcript:
        return None
    words = [w for w in transcript.get("words") or [] if w.get("start") is not None and w.get("end") is not None]
    if words:
        return float(words[0]["start"]), float(words[-1]["end"])
    lines = [x for x in transcript.get("lines") or [] if x.get("start") is not None and x.get("end") is not None]
    if lines:
        return min(float(x["start"]) for x in lines), max(float(x["end"]) for x in lines)
    if transcript.get("duration"):
        return 0.0, float(transcript["duration"])
    return None


def fit(item: dict, sheet: dict | None, shot: str, who: str = "") -> dict:
    """How a take sits in its shot: {"state": fits | too_long | before_cut | past_cut | near_cut | untimed | no_sheet,
    "message", "speech": [start, end] in seconds from the shot's first frame, "shot_seconds", "take_seconds"}."""
    who = who or item.get("character_name") or "The character"
    span = speech_span(item.get("transcript"))
    if span is None:
        return {"state": "untimed", "message": None}
    fr = (sheet or {}).get("frame_range")
    if not fr or len(fr) != 2:
        return {"state": "no_sheet", "message": None}
    fps = float(sheet.get("fps") or 24)
    first, last = int(fr[0]), int(fr[1])
    length = (last - first + 1) / fps
    offset = (take_start(item) - first) / fps
    s, e = offset + span[0], offset + span[1]
    out = {"speech": [round(s, 3), round(e, 3)], "shot_seconds": round(length, 3), "take_seconds": round(span[1] - span[0], 3)}
    if span[1] - span[0] > length:
        return {**out, "state": "too_long", "message": f"{who}'s take runs {span[1] - span[0]:.1f} s; {shot} is {length:.1f} s."}
    if s < 0:
        return {**out, "state": "before_cut", "message": f"{who}'s line starts {-s:.1f} s before {shot} does (frame {first})."}
    if e > length:
        return {**out, "state": "past_cut", "message": f"{who}'s line runs {e - length:.1f} s past the end of {shot} (frame {last})."}
    if s < NEAR_CUT:
        return {**out, "state": "near_cut", "message": f"{who}'s line starts {s:.2f} s after the cut into {shot}."}
    if length - e < NEAR_CUT:
        return {**out, "state": "near_cut", "message": f"{who}'s line ends {length - e:.2f} s before the cut out of {shot}."}
    return {**out, "state": "fits", "message": None}


SEVERITY = {"too_long": "warning", "before_cut": "warning", "past_cut": "warning", "near_cut": "note"}


def current_sheet(project, store, files: dict, shot: str) -> dict | None:
    """The Scene sheet of the shot's current version (None when it hasn't been prepared since it last changed)."""
    from dolly_core.scenes import scene_inputs, scene_source
    from .models import DerivedFile
    if f"scenes/{shot}/{shot}.blend" not in files:
        return None
    d = DerivedFile.objects.filter(project=project, kind="sheet", source_hash=scene_source(scene_inputs(files, shot))).first()
    try:
        return json.loads(store.get_bytes(d.blob)) if d else None
    except Exception:                                   # noqa: BLE001 (an unreadable sheet is just not checked)
        return None


def shot_issues(items: list[dict], sheet: dict | None, shot: str, canon=lambda n: n) -> list[dict]:
    """Continuity-style issues for a shot's dialogue takes that don't fit it."""
    out = []
    for it in items:
        if it.get("kind") != "audio":
            continue
        name = canon(it.get("character_name") or "") or "A character"
        f = fit(it, sheet, shot, name)
        if f["state"] in SEVERITY:
            out.append({"kind": "dialogue_timing", "severity": SEVERITY[f["state"]], "character": name, "shots": [shot],
                        "take": it.get("name", ""), "message": f["message"]})
    return out
