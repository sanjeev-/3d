"""Fix rounds (character.rounds): fix agent -> review renders -> AI review -> the next round, in one Modal call, so it
needs nothing from the Mac and runs overnight with the laptop closed.

Every round's file is a proposal: the job emits one ``proposal`` event per round, its review attached, with ``old`` the
file as it was when the rounds started, so the filmmaker approves at most one round (approving one makes the others
conflict). Each round fixes the issues the previous round's review found in the focus aspects. Stopping rules:
dolly_core.rounds.should_stop (the verdict reads as human, the focus scores stop improving, no issues left, or a cap).
When Modal refuses a round's renders (or the agent's) because its workspace is over its spend limit, the run stops
there ("spend_limit") instead of failing: the rounds it finished stay proposals, the one cut short is dropped.
"""
from __future__ import annotations

import time

from dolly_core import rounds as R
from dolly_core.spendlimit import is_spend_limit


class _RoundReporter:
    """Passes the agent's heartbeats through as "Round 2 of 3: …", keeps its proposal for the round's own."""

    def __init__(self, outer, label: str):
        self.outer, self.label, self.proposal = outer, label, None

    def emit(self, event_type, /, **data):
        if event_type == "proposal":
            self.proposal = data
            return
        if data.get("message"):
            data = dict(data, message=f"{self.label}: {data['message']}")
        data.pop("progress", None)                          # the rounds own the job's progress
        self.outer.emit(event_type, **data)

    def heartbeat(self, message="", progress=None):
        self.emit("heartbeat", message=message)

    def inbox(self):
        return self.outer.inbox()


def motion_of(renders: dict) -> dict:
    """The motion check of the walk and each motion test, by the stills' keys, for the reviewer."""
    out = {"walk": renders["motion"]} if renders.get("motion") else {}
    for k, t in (renders.get("tests") or {}).items():
        if (t or {}).get("motion"):
            out[f"test_{k}"] = t["motion"]
    return out


def images_of(renders: dict) -> dict:
    st = renders.get("stills") or {}
    return {"turntable": st.get("turntable", []), "walk": st.get("walk", []), "talk": st.get("talk", []),
            "expressions": renders.get("expressions", {}),
            **{k: v for k, v in st.items() if k.startswith("test_")}}          # the motion tests, when the file has them


def run_rounds(*, reporter, store, target: str, inputs: dict, start_review: dict, focus: list[str], cap: dict,
               kind_label: str, spec: dict, style_guide: str = "", provider: dict | None = None, refs: list | None = None,
               name: str = "", agent=None, renders=None, ai_review=None, clock=time.monotonic,
               control: str = "scripts", old: str | None = None) -> dict:
    """start_review: {"id", "ai"} (the review the rounds start from). agent(reporter, inputs, instructions) ->
    run_agent_job's result (its proposal goes to the reporter); renders(target, inputs, beat) -> run_review_renders'
    result (beat() keeps the job's heartbeat going while it waits);
    ai_review(images, refs, name, notes, motion=, frames=) -> the review (motion: motion_of(renders); frames: the
    frame of each still). Defaults run them in this process.
    control: the agent's "scripts" or "computer_use" (a live Blender on a virtual screen too). old: the file each
    proposal replaces, when the rounds start from a version that isn't the project's (a run continuing from another
    run's best round); by default the file they start from."""
    if agent is None:
        from .agent import run_agent_job

        def agent(rep, ins, text):
            return run_agent_job(reporter=rep, store=store, kind="character_fix", target=target, inputs=ins, spec=spec,
                                 instructions=text, style_guide=style_guide, provider=provider, control=control)
    if renders is None:
        from .review import run_review_renders

        def renders(t, ins, beat):
            return run_review_renders(reporter=_RoundReporter(reporter, "Rendering"), store=store, target=t, inputs=ins)
    if ai_review is None:
        from .review import run_ai_review

        def ai_review(images, refs_, name_, notes, motion=None, frames=None):
            return run_ai_review(store=store, images=images, refs=refs_, name=name_, notes=notes, motion=motion,
                                 frames=frames)

    cap = R.normalise_cap(cap, cap.get("rounds", 3))
    original = inputs[target]
    history = [{"review": start_review["ai"], "review_id": start_review.get("id")}]
    spent = {"gpu_minutes": 0.0, "usage_usd": 0.0}
    ins = dict(inputs)
    done, stopped = [], R.should_stop(history, focus, cap, spent)
    cut = None                                      # the round Modal's spend limit cut short, if it did
    total = cap["rounds"]
    while stopped is None:
        n = len(history)
        label = f"Round {n} of {total}"
        # with a target, a round that didn't help is set aside: the next one starts from the best version so far
        base = R.best_index(history, focus) if cap.get("target") is not None else len(history) - 1
        if base != len(history) - 1:
            ins = dict(ins, **{target: history[base].get("file", original)})
        issues = R.in_focus(history[base]["review"], focus)
        reporter.heartbeat(f"{label}: fixing {len(issues)} issue{'s' if len(issues) != 1 else ''}", progress=(n - 1) / total)
        rep = _RoundReporter(reporter, label)
        try:
            out = agent(rep, ins, R.fix_text(kind_label, issues)) or {}
        except Exception as err:                    # the agent's preview renders refused: stop, keep what's done
            if not is_spend_limit(err):
                raise
            stopped, cut = "spend_limit", n
            break
        spent["usage_usd"] += float(out.get("cost_usd") or 0)
        item = (rep.proposal or {}).get("items", [None])[0]
        if not item:
            stopped = "no_change"
            break
        ins = dict(ins, **{target: item["new"]})
        reporter.heartbeat(f"{label}: rendering", progress=(n - 0.6) / total)
        t0 = clock()
        try:
            rendered = renders(target, ins, lambda: reporter.heartbeat(f"{label}: rendering"))
        except Exception as err:                    # Modal refused the review renders: this round can't be reviewed
            if not is_spend_limit(err):
                raise
            spent["gpu_minutes"] += (clock() - t0) / 60
            stopped, cut = "spend_limit", n
            break
        spent["gpu_minutes"] += (clock() - t0) / 60
        reporter.heartbeat(f"{label}: reviewing", progress=(n - 0.3) / total)
        review = ai_review(images_of(rendered), refs or [], name, R.review_notes(issues), motion=motion_of(rendered),
                           frames=rendered.get("still_frames") or {})
        spent["usage_usd"] += float(((review.get("usage") or {}).get("cost_usd")) or 0)
        score = R.focus_score(review, focus)
        summary = f"Round {n}: {item.get('summary') or 'the agent’s fixes'}"
        reporter.emit("proposal", summary=summary, message=f"{label}: ready for review",
                      items=[dict(item, old=old or original, summary=summary)],
                      round={"n": n, "fixes": issues, "renders": rendered, "review": review, "focus_score": score})
        history.append({"review": review, "file": item["new"]})
        done.append({"round": n, "new": item["new"], "verdict": review.get("verdict"), "scores": review.get("scores") or {},
                     "focus_score": score, "agent_cost_usd": round(float(out.get("cost_usd") or 0), 4)})
        stopped = R.should_stop(history, focus, cap, spent)
    if stopped == "spend_limit":
        kept = f"round{'s' if len(done) != 1 else ''} {', '.join(str(d['round']) for d in done)} kept for approval" if done else "no round finished"
        reporter.heartbeat(f"Stopped: Modal's spend limit is reached (round {cut} wasn't reviewed; {kept})")
    return {"control": control, "rounds": done, "stopped": stopped, "stopped_text": R.STOP_TEXT.get(stopped, stopped), "focus": focus,
            "cut_round": cut,
            "start_score": R.focus_score(start_review["ai"], focus), "cap": cap,
            "best_round": R.best_index(history, focus) if cap.get("target") is not None else None,
            "gpu_seconds": round(spent["gpu_minutes"] * 60, 1), "cost_usd": round(spent["usage_usd"], 4)}
