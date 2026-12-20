"""What the script needs, as proposals: characters from its cues and from the people its action lines introduce,
sets from its scene headings. Each proposal quotes the script's own lines; Dolly adds nothing of its own.

Nothing here creates anything. Approving a proposal (views.proposal_approve) writes the character's or set's spec
only, with the script's words in it; Dismissing one records that you don't want it (DismissedProposal), and the
proposal stays out of the list until you restore it.
"""
from __future__ import annotations

import re

from .services import match_characters, match_settings, norm, slugify

MAX_QUOTES = 3
# "YURIY (40s, male, sweater vest)", "Mira (40s, cautious, expensive coat)", "A WOMAN (30s, red hair)"
INTRO = re.compile(r"\b((?:(?:A|AN|THE)\s+)?[A-Z][A-Za-z'’\-]*(?:\s+[A-Z][A-Z'’\-]+)*)\s*\(([^)]{2,80})\)")
ARTICLE = re.compile(r"^(?:A|AN|THE)\s+", re.I)
# a parenthetical that describes a person: an age ("50s", "late 20s", "8") or a few comma-separated details
PERSON_HINT = re.compile(r"\d|\b(?:teens?|young|old|elderly|middle-aged|male|female|man|woman|boy|girl)\b", re.I)
NOT_PEOPLE = re.compile(r"^(?:V\.O\.|O\.S\.|O\.C\.|CONT'?’?D|PRE-LAP|FILTERED)$", re.I)


def _mentions(text: str, name: str) -> bool:
    return re.search(r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])", text, re.I) is not None


def introductions(scenes: list[dict]) -> dict[str, dict]:
    """People the action lines introduce with a description: {"YURIY": {"description": "40s, male, sweater vest",
    "scene": 1, "text": <the whole action line>}}. Only the first introduction of each name counts."""
    out: dict[str, dict] = {}
    for s in scenes:
        for e in s["elements"]:
            if e["type"] != "action":
                continue
            for m in INTRO.finditer(e["text"]):
                name, desc = ARTICLE.sub("", m.group(1)).strip(), m.group(2).strip()
                if NOT_PEOPLE.match(desc) or not PERSON_HINT.search(desc):
                    continue
                # a mixed-case word is only a name if it's capitalised and short ("Viktor (50s)"), not mid-sentence prose
                if not name.isupper() and (" " in name or name.lower() == name):
                    continue
                out.setdefault(name.upper(), {"description": desc, "scene": s["order"], "text": e["text"]})
    return out


def character_proposals(entries: list[dict], scenes: list[dict], cues: list[dict]) -> list[dict]:
    """Characters the script needs that the project doesn't have: everyone with a cue, plus everyone the action
    introduces with a description but who never speaks. Each quotes the script (introduction first, then other
    action lines that name them, in script order)."""
    intros = introductions(scenes)
    people = {c["name"]: {"name": c["name"], "scenes": list(c["scenes"]), "source": "cue"} for c in cues}
    for name, intro in intros.items():
        if name not in people:
            scenes_named = [s["order"] for s in scenes
                            if any(e["type"] == "action" and _mentions(e["text"], name) for e in s["elements"])]
            people[name] = {"name": name, "scenes": scenes_named or [intro["scene"]], "source": "action"}
    missing = match_characters(entries, list(people.values()))["missing"]
    out = []
    for p in missing:
        intro = intros.get(p["name"])
        quotes = []
        if intro:
            quotes.append({"scene": intro["scene"], "text": intro["text"]})
        for s in scenes:
            for e in s["elements"]:
                if len(quotes) >= MAX_QUOTES:
                    break
                if e["type"] == "action" and _mentions(e["text"], p["name"]) and not any(q["text"] == e["text"] for q in quotes):
                    quotes.append({"scene": s["order"], "text": e["text"]})
        out.append({
            "key": slugify(p["name"]), "name": p["name"], "scenes": p["scenes"], "source": p["source"],
            "description": intro["description"] if intro else "", "quotes": quotes,
        })
    return out


def set_proposals(entries: list[dict], scenes: list[dict], locations: list[dict]) -> list[dict]:
    """Sets the script's scene headings need that the project doesn't have. Quotes every distinct heading for the
    location (so time-of-day variants show) and the first action line of the first scene there."""
    out = []
    for loc in match_settings(entries, locations)["missing"]:
        at = [s for s in scenes if s["location"] == loc["name"]]
        headings, quotes = [], []
        for s in at:
            if s["heading"] and s["heading"] not in headings:
                headings.append(s["heading"])
        for s in at[:1]:
            first = next((e for e in s["elements"] if e["type"] == "action"), None)
            if first:
                quotes.append({"scene": s["order"], "text": first["text"]})
        out.append({
            "key": slugify(loc["name"]), "name": loc["name"], "scenes": loc["scenes"], "source": "heading",
            "headings": headings, "times": sorted({s["time_of_day"] for s in at if s["time_of_day"]}),
            "description": "", "quotes": quotes,
        })
    return out


def display_name(kind: str, name: str) -> str:
    """The name a new spec gets: VIKTOR -> Viktor; PRIVATE CLUB - BATHROOM HALLWAY -> Bathroom Hallway (the part
    after the last dash names the room; the full heading location stays as an alias so matching still works)."""
    if kind == "setting":
        name = re.split(r"\s+[-–—]\s+", name)[-1]
    return name.title() if name.isupper() else name


def spec_from_proposal(kind: str, prop: dict) -> dict:
    """The spec Approve writes: the name, the script's own words, and nothing Dolly made up. Where the script says
    nothing (a cue with no description), the spec says so instead of guessing."""
    name = display_name(kind, prop["name"])
    aliases = [prop["name"]] if norm(name) != norm(prop["name"]) else []
    spec = {"name": name, "aliases": aliases,
            "script": {"scenes": prop["scenes"], "quotes": prop["quotes"], "source": prop["source"]}}
    if kind == "character":
        spec["summary"] = prop["description"] or ""
        if not prop["description"]:
            spec["notes"] = "The script doesn't describe this character yet."
    else:
        spec["script"]["headings"] = prop.get("headings", [])
        spec["summary"] = ""
    return spec


def proposals_for(kind: str, entries: list[dict], payload: dict) -> list[dict]:
    """In order of first appearance in the script."""
    if kind == "character":
        out = character_proposals(entries, payload["scenes"], payload["characters"])
    else:
        out = set_proposals(entries, payload["scenes"], payload["locations"])
    return sorted(out, key=lambda x: (min(x["scenes"], default=0), x["name"]))
