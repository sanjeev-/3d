"""Shot breakdowns: a script scene split into shots, each a contiguous range of its script elements.

The script stays the source of truth. A shot points at element positions ``start``..``end`` (inclusive) of its
scene and keeps a hash of that text, so a later script edit flags the shots it touches. Shared by Django (saving and
checking breakdowns) and the workers (proposing them with Claude).
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Iterable

SIZES = ("unspecified", "wide", "full", "medium", "close", "extreme close", "insert", "over the shoulder", "two shot")


def range_hash(elements: list[dict], start: int, end: int) -> str:
    text = "\n".join(f"{e['type']}|{e['text']}" for e in elements[start:end + 1])
    return hashlib.sha256(text.encode()).hexdigest()


def cue_name(text: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*", " ", text).strip().upper()


def heuristic_shots(elements: list[dict], characters: Iterable[str] = ()) -> list[dict]:
    """The script's own cuts, without a model: every shot line (MEDIUM - ON VIKTOR, INSERT - ...) and every camera
    direction written into an action line (MEDIUM WIDE, LOW: ...) starts a shot that runs to the next cut; the lines
    before the first cut are one shot. A scene with no marked cuts is one shot. Nothing is invented."""
    characters = list(characters)
    cuts = [i for i, e in enumerate(elements) if is_cut(e)]
    starts = sorted(set([0] + cuts))
    if len(starts) > 1 and all(elements[i]["type"] == "scene_heading" for i in range(starts[0], starts[1])):
        starts = [0] + starts[2:]                 # a scene heading alone isn't a shot: it opens the first one
    out = []
    for k, a in enumerate(starts):
        b = (starts[k + 1] - 1) if k + 1 < len(starts) else len(elements) - 1
        s = {"start": a, "end": b}
        text = _text(elements, s).upper()
        chars = [c.title() for c in characters if c.upper() in text]
        first = next((elements[i] for i in range(a, b + 1) if is_cut(elements[i])), None)
        out.append(dict(s, title=cut_words(first["text"]) if first else _first_words(elements[a]["text"]),
                        size=_size_of(first["text"]) if first else "unspecified", characters=chars, description=""))
    return out


CAMERA_WORDS = ("WIDE", "MEDIUM", "CLOSE", "INSERT", "ANGLE", "OVER", "POV", "TWO SHOT", "FULL", "ESTABLISHING", "BACK TO SCENE",
                "LOW", "HIGH", "AERIAL", "TRACKING", "ON ")


def is_cut(e: dict) -> bool:
    """A cut the writer marked: a shot line, or an action line that opens with an all-caps camera direction and a colon."""
    if e["type"] == "shot":
        return True
    if e["type"] == "action":
        t = e["text"].strip()
        m = re.match(r"^([A-Z0-9][A-Z0-9 ,'’./-]{2,60}):", t)
        if m:
            return any(w in m.group(1) for w in CAMERA_WORDS)
        # a whole line of capitals naming a camera direction is a shot line formatted as action (the script doctor
        # flags the formatting; the cut is still the writer's)
        return len(t) <= 80 and t == t.upper() and any(c.isalpha() for c in t) and any(w in t for w in CAMERA_WORDS)
    return False


def cut_words(text: str) -> str:
    """The writer's words for the cut ("MEDIUM WIDE, LOW: Past a table…" -> "MEDIUM WIDE, LOW")."""
    m = re.match(r"^([A-Z0-9][A-Z0-9 ,'’./-]{2,60}):", text)
    return m.group(1).strip() if m else text.strip()


def _size_of(text: str) -> str:
    t = text.upper()
    for key, size in (("EXTREME CLOSE", "extreme close"), ("CLOSE", "close"), ("INSERT", "insert"), ("OVER", "over the shoulder"),
                      ("TWO SHOT", "two shot"), ("WIDE", "wide"), ("MEDIUM", "medium"), ("FULL", "full")):
        if key in t:
            return size
    return "unspecified"


def _text(elements, s):
    return " ".join(e["text"] for e in elements[s["start"]:s["end"] + 1])


def _first_words(t: str, n: int = 6) -> str:
    w = t.split()
    return " ".join(w[:n]) + ("…" if len(w) > n else "")


def validate(shots: list[dict], n_elements: int) -> list[str]:
    """Problems with a breakdown: shots must cover every element once, in order, with no gaps or overlaps."""
    errs = []
    if not shots:
        return ["A scene needs at least one shot."]
    expect = 0
    for i, s in enumerate(shots):
        if not isinstance(s.get("start"), int) or not isinstance(s.get("end"), int):
            errs.append(f"Shot {i + 1} has no line range."); continue
        if s["start"] != expect:
            errs.append(f"Shot {i + 1} starts at line {s['start'] + 1}; expected {expect + 1} (no gaps or overlaps).")
        if s["end"] < s["start"]:
            errs.append(f"Shot {i + 1} ends before it starts.")
        expect = s["end"] + 1
    if expect != n_elements:
        errs.append(f"The shots cover {expect} of {n_elements} lines.")
    return errs


def estimate_frames(elements: list[dict], start: int, end: int, fps: int = 24) -> int:
    """Rough screen time: dialogue at 2.5 words a second, action at 1.5 words a second, at least 2 seconds."""
    secs = 0.0
    for e in elements[start:end + 1]:
        words = len(e["text"].split())
        if e["type"] == "dialogue":
            secs += words / 2.5
        elif e["type"] in ("action", "shot"):
            secs += max(1.0, words / 1.5)
    return int(max(2.0, secs) * fps)


SCHEMA = {
    "type": "object",
    "properties": {"shots": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "start": {"type": "integer"}, "end": {"type": "integer"},
            "title": {"type": "string"}, "size": {"type": "string", "enum": list(SIZES)},
            "characters": {"type": "array", "items": {"type": "string"}},
            "description": {"type": "string"},
        },
        "required": ["start", "end", "title", "size", "characters", "description"], "additionalProperties": False}}},
    "required": ["shots"], "additionalProperties": False,
}

PROMPT = """You are reading one screenplay scene to list the shots the WRITER has marked. You make no creative
decisions and suggest nothing: you only report what the script says. The lines are numbered from 0.

A new shot starts only where the script marks a cut:
- a [shot] line (e.g. "MEDIUM - ON VIKTOR", "INSERT - ENVELOPE", "BACK TO SCENE"), including one formatted as an
  [action] line written all in capitals;
- a camera direction written into an action line (e.g. "MEDIUM WIDE, LOW: Past a table...").
Never add a cut the script doesn't mark, and never drop one. The scene heading belongs to the first shot. Lines before
the first marked cut are one shot; a scene
with no marked cuts is a single shot. Together the shots cover every line once, in order, starting at 0.

For each shot: start and end lines (inclusive); title = the writer's words for that cut (e.g. "INSERT - POLAROID"),
or the first few words of its first line if it has none; size = the size the writer names, or "unspecified"; characters
= the characters named or speaking in its lines (names as in the cast list); description = "" (leave it empty)."""


def propose_with_claude(heading: str, elements: list[dict], cast: list[str], client, model: str = "claude-opus-5-5") -> list[dict]:
    """A breakdown from Claude (the Anthropic API: a non-Blender feature). Falls back to the heuristic if the answer
    doesn't cover the scene properly."""
    lines = "\n".join(f"{i}. [{e['type']}] {e['text']}" for i, e in enumerate(elements))
    msg = client.messages.create(
        model=model, max_tokens=8000,
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": f"{PROMPT}\n\nScene: {heading}\nCast: {', '.join(cast) or 'unknown'}\n\n{lines}"}])
    text = next(b.text for b in msg.content if b.type == "text")
    shots = json.loads(text)["shots"]
    starts = {s["start"] for s in shots}
    marked = {i for i, e in enumerate(elements) if is_cut(e) and not all(x["type"] == "scene_heading" for x in elements[:i])} | {0}
    # the writer's cuts are the answer key: every marked cut kept, none invented beyond what the model found in prose
    if validate(shots, len(elements)) or not marked <= starts:
        return heuristic_shots(elements, cast)
    return shots
