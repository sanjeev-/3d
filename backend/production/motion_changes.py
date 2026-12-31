"""The motion check across versions (VISION.md: review tools that "prove it shot by shot", "what changed since
yesterday"). A review's walk and each motion test carry a motion check (dolly_core.motioncheck, in ``renders``);
here each is compared with the same motion in the previous version's review: which issues are still there, new or
fixed. The Python twin of the frontend's ``motionChanges`` (frontend/src/motion.ts): keep the two in step. Read-only."""
from __future__ import annotations

from .models import Review


def motion_changes(before: dict | None, after: dict | None) -> dict | None:
    """Each issue of ``after`` still there or new against ``before`` (matched by kind and joint, one for one, the
    nearest in frames), and the earlier issues that are gone (fixed). None when either wasn't measured."""
    if not before or not after or before.get("skipped") or after.get("skipped"):
        return None
    key = lambda x: (x.get("kind"), x.get("joint"))
    left: dict[tuple, list[dict]] = {}
    for x in sorted(before.get("issues") or [], key=lambda x: x.get("frame", 0)):     # stable, like Array.sort
        left.setdefault(key(x), []).append(x)
    status = []
    for x in after.get("issues") or []:
        same = left.get(key(x))
        if not same:
            status.append("new")
            continue
        at = 0                                      # the earlier issue nearest in frames is the same one
        for i, y in enumerate(same):
            if abs(y.get("frame", 0) - x.get("frame", 0)) < abs(same[at].get("frame", 0) - x.get("frame", 0)):
                at = i
        same.pop(at)
        status.append("still")
    fixed = sorted((x for xs in left.values() for x in xs), key=lambda x: x.get("frame", 0))
    return {"status": status, "fixed": fixed,
            "counts": {"fixed": len(fixed), "still": status.count("still"), "new": status.count("new")}}


def motions_of(review: Review) -> dict[str, tuple[str, dict]]:
    """The review's measured motions by key: ``walk`` and ``test_<name>`` -> (label, motion check)."""
    r = review.renders or {}
    out = {"walk": ("Walk", r["motion"])} if r.get("motion") else {}
    for k, t in (r.get("tests") or {}).items():
        if (t or {}).get("motion"):
            out[f"test_{k}"] = (f"{t.get('label') or k.title()} test", t["motion"])
    return out


def _measured(review: Review, key: str) -> dict | None:
    m = motions_of(review).get(key)
    return m[1] if m else None


def earlier_with(review: Review, key: str, versions: list[Review] | None = None) -> Review | None:
    """The review to compare one motion with: the review its AI issues were compared with (the one a proposed fix
    was asked to fix, else the previous version's), when it measured that motion; else the latest earlier review of
    another version that did. As the Review page picks it."""
    from .review import _versions, previous_review
    prev = previous_review(review, versions) if (review.ai or {}).get("verdict") else None
    if prev is not None and _measured(prev, key):
        return prev
    found = None
    for r in versions if versions is not None else _versions(review.project, review.target):
        if (r.created, r.id) >= (review.created, review.id):
            break
        if r.blend_hash != review.blend_hash and _measured(r, key):
            found = r
    return found


def review_motion(review: Review, versions: list[Review] | None = None) -> list[dict]:
    """One row per measured motion (walk first, then the tests): its issues, and against the previous version's
    review of the same motion, fixed / still there / new. ``against`` is None when there's nothing to compare."""
    return [_row(key, label, m, earlier_with(review, key, versions)) for key, (label, m) in motions_of(review).items()]


def _issues(m: dict) -> int:
    return 0 if m.get("skipped") else int(m.get("issue_count") or len(m.get("issues") or []))


def _row(key: str, label: str, m: dict, prev: Review | None) -> dict:
    """One measured motion against the same motion in ``prev`` (None: nothing to compare with)."""
    ch = motion_changes(_measured(prev, key), m) if prev else None
    return {"key": key, "label": label, "skipped": m.get("skipped") or None, "issues": _issues(m),
            "headline": ((m.get("issues") or [{}])[0].get("text") or "") if not m.get("skipped") else "",
            "against": prev.id if ch else None, "against_created": prev.created if ch else None,
            "counts": ch["counts"] if ch else None,
            "fixed": [x.get("text", "") for x in ch["fixed"]] if ch else [],
            "new": [x.get("text", "") for x, s in zip(m.get("issues") or [], ch["status"]) if s == "new"] if ch else []}


def round_motion(review: Review, before: Review | None) -> list[dict]:
    """A fix round's measured motions (walk first, then the tests), each against the same motion in the round before
    it (``before``: the previous round's review, or the review the run started from for round 1). Rows as
    ``review_motion``'s; ``counts`` is None when the round before didn't measure that motion."""
    return [_row(key, label, m, before) for key, (label, m) in motions_of(review).items()]


def run_motion(start: Review | None, rounds: list[Review]) -> list[dict]:
    """A fix-round run in brief, per measured motion: its issues where the run started (None if not measured there)
    and in the last round that measured it (``round``: 1-based). Only motions some round measured; walk first."""
    keys: dict[str, str] = {}
    for r in rounds:
        for key, (label, m) in motions_of(r).items():
            if not m.get("skipped"):
                keys.setdefault(key, label)
    out = []
    for key in sorted(keys, key=lambda k: (k != "walk", k)):
        first = _measured(start, key) if start else None
        last = next(((n, m) for n, r in reversed(list(enumerate(rounds, 1)))
                     if (m := _measured(r, key)) and not m.get("skipped")), None)
        out.append({"key": key, "label": keys[key], "before": _issues(first) if first and not first.get("skipped") else None,
                    "after": _issues(last[1]), "round": last[0]})
    return out


def motion_numbers(review: Review) -> dict[str, dict]:
    """For the Review page's history: each measured motion's issue count and, where feet were measured, the most a
    planted foot slid (mm), by key. A motion that wasn't measured (skipped) is left out."""
    out = {}
    for key, (label, m) in motions_of(review).items():
        if m.get("skipped"):
            continue
        slides = [float(f.get("max_slide_mm") or 0) for f in (m.get("feet") or {}).values()]
        out[key] = {"label": label, "issues": int(m.get("issue_count") or len(m.get("issues") or [])),
                    "slide_mm": round(max(slides), 1) if slides else None}
    return out


def finished_at(review: Review):
    """When the review's renders (and so its motion check) came back: the render job's finish, else its creation
    (fix rounds bring their renders with them)."""
    rj = review.render_job
    return (rj.finished if rj and rj.finished else None) or review.created


def current_walk(project, target: str, current: str | None, versions: list[Review] | None = None) -> dict | None:
    """For Style's base-model cards and the Characters list: the current version's walk in the latest review that
    measured it, against the previous version's. None when the current version's walk hasn't been measured.
    ``versions``: the target's _versions, when already read."""
    from .review import _versions
    if not current:
        return None
    versions = versions if versions is not None else _versions(project, target)
    cur = next((r for r in reversed(versions) if r.blend_hash == current and _measured(r, "walk")), None)
    if cur is None:
        return None
    row = next(x for x in review_motion(cur, versions) if x["key"] == "walk")
    return dict(row, review=cur.id)
