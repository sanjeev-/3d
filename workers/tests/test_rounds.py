"""Fix rounds with the agent, the renders and the reviewer faked: what each round proposes, and when the loop stops."""
import pytest

from dolly_worker.rounds import run_rounds

from .test_agent import Recorder

TARGET = "style/base/male.blend"


def review(verdict="not_yet", motion=4, feet=4, face=6, issues=("motion", "feet_contact", "face")):
    return {"verdict": verdict, "summary": "", "scores": {"motion": motion, "feet_contact": feet, "face": face},
            "issues": [{"aspect": a, "severity": "high" if a == "motion" else "medium", "where": "walk", "what": f"{a} is off",
                        "fix": f"fix the {a}"} for a in issues], "strengths": [], "usage": {"cost_usd": 0.5}}


class Fakes:
    def __init__(self, reviews, change=True):
        self.reviews, self.change = list(reviews), change
        self.asked, self.rendered, self.notes, self.motion, self.n = [], [], [], [], 0

    def agent(self, rep, ins, text):
        self.asked.append((ins[TARGET], text))
        rep.heartbeat("Agent turn 3")
        if self.change:
            self.n += 1
            rep.emit("proposal", items=[{"path": TARGET, "old": ins[TARGET], "new": f"v{self.n}", "summary": "shorter stride",
                                         "steps": ["set the stride"], "preview_before": "b", "preview_after": "a"}])
        return {"cost_usd": 1.25}

    def renders(self, t, ins, beat):
        beat()
        self.rendered.append(ins[t])
        return {"stills": {"turntable": ["t1"], "walk": ["w1"], "talk": []}, "still_frames": {"walk": [26]},
                "expressions": {}, "videos": {"walk": "wv"}, "motion": {"ok": False, "summary": "a pop", "issues": []},
                "tests": {"turn": {"motion": {"ok": True, "issues": []}}, "talk": {"motion": {"skipped": "no rig"}}}}

    def ai(self, images, refs, name, notes, motion=None, frames=None):
        self.notes.append(notes)
        self.motion.append((motion, frames))
        return self.reviews.pop(0)


def go(f, focus=("motion", "feet_contact"), cap=None, start=None):
    rec = Recorder()
    out = run_rounds(reporter=rec, store=None, target=TARGET, inputs={TARGET: "v0", "style/style.json": "s"},
                     start_review={"id": 7, "ai": start or review()}, focus=list(focus), cap=cap or {"rounds": 3},
                     kind_label="base model", spec={}, refs=["r1"], name="Male (base model)",
                     agent=f.agent, renders=f.renders, ai_review=f.ai, clock=iter(range(0, 10_000, 300)).__next__)
    props = [d for k, d in rec.events if k == "proposal"]
    beats = [d.get("message", "") for k, d in rec.events if k == "heartbeat"]
    return out, props, beats


def test_three_rounds_each_a_proposal_against_the_original_file():
    f = Fakes([review(motion=5, feet=5), review(motion=6, feet=6), review(motion=7, feet=6)])
    out, props, beats = go(f)
    assert [r["round"] for r in out["rounds"]] == [1, 2, 3] and out["stopped"] == "rounds"
    assert [p["items"][0]["old"] for p in props] == ["v0", "v0", "v0"]            # approve one, the others conflict
    assert [p["items"][0]["new"] for p in props] == ["v1", "v2", "v3"]
    assert [a[0] for a in f.asked] == ["v0", "v1", "v2"]                         # each round builds on the last
    assert f.rendered == ["v1", "v2", "v3"]
    assert props[0]["round"]["review"]["scores"]["motion"] == 5 and props[0]["round"]["focus_score"] == 5
    assert props[1]["summary"].startswith("Round 2: shorter stride")
    # only the focus issues, most severe first; the reviewer is told what the agent was asked to fix
    assert "motion is off" in f.asked[0][1] and "face is off" not in f.asked[0][1]
    assert f.asked[0][1].index("motion is off") < f.asked[0][1].index("feet_contact is off")
    assert "[motion] motion is off" in f.notes[0]
    assert "Round 2 of 3: fixing 2 issues" in beats and "Round 1 of 3: Agent turn 3" in beats and "Round 3 of 3: rendering" in beats
    assert out["cost_usd"] == pytest.approx(3 * 1.25 + 3 * 0.5) and out["gpu_seconds"] == 900
    assert out["start_score"] == 4 and out["stopped_text"] == "all the rounds ran"


def test_stops_when_it_reads_as_human():
    f = Fakes([review(motion=6, feet=6), review("reads_as_human", motion=9, feet=9, issues=())])
    out, props, _ = go(f, cap={"rounds": 5})
    assert out["stopped"] == "approved" and len(props) == 2


def test_stops_when_the_focus_scores_stop_improving():
    f = Fakes([review(motion=6, feet=5), review(motion=5, feet=6, face=9)])       # face up, but it isn't the focus
    out, props, _ = go(f, cap={"rounds": 5})
    assert out["stopped"] == "no_improvement" and len(props) == 2                 # the worse round is still proposed


def test_stops_at_the_caps_and_when_nothing_is_left_or_changed():
    f = Fakes([review(motion=5, feet=5), review(motion=6, feet=6)])
    out, props, _ = go(f, cap={"rounds": 5, "gpu_minutes": 9})                    # each fake render takes 5 minutes
    assert out["stopped"] == "gpu_cap" and len(props) == 2
    f = Fakes([review(motion=5, feet=5)])
    out, props, _ = go(f, cap={"rounds": 5, "usage_usd": 1.5})
    assert out["stopped"] == "usage_cap" and len(props) == 1
    f = Fakes([review(motion=5, feet=5, issues=("face",))])
    out, props, _ = go(f, cap={"rounds": 5})
    assert out["stopped"] == "no_issues" and len(props) == 1
    out, props, _ = go(Fakes([], change=False))
    assert out["stopped"] == "no_change" and props == [] and out["rounds"] == []
    out, props, _ = go(Fakes([]), start=review(issues=("face",)))                # nothing in the focus to begin with
    assert out["stopped"] == "no_issues" and props == []


ROOT = __import__("pathlib").Path(__file__).resolve().parents[2] / "scratch/dolly_import/poc_mystery_remake"


@pytest.mark.skipif(not (ROOT / TARGET).exists(), reason="needs the staged POC import (and Blender with a GPU)")
def test_one_round_with_real_review_renders(tmp_path):
    """The loop around the real renders: a scripted 'agent' edit, real review renders of the proposed file (short),
    the reviewer faked."""
    from dolly_worker.blender import run
    from dolly_worker.review import run_review_renders

    from .test_agent import LocalStore
    store = LocalStore(tmp_path / "blobs")
    inputs = {p: store.put_file(ROOT / p)[0] for p in (TARGET, "style/base/female.blend") if (ROOT / p).exists()}
    edit = tmp_path / "edit.py"
    edit.write_text("import bpy\nbpy.context.scene.render.film_transparent = False\nbpy.ops.wm.save_mainfile()\n")

    def agent(rep, ins, text):
        work = tmp_path / "work.blend"
        work.write_bytes(store.get_bytes(ins[TARGET]))
        run(work, edit)
        new, _ = store.put_file(work)
        rep.emit("proposal", items=[{"path": TARGET, "old": ins[TARGET], "new": new, "summary": "an edit", "steps": []}])
        return {"cost_usd": 0.1}

    def renders(t, ins, beat):
        return run_review_renders(reporter=Recorder(), store=store, target=t, inputs=ins, turntable_frames=8, walk_frames=12)

    seen = []

    def ai(images, refs, name, notes, motion=None, frames=None):
        seen.append(images)
        return review("close", motion=6, feet=6)

    rec = Recorder()
    out = run_rounds(reporter=rec, store=store, target=TARGET, inputs=inputs, start_review={"id": 1, "ai": review()},
                     focus=["motion"], cap={"rounds": 1}, kind_label="base model", spec={}, name="Male (base model)",
                     agent=agent, renders=renders, ai_review=ai)
    prop = [d for k, d in rec.events if k == "proposal"][0]
    assert out["stopped"] == "rounds" and len(out["rounds"]) == 1 and prop["items"][0]["old"] == inputs[TARGET]
    assert seen[0]["turntable"] and seen[0]["walk"], seen                     # the reviewer got real stills
    assert prop["round"]["renders"]["videos"].get("turntable") and out["gpu_seconds"] > 0


def test_target_mode_continues_from_the_best_version_until_every_focus_score_reaches_it():
    f = Fakes([review(motion=6, feet=6), review(motion=4, feet=4), review("reads_as_human", motion=7, feet=8),
               review(motion=8, feet=9)])
    out, props, _ = go(f, cap={"target": 8, "rounds": 10})
    assert out["stopped"] == "target_met" and len(props) == 4 and out["best_round"] == 4
    # round 2 was worse, so round 3 started again from round 1's file and its review's issues
    assert [a[0] for a in f.asked] == ["v0", "v1", "v1", "v3"]
    assert out["stopped_text"] == "every score reached the target"


def test_each_round_hands_the_reviewer_the_motion_check_and_the_stills_frames():
    f = Fakes([review(motion=5, feet=5)])
    go(f, cap={"rounds": 1})
    motion, frames = f.motion[0]
    assert motion == {"walk": {"ok": False, "summary": "a pop", "issues": []}, "test_turn": {"ok": True, "issues": []},
                      "test_talk": {"skipped": "no rig"}}
    assert frames == {"walk": [26]}


class Refused(Exception):
    pass


def test_stops_cleanly_when_modal_refuses_the_renders_for_its_spend_limit():
    f = Fakes([review(motion=5, feet=5), review(motion=6, feet=6)])
    real = f.renders

    def renders(t, ins, beat):
        if len(f.rendered) == 1:                  # round 2's renders: the workspace is over its limit
            raise Refused("Function call failed: workspace billing limit reached")
        return real(t, ins, beat)
    f.renders = renders
    out, props, beats = go(f)
    assert out["stopped"] == "spend_limit" and out["stopped_text"] == "Modal's spend limit is reached"
    assert [r["round"] for r in out["rounds"]] == [1] and len(props) == 1 and out["cut_round"] == 2
    assert props[0]["items"][0]["new"] == "v1"                    # the finished round is kept for approval
    assert beats[-1] == "Stopped: Modal's spend limit is reached (round 2 wasn't reviewed; round 1 kept for approval)"


def test_stops_when_the_agent_is_refused_for_the_spend_limit_too():
    f = Fakes([review(motion=5, feet=5)])

    def agent(rep, ins, text):
        raise RuntimeError("could not start: spend limit reached")
    f.agent = agent
    out, props, beats = go(f)
    assert out["stopped"] == "spend_limit" and out["rounds"] == [] and not props and out["cut_round"] == 1
    assert "no round finished" in beats[-1]


def test_other_render_errors_still_fail_the_run():
    f = Fakes([review(motion=5, feet=5)])

    def renders(t, ins, beat):
        raise RuntimeError("Blender crashed")
    f.renders = renders
    with pytest.raises(RuntimeError, match="Blender crashed"):
        go(f)
