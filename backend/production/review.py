"""Character review: render, AI review, approve, and fix (VISION.md: the realism standard; base models first)."""
from __future__ import annotations

import json

from django.utils import timezone

from dolly_core.config import store_from_env
from projects.revisions import commit, files_at

from .models import Review
from .motion_changes import current_walk, motion_numbers, round_motion, run_motion


def blend_of(target: str) -> str:
    if target.startswith("style/base/"):
        return target + ".blend"
    area, slug = target.split("/", 1)
    return f"{area}/{slug}/{slug}.blend"


def inputs_for_target(files: dict, target: str) -> dict:
    from .services import inputs_for
    if target.startswith("style/base/"):
        return {p: h for p, h in files.items() if p.startswith("style/")}
    return inputs_for(files, "character", target.split("/", 1)[1])


def refs_for(files: dict, target: str) -> list[str]:
    """Reference images: the character's own (characters/<slug>/refs/) first, then the style's."""
    own = f"{target}/refs/" if target.startswith("characters/") else None
    imgs = lambda prefix: [h for p, h in sorted(files.items()) if p.startswith(prefix) and p.lower().endswith((".png", ".jpg", ".jpeg"))]
    return (imgs(own) if own else []) + imgs("style/refs/")


def refs_listed(files: dict, target: str) -> list[dict]:
    """refs_for with where each image is from, for the Review page: {path, hash, name, own (the character's own)}."""
    own = f"{target}/refs/" if target.startswith("characters/") else None
    ok = lambda p: p.lower().endswith((".png", ".jpg", ".jpeg"))
    rows = [(p, h, True) for p, h in sorted(files.items()) if own and p.startswith(own) and ok(p)]
    rows += [(p, h, False) for p, h in sorted(files.items()) if p.startswith("style/refs/") and ok(p)]
    return [{"path": p, "hash": h, "name": p.rsplit("/", 1)[1], "own": o} for p, h, o in rows]


def name_of(target: str) -> str:
    return target.rsplit("/", 1)[1].replace("_", " ").title() + (" (base model)" if target.startswith("style/base/") else "")


def motion_for_reviewer(data: dict) -> dict:
    """The motion check of the walk and each motion test, by the stills' keys (the reviewer reads it as text)."""
    out = {"walk": data["motion"]} if data.get("motion") else {}
    for k, t in (data.get("tests") or {}).items():
        if (t or {}).get("motion"):
            out[f"test_{k}"] = t["motion"]
    return out


def on_render_done(job, data: dict) -> None:
    from jobs.services import start_job
    r = Review.objects.filter(render_job=job).first()
    if r is None:
        return
    r.renders = data
    r.save(update_fields=["renders"])
    st = data.get("stills", {})
    images = {"turntable": st.get("turntable", []), "walk": st.get("walk", []), "talk": st.get("talk", []),
              "expressions": data.get("expressions", {}),
              **{k: v for k, v in st.items() if k.startswith("test_")}}      # the turn and talk tests, when the file has them
    files = files_at(job.project)
    ai = start_job(job.project, "review.ai", user=job.created_by, target=r.target,
                   params={"review": r.id, "images": images, "refs": refs_for(files, r.target), "name": name_of(r.target),
                           "notes": r.notes, "motion": motion_for_reviewer(data), "frames": data.get("still_frames") or {}})
    r.ai_job = ai
    r.save(update_fields=["ai_job"])


def start_proposal_review(item, job):
    """An agent's fix from a review (agent.character with params.review) gets the proposed version reviewed the same
    way before the filmmaker looks, so the change card shows the scores before and after. Off with the project
    setting review_proposals. Returns the Review, or None when it doesn't apply."""
    from jobs.services import start_job
    from projects import settings as ps
    params = job.params or {}
    fix = job.type == "agent.character" and params.get("review")
    from dolly_core.upgrades import UPGRADES
    upgrade = params.get("upgrade") and job.type in {u.job_type for u in UPGRADES}   # a Latest version from the refresh
    if not (fix or upgrade) or not item.path.endswith(".blend"):
        return None
    if item.path != blend_of(job.target) or not ps.get(job.project, "review_proposals"):
        return None
    from dolly_core.rounds import review_notes
    if fix:
        asked = Review.objects.filter(project=job.project, pk=params["review"]).first()
        notes = review_notes((asked.ai.get("issues") or []) if asked else [])
    else:                                       # compare with the approved version's latest finished review
        asked = next((r for r in Review.objects.filter(project=job.project, target=job.target, blend_hash=item.old_hash)
                      .order_by("-created", "-id") if (r.ai or {}).get("verdict")), None)
        notes = ""
    try:
        rj = start_job(job.project, "review.render", user=job.created_by, target=job.target, params={"item": item.id})
    except ValueError:
        return None
    return Review.objects.create(project=job.project, target=job.target, blend_hash=item.new_hash, notes=notes,
                                 render_job=rj, item=item, fix_of=asked)


def compare(review: Review) -> dict:
    """A proposed version's review against the review that asked for the fix: the verdicts and each aspect's score
    before -> after."""
    before = (review.fix_of.ai if review.fix_of else {}) or {}
    after = review.ai or {}
    b, a = before.get("scores") or {}, after.get("scores") or {}
    aspects = sorted(set(b) | set(a))                 # JSONB keeps no key order
    return {"verdict_before": before.get("verdict"), "verdict_after": after.get("verdict"),
            "scores": [{"aspect": k, "before": b.get(k), "after": a.get(k)} for k in aspects]}


def _versions(project, target):
    """Reviews that count as versions of the file: the project's own versions, plus proposed versions only once
    their change was approved (a rejected proposal never became a version)."""
    return _versions_of(project, [target]).get(target, [])


def _versions_of(project, targets) -> dict[str, list[Review]]:
    """_versions for several targets in one query, by target (oldest first)."""
    qs = (Review.objects.filter(project=project, target__in=list(targets)).select_related("item", "fix_of")
          .order_by("created", "id"))
    out: dict[str, list[Review]] = {}
    for r in qs:
        if r.item is None or r.item.state == "approved":
            out.setdefault(r.target, []).append(r)
    return out


def previous_review(review: Review, versions: list[Review] | None = None) -> Review | None:
    """The review to compare issues with: the one a proposed version was asked to fix, else the latest finished review
    of the version before this one. ``versions``: the target's _versions, when already read."""
    if review.fix_of_id and (review.fix_of.ai or {}).get("verdict"):
        return review.fix_of
    prev = None
    for r in versions if versions is not None else _versions(review.project, review.target):
        if (r.created, r.id) >= (review.created, review.id):
            break
        if r.blend_hash != review.blend_hash and (r.ai or {}).get("verdict"):
            prev = r
    return prev


def issue_changes(review: Review) -> dict | None:
    """Each issue against the previous review (dolly_core.issues): still there or new, and which earlier issues are
    gone (fixed). None when there's nothing to compare."""
    from dolly_core.issues import match
    if not (review.ai or {}).get("verdict"):
        return None
    prev = previous_review(review)
    if prev is None:
        return None
    before, after = prev.ai.get("issues") or [], review.ai.get("issues") or []
    m = match(before, after)
    status = ["new"] * len(after)
    for _, j, _ in m["still"]:
        status[j] = "still"
    return {"against": prev.id, "against_created": prev.created, "status": status,
            "still": [{"before": before[i], "after": j, "similarity": s} for i, j, s in m["still"]],
            "fixed": [before[i] for i in m["fixed"]],
            "counts": {"fixed": len(m["fixed"]), "still": len(m["still"]), "new": len(m["new"])}}


def issue_ages(reviews: list[Review], versions: list[Review] | None = None) -> dict[int, list[dict]]:
    """How long each review's issues have been there: {review id: [{"since": when the issue was first found,
    "review": that review's id, "versions": how many reviews in a row have found it (1 = new here)}, ...]}, by the
    issue's index, following ``issue_changes``' chain (previous_review, then dolly_core.issues.match) back as far as
    it goes. ``versions``: the target's _versions, when already read. Report only."""
    from dolly_core.issues import match
    memo: dict[int, list[dict]] = {}

    def ages(r: Review) -> list[dict]:
        if r.id in memo:
            return memo[r.id]
        issues = (r.ai or {}).get("issues") or []
        out = [{"since": r.created, "review": r.id, "versions": 1} for _ in issues]
        memo[r.id] = out
        prev = previous_review(r, versions) if (r.ai or {}).get("verdict") else None
        if prev is not None and prev.id != r.id:
            before = ages(prev)
            for i, j, _ in match(prev.ai.get("issues") or [], issues)["still"]:
                out[j] = {"since": before[i]["since"], "review": before[i]["review"], "versions": before[i]["versions"] + 1}
        return out

    # oldest first, so each review's chain is already known when a later one asks for it (no deep recursion)
    for r in sorted(reviews, key=lambda x: (x.created, x.id)):
        ages(r)
    return {r.id: memo[r.id] for r in reviews}


def history(project, target, current: str | None) -> list[dict]:
    """One point per reviewed version, oldest first: the latest finished review of each version."""
    by_hash: dict[str, Review] = {}
    for r in _versions(project, target):
        if (r.ai or {}).get("verdict"):
            by_hash.pop(r.blend_hash, None)              # re-insert so order follows the version's latest review
            by_hash[r.blend_hash] = r
    return [{"review": r.id, "blend_hash": h, "created": r.created, "verdict": r.ai.get("verdict"),
             "scores": r.ai.get("scores") or {}, "approved": bool(r.approved_at), "current": h == current,
             "motion": motion_numbers(r)}
            for h, r in sorted(by_hash.items(), key=lambda kv: (kv[1].created, kv[1].id))]


def status_of(project, target, current: str | None, approved_hash: str | None = None) -> dict:
    """For a list (Style's base models, the Characters list): the latest verdict, whether the current version has
    been reviewed, and whether it's the approved look."""
    return statuses(project, {target: (current, approved_hash)})[target]


def statuses(project, wanted: dict[str, tuple[str | None, str | None]]) -> dict[str, dict]:
    """status_of for every target of a list at once: {target: (current hash, approved hash)} -> {target: status}, from
    one query for the reviews and one for the versions waiting, whatever the list's length."""
    from changes.models import ChangesetItem
    versions = _versions_of(project, wanted)
    waiting: dict[str, ChangesetItem] = {}
    paths = {blend_of(t): t for t in wanted}
    for it in (ChangesetItem.objects.filter(changeset__project=project, path__in=list(paths), state=ChangesetItem.State.PENDING)
               .select_related("changeset").order_by("-id")):
        waiting.setdefault(paths[it.path], it)
    out = {}
    for target, (current, approved_hash) in wanted.items():
        vs = versions.get(target, [])
        done = [r for r in vs if (r.ai or {}).get("verdict")]
        latest = done[-1] if done else None
        cur = next((r for r in reversed(done) if r.blend_hash == current), None)
        w = waiting.get(target)
        shown = cur or latest
        out[target] = {
            "latest_verdict": latest.ai["verdict"] if latest else None, "latest_review": latest.id if latest else None,
            "current_verdict": cur.ai["verdict"] if cur else None, "current_review": cur.id if cur else None,
            "reviewed_current": cur is not None, "approved_current": bool(current) and current == approved_hash,
            "reviews": len(done),
            # the newest version waiting for approval (production.latest's Latest), in brief
            "waiting": {"created": w.changeset.created, "summary": (w.summary or w.changeset.summary).split("\n")[0][:140]} if w else None,
            "walk_motion": current_walk(project, target, current, vs),
            "stubborn": stubborn(shown, vs) if shown else None}
    return out


STUBBORN_VERSIONS = 3               # an issue found in this many reviews in a row has survived two fixes or more


def stubborn(review: Review, versions: list[Review]) -> dict | None:
    """For a list's card: how many of ``review``'s issues have been there STUBBORN_VERSIONS reviews or more, and since
    when (the oldest of them), or None. ``versions``: the target's _versions, so nothing more is read (a review a fix
    was made from is taken from them, not queried)."""
    by_id = {r.id: r for r in versions}
    for r in versions:
        if r.fix_of_id in by_id:
            r.fix_of = by_id[r.fix_of_id]
    ages = issue_ages([review], versions).get(review.id) or []
    old = [a for a in ages if a["versions"] >= STUBBORN_VERSIONS]
    if not old:
        return None
    first = min(old, key=lambda a: a["since"])
    return {"count": len(old), "since": first["since"], "versions": max(a["versions"] for a in old), "review": review.id}


def on_ai_done(job, data: dict) -> None:
    Review.objects.filter(ai_job=job).update(ai=data)


def approve(review: Review, user) -> int:
    """Record this version as the approved look: in style.json (base models) or character.json (characters)."""
    store = store_from_env()
    p = review.project
    p.refresh_from_db()
    files = files_at(p)
    if files.get(blend_of(review.target)) != review.blend_hash:
        raise ValueError("The file changed since this review; review the current version before approving it.")
    if review.target.startswith("style/base/"):
        path, key = "style/style.json", review.target.rsplit("/", 1)[1]
        data = json.loads(store.get_bytes(files[path])) if path in files else {}
        data.setdefault("approved_bases", {})[key] = {"hash": review.blend_hash, "review": review.id, "by": user.username,
                                                     "at": timezone.now().isoformat()}
    else:
        slug = review.target.split("/", 1)[1]
        path = f"characters/{slug}/character.json"
        data = json.loads(store.get_bytes(files[path])) if path in files else {"name": slug.title(), "aliases": []}
        data["approved_look"] = {"hash": review.blend_hash, "review": review.id, "by": user.username, "at": timezone.now().isoformat()}
    new = dict(files, **{path: store.put_bytes((json.dumps(data, indent=2) + "\n").encode())})
    rev = commit(p, new, f"Approve the look of {name_of(review.target)}", user.username, expected_parent=p.head_revision, store=store)
    review.approved_by, review.approved_at = user, timezone.now()
    review.save(update_fields=["approved_by", "approved_at"])
    return rev.number


def kind_label(target: str) -> str:
    return "base model" if target.startswith("style/") else "character"


def fix_instructions(review: Review, picks: list[int], extra: str = "") -> str:
    from dolly_core.rounds import fix_text
    issues = [review.ai["issues"][i] for i in picks if 0 <= i < len(review.ai.get("issues", []))]
    return fix_text(kind_label(review.target), issues, extra)


# ---------- fix rounds overnight (character.rounds) ----------
def on_round_proposal(job, items, data: dict) -> None:
    """A fix round's proposal: its review, attached by the worker, becomes a Review of the proposed version (the
    change card shows it, as for "Proposals get a review"), fixing the previous round's review."""
    rnd = data.get("round") or {}
    if not rnd.get("review"):
        return
    from dolly_core.rounds import review_notes
    prev = (Review.objects.filter(project=job.project, item__changeset__job=job).order_by("-created", "-id").first()
            or Review.objects.filter(project=job.project, pk=(job.params or {}).get("review")).first())
    for item in items:
        Review.objects.create(project=job.project, target=job.target, blend_hash=item.new_hash, item=item, fix_of=prev,
                              notes=review_notes(rnd.get("fixes") or []), renders=rnd.get("renders") or {},
                              ai=rnd["review"])


def focus_score(scores: dict | None, focus: list[str]) -> float | None:
    """The mean of a review's scores over the run's focus (every aspect when there's no focus), as the Review page
    shows it; None when none of them was scored."""
    scores = scores or {}
    v = [x for x in (scores.get(a) for a in (focus or list(scores))) if isinstance(x, (int, float))]
    return round(sum(v) / len(v), 2) if v else None


def rounds_brief(job, files: dict | None = None) -> dict:
    """A fix-round run in brief, for What changed and Waiting for you: why it stopped, how many rounds it made, its
    best round's focus score against the review it started from (with its change item, and ``stale`` when the file
    changed since the round was made from it), and its motion check from start to last round (``run_motion``)."""
    p, res = job.params or {}, job.result or {}
    focus = p.get("focus") or []
    revs = list(Review.objects.filter(item__changeset__job=job).select_related("item").order_by("created", "id"))
    start = Review.objects.filter(project=job.project, pk=p.get("review")).first() if p.get("review") else None
    scored = [(n, s, r) for n, r in enumerate(revs, 1) if (s := focus_score((r.ai or {}).get("scores"), focus)) is not None]
    best = max(scored, key=lambda x: (x[1], -x[0]), default=None)         # the highest; the earliest of equals
    return {"rounds": len(revs), "focus": focus, "stopped": res.get("stopped"), "stopped_text": res.get("stopped_text"),
            "start_score": focus_score((start.ai or {}).get("scores"), focus) if start else None,
            "best": {"round": best[0], "score": best[1], "review": best[2].id, "state": best[2].item.state,
                     "item": best[2].item_id, "path": best[2].item.path,
                     "stale": best[2].item.state == "pending"
                              and (files if files is not None else files_at(job.project)).get(best[2].item.path, "") != best[2].item.old_hash}
                    if best else None,
            "pending": sum(r.item.state == "pending" for r in revs),
            "review": start.id if start else None, "target": start.target if start else job.target.removesuffix(".blend"),
            "motion": run_motion(start, revs)}


def rounds_of(project, target) -> list[dict]:
    """The fix-round jobs on a target, newest first: progress while they run, and each round's change and review."""
    from jobs.models import Job
    out, current = [], None
    for j in Job.objects.filter(project=project, type="character.rounds", target=target).order_by("-created")[:5]:
        p, res = j.params or {}, j.result or {}
        rows = []
        revs = list(Review.objects.filter(item__changeset__job=j).select_related("item", "fix_of").order_by("created", "id"))
        if revs and current is None:
            current = files_at(project)
        start = Review.objects.filter(project=project, pk=p.get("review")).first() if p.get("review") else None
        for r in revs:
            # stale: still pending, but the file changed since the round was made from it, so approving it would conflict
            stale = r.item.state == "pending" and current.get(r.item.path, "") != r.item.old_hash
            rows.append({"review": r.id, "item": r.item_id, "state": r.item.state, "path": r.item.path, "stale": stale,
                         "verdict": (r.ai or {}).get("verdict"),
                         "scores": (r.ai or {}).get("scores") or {}, "summary": r.item.summary,
                         "motion": round_motion(r, r.fix_of or start)})
        out.append({"job": j.id, "status": j.status, "message": j.last_message, "progress": j.progress, "created": j.created,
                    "review": p.get("review"), "focus": p.get("focus") or [], "cap": p.get("cap") or {},
                    "stopped": res.get("stopped"), "stopped_text": res.get("stopped_text"), "error": j.error,
                    "cost_usd": float(j.cost_usd) if j.cost_usd is not None else None, "rounds": rows,
                    "motion": run_motion(start, revs),
                    "control": p.get("control") or "scripts",
                    "campaign": ({"run": len((p["campaign"].get("history") or [])) + 1, "target": p["campaign"].get("target"),
                                  "ended": p["campaign"].get("ended"), "next": p["campaign"].get("next")}
                                 if p.get("campaign") else None)})
    return out
