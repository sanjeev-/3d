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


def _all(v, **over):
    return {"verdict": "close", "scores": dict({a: v for a in R.ASPECTS}, **over), "issues": [{"aspect": "motion", "severity": "high"}]}


def test_target_mode_goes_on_until_every_score_reaches_it():
    cap, none = R.normalise_cap({"target": 8}, None), {"gpu_minutes": 0, "usage_usd": 0}
    assert cap["target"] == 8 and cap["rounds"] == 20 and cap["patience"] == 3
    h = lambda *rs: [{"review": r} for r in rs]
    # "reads as human" doesn't stop it while a score is under the target
    assert R.should_stop(h(_all(5), dict(_all(7), verdict="reads_as_human")), None, cap, none) is None
    assert R.should_stop(h(_all(5), _all(9, hands=8)), None, cap, none) == "target_met"
    # one round that doesn't help isn't the end; `patience` of them after the best one is
    assert R.should_stop(h(_all(5), _all(6), _all(5)), None, cap, none) is None
    assert R.should_stop(h(_all(5), _all(6), _all(5), _all(5), _all(6, hands=4)), None, cap, none) == "no_improvement"
    # the best round is the one with the highest lowest score, then the mean
    assert R.best_index(h(_all(5), _all(9, hands=3), _all(6)), None) == 2
    with pytest.raises(ValueError):
        R.normalise_cap({"target": 11}, None)
    assert R.normalise_cap({"target": 8}, 99)["rounds"] == R.MAX_TARGET_ROUNDS


def test_modals_spend_limit_is_a_stop_reason():
    from dolly_core.rounds import STOP_TEXT
    from dolly_core.spendlimit import is_spend_limit
    assert STOP_TEXT["spend_limit"] == "Modal's spend limit is reached"
    assert is_spend_limit(RuntimeError("Workspace spending limit exceeded")) and is_spend_limit("billing-limit reached")
    assert not is_spend_limit(RuntimeError("rate limit exceeded")) and not is_spend_limit(None) and not is_spend_limit("")
