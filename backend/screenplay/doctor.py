"""The script doctor: formatting and consistency only, never content (DOLLY.md section 3).

Deterministic rules, no model, so it can't drift into creative advice. It reports:
- elements whose Scrivener formatting looks unintended (fix: change the element type, text untouched);
- character cues spelled two ways, e.g. VICTOR / VIKTOR (fix: the less common spelling becomes the common one, in
  cues and camera directions only; dialogue and action are the writer's words and are never changed);
- scene headings missing INT./EXT. or a time of day (reported only: which one is meant is the writer's call);
- characters who speak but don't exist in Dolly yet, and locations with no set (reported, with where to create them).
Each fix is approved one by one and saved to Scrivener only when you press Save to Scrivener.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter

from dolly_core.screenplay.model import cue_name
from dolly_core.screenplay.rtf import HEADING
from dolly_core.shots import CAMERA_WORDS

from .models import ScriptFix

TIME_OF_DAY = re.compile(r"\s[-–—]\s*(DAY|NIGHT|MORNING|EVENING|AFTERNOON|DUSK|DAWN|LATER|CONTINUOUS|MOMENTS LATER|SAME|NIGHT\s*\(.*\))\s*$", re.I)


def _id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def _camera_line(text: str) -> bool:
    t = text.strip()
    return 0 < len(t) <= 80 and t == t.upper() and any(c.isalpha() for c in t) and any(w in t for w in CAMERA_WORDS)


def _close(a: str, b: str) -> bool:
    """Same name, one letter apart (VIKTOR / VICTOR), for names of 4+ letters."""
    if a == b or min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    s, l = (a, b) if len(a) < len(b) else (b, a)
    return any(l[:i] + l[i + 1:] == s for i in range(len(l)))


def group_of(issue: dict) -> str:
    """Fixes that are the same change: the same kind and the same type change (action -> shot); a spelling fix also
    keeps its name pair (VICTOR -> VIKTOR), so approving a group never approves a different correction."""
    key = f"{issue['kind']}:{issue['before']['type']}>{issue['fix']['type']}"
    if issue["kind"] == "cue_spelling":
        before = set(re.findall(r"[A-Z][A-Z'’]+", issue["before"]["text"].upper()))
        after = set(re.findall(r"[A-Z][A-Z'’]+", issue["fix"]["text"].upper()))
        key += ":" + ",".join(sorted(before - after)) + ">" + ",".join(sorted(after - before))
    return key


def check(imp, characters: list[dict], sets: list[dict]) -> list[dict]:
    """Issues for one screenplay import. ``characters``/``sets``: Dolly's catalog entries (name, slug, aliases, blend)."""
    from production.services import match_characters, match_settings
    scenes = list(imp.scenes.prefetch_related("elements").order_by("order"))
    issues: list[dict] = []

    # cue spellings across the whole script: the common form wins
    counts = Counter(cue_name(e.text) for sc in scenes for e in sc.elements.all() if e.type == "character")
    variant_of = {}
    for name in counts:
        for other in counts:
            if counts[other] > counts[name] and _close(name, other):
                variant_of[name] = other

    for sc in scenes:
        sid = str(sc.dolly_id)
        for e in sc.elements.all():
            base = {"scene_id": sid, "scene": sc.order, "element": e.order, "before": {"type": e.type, "text": e.text}}
            if e.type == "action" and _camera_line(e.text):
                issues.append({**base, "id": _id(sid, e.order, "type", e.text), "kind": "element_type",
                               "message": "A camera direction formatted as action. Make it a shot line?",
                               "fix": {"type": "shot", "text": e.text}})
            elif e.type == "shot" and HEADING.match(e.text):
                issues.append({**base, "id": _id(sid, e.order, "type", e.text), "kind": "element_type",
                               "message": "Reads like a scene heading but is formatted as a shot. As a scene heading it would "
                                          "start a new scene.",
                               "fix": {"type": "scene_heading", "text": e.text}})
            if e.type == "character" and cue_name(e.text) in variant_of:
                wrong, right = cue_name(e.text), variant_of[cue_name(e.text)]
                issues.append({**base, "id": _id(sid, e.order, "cue", e.text), "kind": "cue_spelling",
                               "message": f"{wrong} is spelled {right} in {counts[right]} other cue{'s' if counts[right] != 1 else ''}.",
                               "fix": {"type": e.type, "text": re.sub(re.escape(wrong), right, e.text, count=1, flags=re.I)}})
            if e.type == "shot" or (e.type == "action" and _camera_line(e.text)):
                names = set(counts) - set(variant_of)
                for word in set(re.findall(r"[A-Z][A-Z'’]{3,}", e.text)):
                    near = [n for n in names if _close(word, n)]
                    if word not in counts and len(near) == 1:
                        issues.append({**base, "id": _id(sid, e.order, "shotname", e.text, word), "kind": "cue_spelling",
                                       "message": f"{word} in a camera direction; the character is {near[0]} in the cues.",
                                       "fix": {"type": "shot" if e.type == "action" else e.type,
                                               "text": re.sub(rf"\b{re.escape(word)}\b", near[0], e.text)}})
            if e.type == "shot":
                for wrong, right in variant_of.items():
                    if re.search(rf"\b{re.escape(wrong)}\b", e.text, re.I):
                        issues.append({**base, "id": _id(sid, e.order, "shotname", e.text, wrong), "kind": "cue_spelling",
                                       "message": f"{wrong} in a camera direction; the character is {right} in the cues.",
                                       "fix": {"type": e.type, "text": re.sub(rf"\b{re.escape(wrong)}\b", right, e.text, flags=re.I)}})
            if e.type == "scene_heading":
                probs = []
                if not re.match(r"^\s*(INT|EXT|INT\.?/EXT|I/E)\b", e.text, re.I):
                    probs.append("no INT. or EXT.")
                if not TIME_OF_DAY.search(e.text):
                    probs.append("no time of day")
                if probs:
                    issues.append({**base, "id": _id(sid, e.order, "heading", e.text), "kind": "heading",
                                   "message": "Scene heading has " + " and ".join(probs) + ".", "fix": None})

    cues = {}
    for sc in scenes:
        for e in sc.elements.all():
            if e.type == "character":
                n = cue_name(e.text)
                if n not in variant_of:
                    cues.setdefault(n, set()).add(sc.order)
    cm = match_characters(characters, [{"name": n, "scenes": sorted(s)} for n, s in cues.items()])
    for miss in cm["missing"]:
        issues.append({"id": _id("char", miss["name"]), "kind": "missing_character", "scene_id": None, "scene": miss["scenes"][0],
                       "element": None, "before": None, "fix": None,
                       "message": f"{miss['name'].title()} speaks in scene{'s' if len(miss['scenes']) > 1 else ''} "
                                  f"{', '.join(str(s + 1) for s in miss['scenes'])} but isn't a character in Dolly yet."})
    for slug in cm["matched"]:
        c = next(x for x in characters if x["slug"] == slug)
        if not c["blend"]:
            issues.append({"id": _id("charblend", slug), "kind": "missing_character", "scene_id": None, "element": None,
                           "scene": cm["matched"][slug]["scenes"][0], "before": None, "fix": None,
                           "message": f"{c['name']} has no .blend file yet, so shots with them can't be created."})
    locs = {}
    for sc in scenes:
        if sc.location:
            locs.setdefault(sc.location, set()).add(sc.order)
    sm = match_settings(sets, [{"name": n, "scenes": sorted(s)} for n, s in locs.items()])
    for miss in sm["missing"]:
        issues.append({"id": _id("set", miss["name"]), "kind": "missing_set", "scene_id": None, "scene": miss["scenes"][0],
                       "element": None, "before": None, "fix": None,
                       "message": f"No set for {miss['name']} (scene{'s' if len(miss['scenes']) > 1 else ''} "
                                  f"{', '.join(str(s + 1) for s in miss['scenes'])})."})
    for it in issues:
        if it.get("fix"):
            it["group"] = group_of(it)
    return issues


def approved(project) -> dict[str, ScriptFix]:
    return {f.issue_id: f for f in ScriptFix.objects.filter(project=project, status=ScriptFix.Status.APPROVED)}
