"""Dolly's internal Screenplay: scenes made of typed elements, read from Scrivener (or FDX), exportable as Fountain.

Scrivener's built-in Screenplay format marks element types only by paragraph geometry (see ``rtf.SIGNATURES``), and a
whole screenplay often lives in one binder document, so scenes are found by their headings, not by binder items.
"""
from __future__ import annotations

import hashlib
import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from . import rtf

TIMES = {"DAY", "NIGHT", "MORNING", "EVENING", "AFTERNOON", "DAWN", "DUSK", "LATER", "CONTINUOUS", "MOMENTS LATER",
         "SAME TIME", "SUNSET", "SUNRISE"}
CUE_EXTENSION = re.compile(r"\s*\((V\.O\.|O\.S\.|O\.C\.|CONT'D|CONT’D|CONTD|PRE-LAP|FILTERED)\)\s*", re.I)


@dataclass
class Element:
    type: str            # scene_heading, action, character, parenthetical, dialogue, transition, shot
    text: str
    lint: List[str] = field(default_factory=list)
    source: Optional[dict] = None    # {"doc": binder uuid, "start": byte, "end": byte} for write-back


@dataclass
class Scene:
    heading: Optional[str]           # None for anything before the first heading
    elements: List[Element]

    @property
    def text(self) -> str:
        return "\n".join(f"{e.type}:{e.text}" for e in self.elements)

    @property
    def hash(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()

    @property
    def characters(self) -> List[str]:
        seen = []
        for e in self.elements:
            if e.type == "character":
                n = cue_name(e.text)
                if n and n not in seen:
                    seen.append(n)
        return seen

    def heading_parts(self) -> dict:
        return parse_heading(self.heading or "")


@dataclass
class Screenplay:
    title: str
    scenes: List[Scene]
    source: str = ""

    @property
    def elements(self) -> List[Element]:
        return [e for s in self.scenes for e in s.elements]


def cue_name(cue: str) -> str:
    """'VIKTOR (CONT'D)' -> 'VIKTOR'."""
    return CUE_EXTENSION.sub(" ", cue).strip().upper()


def parse_heading(h: str) -> dict:
    """'INT. PRIVATE CLUB - LOUNGE - NIGHT' -> {int_ext: INT, location: PRIVATE CLUB - LOUNGE, time: NIGHT}."""
    m = re.match(r"^(INT\./EXT\.?|EXT\./INT\.?|I/E\.?|INT\.?|EXT\.?)\s+(.*)$", h.strip(), re.I)
    if not m:
        return {"int_ext": "", "location": h.strip(), "time": ""}
    ie, rest = m.group(1).upper().rstrip(".").replace("./", "/"), m.group(2)
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", rest)]
    time = parts.pop() if len(parts) > 1 and parts[-1].upper() in TIMES else ""
    return {"int_ext": ie, "location": " - ".join(parts), "time": time.upper()}


def group_scenes(els: List[Element]) -> List[Scene]:
    out, cur = [], Scene(None, [])
    for e in els:
        if e.type == "scene_heading":
            if cur.heading or cur.elements:
                out.append(cur)
            cur = Scene(e.text, [])
        cur.elements.append(e)
    if cur.heading or cur.elements:
        out.append(cur)
    return out


# ---------- Scrivener ----------
def find_scrivx(package: Path) -> Path:
    found = sorted(package.glob("*.scrivx"))      # Scrivener renames it to match the package; never assume the name
    if len(found) != 1:
        raise ValueError(f"{package}: expected one .scrivx, found {len(found)}")
    return found[0]


def script_documents(package: Path) -> List[dict]:
    """Binder items in the Draft folder, in binder order, that are in script mode and have text."""
    tree = ET.parse(find_scrivx(package))
    draft = next((b for b in tree.iter("BinderItem") if b.get("Type") == "DraftFolder"), None)
    if draft is None:
        return []
    docs = []

    def walk(item):
        uuid = item.get("UUID")
        content = package / "Files" / "Data" / uuid / "content.rtf"
        if item.get("Type") == "Text" and content.exists():
            docs.append({"uuid": uuid, "title": item.findtext("Title") or "", "path": content,
                         "mode": item.findtext("TextSettings/TextMode") or ""})
        for ch in item.findall("Children/BinderItem"):
            walk(ch)

    for ch in draft.findall("Children/BinderItem"):
        walk(ch)
    return docs


def read_scriv(package: Path) -> Screenplay:
    els: List[Element] = []
    for doc in script_documents(package):
        if doc["mode"] and doc["mode"] != "Script":
            continue
        text = doc["path"].read_text(encoding="latin-1")            # RTF is 7-bit; latin-1 keeps byte offsets 1:1
        for e in rtf.elements(text):
            els.append(Element(e["type"], e["text"], e.get("lint", []),
                               {"doc": doc["uuid"], "start": e["start"], "end": e["end"]}))
    return Screenplay(package.stem.replace("_", " "), group_scenes(els), source=package.name)


# ---------- Final Draft (fallback, and the answer key in tests) ----------
def read_fdx(path: Path) -> Screenplay:
    body = path.read_text(encoding="utf-8").split("<Content>", 1)[1].split("</Content>", 1)[0]
    els = []
    for m in re.finditer(r'<Paragraph Type="([^"]+)"[^>]*>(.*?)</Paragraph>', body, re.S):
        t = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        if t:
            els.append(Element(m.group(1).lower().replace(" ", "_"), t))
    return Screenplay(path.stem.replace("_", " "), group_scenes(els), source=path.name)


# ---------- Fountain ----------
def to_fountain(sp: Screenplay) -> str:
    out = [f"Title: {sp.title}", ""]
    for e in sp.elements:
        t = e.text
        if e.type == "scene_heading":
            out += ["", t if rtf.HEADING.match(t) else "." + t, ""]
        elif e.type == "character":
            out += [t if t.isupper() else "@" + t]
        elif e.type == "parenthetical":
            out += [t if t.startswith("(") else f"({t})"]
        elif e.type == "dialogue":
            out += [t, ""]
        elif e.type == "transition":
            out += ["", "> " + t, ""]
        elif e.type == "shot":
            out += ["!" + t, ""]                                  # forced action keeps an all-caps shot line intact
        else:
            out += [("!" + t) if t.isupper() else t, ""]
    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


# ---------- matching scenes across imports ----------
def match_scenes(old: List[dict], new: List[Scene]) -> List[Optional[int]]:
    """For each new scene, the index of the old scene it continues (or None if it's new).

    ``old`` items: {"heading", "text", "order"}. Scores combine text similarity, heading equality and position, and
    are assigned greedily best-first so each old scene is used at most once.
    """
    from difflib import SequenceMatcher
    cands = []
    for i, s in enumerate(new):
        for j, o in enumerate(old):
            sim = 1.0 if o["text"] == s.text else SequenceMatcher(None, o["text"], s.text, autojunk=False).ratio()
            same_heading = 1.0 if (o["heading"] or "") == (s.heading or "") else 0.0
            pos = 1.0 - min(1.0, abs(o["order"] - i) / max(len(new), 1))
            score = 0.65 * sim + 0.25 * same_heading + 0.10 * pos
            if sim >= 0.35 or (same_heading and sim >= 0.2):
                cands.append((score, i, j))
    out: List[Optional[int]] = [None] * len(new)
    used = set()
    for score, i, j in sorted(cands, reverse=True):
        if out[i] is None and j not in used and score >= 0.45:
            out[i], used = j, used | {j}
    return out


def element_diff(old: List[dict], new: List[Element]) -> List[dict]:
    """Element-level diff for a changed scene: [{"op": equal|insert|delete|replace, "old": [...], "new": [...]}]."""
    from difflib import SequenceMatcher
    a = [f"{e['type']}:{e['text']}" for e in old]
    b = [f"{e.type}:{e.text}" for e in new]
    ops = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        ops.append({"op": tag, "old": old[i1:i2], "new": [{"type": e.type, "text": e.text} for e in new[j1:j2]]})
    return ops
