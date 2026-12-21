"""Realism issues across versions: which of an earlier review's issues the next review still finds, which are gone
(fixed), and which are new, so an agent's "fixed it" is checked against the next review, not its own report.

Two issues are the same when they are about the same aspect and their wording (what is off, and where) is similar
enough: words in common, after dropping filler and folding simple endings ("knees stay bent" ~ "the knee is bent").
Each earlier issue matches at most one later issue, best pairs first. No model calls: it's arithmetic on the
reviewer's own words, so it can be wrong on a rephrasing; the page shows the pairs it made.
"""
from __future__ import annotations

import re

STOP = set("""a an the and or but of in on at to for from with by as is are was were be been being it its this that these
those there here than then very too more less much most some any each both both all no not into onto over under
up down out off so such can could should would will may might must also just still slightly bit little which who
when while where what how about across through during between per""".split())
THRESHOLD = 0.3


def _stem(w: str) -> str:
    """Folds plurals and simple endings ("knees" = "knee", "slides" = "sliding" = "slid")."""
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif w.endswith(("sses", "xes", "ches", "shes")):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    elif len(w) > 4 and w.endswith("ly"):
        w = w[:-2]
    return w[:-1] if len(w) > 4 and w.endswith("e") else w


def words(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower().replace("’", "'")) if w not in STOP and len(w) > 1}


def similarity(a: dict, b: dict) -> float:
    """0..1 for two issues of the same aspect (0 for different aspects): the wording of "what" counts most, "where"
    a little."""
    if a.get("aspect") != b.get("aspect"):
        return 0.0
    wa, wb = words(a.get("what", "")), words(b.get("what", ""))
    what = len(wa & wb) / len(wa | wb) if wa | wb else 0.0
    pa, pb = words(a.get("where", "")), words(b.get("where", ""))
    where = len(pa & pb) / len(pa | pb) if pa | pb else 0.0
    return 0.8 * what + 0.2 * where


def match(before: list[dict], after: list[dict], threshold: float = THRESHOLD) -> dict:
    """{"fixed": [i of before], "still": [[i of before, j of after, similarity]], "new": [j of after]}: indexes into
    the two reviews' issue lists."""
    pairs = sorted(((similarity(a, b), i, j) for i, a in enumerate(before) for j, b in enumerate(after)), reverse=True)
    used_b, used_a, still = set(), set(), []
    for s, i, j in pairs:
        if s < threshold:
            break
        if i in used_b or j in used_a:
            continue
        used_b.add(i)
        used_a.add(j)
        still.append([i, j, round(s, 2)])
    still.sort()
    return {"fixed": [i for i in range(len(before)) if i not in used_b], "still": still,
            "new": [j for j in range(len(after)) if j not in used_a]}
