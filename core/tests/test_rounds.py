"""Fix rounds: the instructions and the stopping rules Django and the worker share."""
import pytest

from dolly_core import rounds as R


def rv(verdict="not_yet", **scores):
    return {"verdict": verdict, "scores": scores, "issues": [{"aspect": a, "severity": "low" if a == "face" else "high",
                                                              "where": "walk", "what": f"{a} off", "fix": "x"} for a in scores]}


def test_fix_text_lists_the_issues_in_order():
    t = R.fix_text("base model", R.in_focus(rv(face=5, motion=3), None), extra="keep the nails")
    assert t.index("motion off") < t.index("face off") and "this base model" in t and "keep the nails" in t
    with pytest.raises(ValueError):
        R.fix_text("character", [])
    assert "[motion] motion off" in R.review_notes(rv(motion=3)["issues"]) and "(not recorded)" in R.review_notes([])


def test_focus_score_and_caps():
    assert R.focus_score(rv(motion=4, face=8), ["motion"]) == 4 and R.focus_score(rv(motion=4, face=8), []) == 6
    assert R.normalise_cap({}, None) == {"rounds": 3, "gpu_minutes": 60.0, "usage_usd": 20.0}
    assert R.normalise_cap({"gpu_minutes": "30"}, 50)["rounds"] == 10
    with pytest.raises(ValueError):
        R.normalise_cap({"usage_usd": 0}, 3)


def test_stopping_rules():
    cap, none = R.normalise_cap({}, 3), {"gpu_minutes": 0, "usage_usd": 0}
    h = lambda *reviews: [{"review": r} for r in reviews]
    assert R.should_stop(h(rv(motion=3)), ["motion"], cap, none) is None
    assert R.should_stop(h(rv(face=3)), ["motion"], cap, none) == "no_issues"
    assert R.should_stop(h(rv(motion=3), rv("reads_as_human", motion=9)), ["motion"], cap, none) == "approved"
    assert R.should_stop(h(rv(motion=3), rv(motion=3, face=9)), ["motion"], cap, none) == "no_improvement"
    assert R.should_stop(h(rv(motion=3), rv(motion=4)), ["motion"], cap, none) is None
    assert R.should_stop(h(rv(motion=3), rv(motion=4), rv(motion=5), rv(motion=6)), ["motion"], cap, none) == "rounds"
    assert R.should_stop(h(rv(motion=3), rv(motion=4)), ["motion"], cap, {"gpu_minutes": 61, "usage_usd": 0}) == "gpu_cap"
    assert R.should_stop(h(rv(motion=3), rv(motion=4)), ["motion"], cap, {"gpu_minutes": 0, "usage_usd": 20}) == "usage_cap"
    assert set(R.STOP_TEXT) >= {"approved", "rounds", "gpu_cap", "usage_cap", "no_improvement", "no_issues", "no_change"}
