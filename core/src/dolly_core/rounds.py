"""Fix rounds on a base model or a character (VISION.md: agents iterate on a character overnight, reviewed, and the
filmmaker approves in the morning).

One round: an agent fixes the latest review's issues in the chosen focus, the result is rendered and reviewed by the
AI reviewer, and the next round fixes what that review found. Every round's file is a proposal; nothing is applied.
The worker loop lives in workers/dolly_worker/rounds.py; the instructions and the stopping rules are here so Django
(a single "Fix with agent") and the loop say the same thing.
"""
from __future__ import annotations

ASPECTS = ("proportions", "silhouette", "face", "expressions", "hands", "motion", "feet_contact", "eyes", "materials_and_line")
APPROVED = "reads_as_human"
MAX_TARGET_ROUNDS = 40

FIX = """Fix these issues the realism review found in this {kind}, and nothing else. They are craft fixes (the
filmmaker chose them); don't change the character's design, costume or anything not listed. Verify each fix with a
render, and summarise exactly what you changed per issue (and anything you couldn't do well with the tools).

{issues}
{extra}"""

PROPOSED_NOTES = """This is an agent's proposed fix, not yet approved. It was asked to fix these issues from the previous
review; judge whether each is fixed (from the renders, not from what the agent says), and anything it made worse:
{issues}"""


def fix_text(kind: str, issues: list[dict], extra: str = "") -> str:
    """kind: "base model" or "character". issues: the review's issue dicts (aspect, severity, what, where, fix)."""
    if not issues:
        raise ValueError("Choose at least one issue to fix.")
    lines = "\n".join(f"{n}. [{i['aspect']}, {i['severity']}] {i['what']} (where: {i['where']}). Fix: {i['fix']}"
                      for n, i in enumerate(issues, 1))
    return FIX.format(kind=kind, issues=lines, extra=f"The filmmaker adds: {extra}" if extra.strip() else "")


def review_notes(issues: list[dict]) -> str:
    return PROPOSED_NOTES.format(issues="\n".join(f"- [{i.get('aspect')}] {i.get('what')}" for i in issues) or "- (not recorded)")


def in_focus(review: dict, focus: list[str] | None) -> list[dict]:
    """The review's issues in the focus aspects (all of them when there's no focus), most severe first."""
    rank = {"high": 0, "medium": 1, "low": 2}
    out = [i for i in (review.get("issues") or []) if not focus or i.get("aspect") in focus]
    return sorted(out, key=lambda i: rank.get(i.get("severity"), 3))


def focus_score(review: dict, focus: list[str] | None) -> float | None:
    """The mean score of the focus aspects (all aspects when there's no focus)."""
    scores = review.get("scores") or {}
    keys = [a for a in (focus or scores) if isinstance(scores.get(a), (int, float))]
    return sum(scores[a] for a in keys) / len(keys) if keys else None


def normalise_cap(cap: dict | None, rounds: int) -> dict:
    """{"rounds": 1-10, "gpu_minutes": > 0, "usage_usd": > 0} (plan usage: the API-equivalent figure the agent and the
    reviewer report; it bills to the Claude subscription)."""
    cap = dict(cap or {})
    num = lambda k, default: float(default if cap.get(k) in (None, "") else cap[k])
    target = cap.get("target")
    if target in (None, ""):
        out = {"rounds": max(1, min(10, int(rounds or 3))), "gpu_minutes": num("gpu_minutes", 60), "usage_usd": num("usage_usd", 20)}
    else:
        # until every score reaches the target: more rounds, and a few rounds that don't help before giving up
        target = float(target)
        if not 1 <= target <= 10:
            raise ValueError("The target score is 1 to 10.")
        out = {"rounds": max(1, min(MAX_TARGET_ROUNDS, int(rounds or 20))), "gpu_minutes": num("gpu_minutes", 240),
               "usage_usd": num("usage_usd", 150), "target": target, "patience": max(1, min(6, int(cap.get("patience") or 3)))}
    if out["gpu_minutes"] <= 0 or out["usage_usd"] <= 0:
        raise ValueError("The caps must be more than zero.")
    return out


def should_stop(history: list[dict], focus: list[str] | None, cap: dict, spent: dict) -> str | None:
    """Why the loop stops after the rounds in ``history`` (each {"review": the round's AI review}), or None to go on.
    history[0] is the review the rounds started from (round 0)."""
    done = len(history) - 1
    last = history[-1]["review"]
    if cap.get("target") is not None:
        return _should_stop_at_target(history, focus, cap, spent)
    if done >= 1 and last.get("verdict") == APPROVED:
        return "approved"
    if done >= cap["rounds"]:
        return "rounds"
    if spent.get("gpu_minutes", 0) >= cap["gpu_minutes"]:
        return "gpu_cap"
    if spent.get("usage_usd", 0) >= cap["usage_usd"]:
        return "usage_cap"
    if done >= 1:
        before, after = focus_score(history[-2]["review"], focus), focus_score(last, focus)
        if before is not None and after is not None and after <= before:
            return "no_improvement"
    if not in_focus(last, focus):
        return "no_issues"
    return None


def target_met(review: dict, target: float, focus: list[str] | None = None) -> bool:
    """Every aspect in the focus (every aspect the reviewer scores, when there's none) is at least the target."""
    scores = review.get("scores") or {}
    keys = list(focus) if focus else list(ASPECTS)
    return all(isinstance(scores.get(a), (int, float)) and scores[a] >= target for a in keys)


def lowest_score(review: dict, focus: list[str] | None = None) -> float | None:
    scores = review.get("scores") or {}
    vals = [scores[a] for a in (focus or ASPECTS) if isinstance(scores.get(a), (int, float))]
    return min(vals) if vals else None


def rank(review: dict, focus: list[str] | None = None) -> tuple:
    """How good a round's review is, towards a target on every aspect: the lowest score first, then the mean."""
    return (lowest_score(review, focus) or 0, focus_score(review, focus) or 0)


def best_index(history: list[dict], focus: list[str] | None = None) -> int:
    """The round (0 = where the rounds started) whose review ranks best; the earliest on a tie."""
    return max(range(len(history)), key=lambda i: (rank(history[i]["review"], focus), -i))


def _should_stop_at_target(history, focus, cap, spent):
    done = len(history) - 1
    if done >= 1 and target_met(history[-1]["review"], cap["target"], focus):
        return "target_met"
    if done >= cap["rounds"]:
        return "rounds"
    if spent.get("gpu_minutes", 0) >= cap["gpu_minutes"]:
        return "gpu_cap"
    if spent.get("usage_usd", 0) >= cap["usage_usd"]:
        return "usage_cap"
    if done - best_index(history, focus) >= cap["patience"]:
        return "no_improvement"
    if not in_focus(history[best_index(history, focus)]["review"], focus):
        return "no_issues"
    return None


STOP_TEXT = {"target_met": "every score reached the target", "approved": "the reviewer says it reads as human", "rounds": "all the rounds ran",
             "gpu_cap": "the GPU-minutes cap was reached", "usage_cap": "the plan-usage cap was reached",
             "no_improvement": "the focus scores stopped improving", "no_issues": "no issues left in the focus",
             "no_change": "the agent changed nothing", "spend_limit": "Modal's spend limit is reached"}
