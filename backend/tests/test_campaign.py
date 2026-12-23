"""Fix-round campaigns: run after run from the best round until every score reaches the target, trying computer use
after scripts and then keeping whichever gains more per round."""
from dolly_core.rounds import ASPECTS
from jobs.models import Job
from jobs.services import apply_event, start_job
from production.campaign import next_mode
from production.models import Review
from projects.revisions import files_at

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)
from .test_review import _reviewed_base
from .test_scenes import ev


def _scores(v, **over):
    return dict({a: v for a in ASPECTS}, **over)


def _run(job, store, old, scores_per_round, seq=1, stopped="no_improvement"):
    news = []
    for n, sc in enumerate(scores_per_round, 1):
        new = store.put_bytes(f"BLENDER {job.id} round {n}".encode())
        news.append(new)
        rv = {"verdict": "not_yet", "summary": "", "scores": sc, "issues": [{"aspect": "hands", "severity": "high", "where": "x",
                                                                             "what": "hands", "fix": "x"}], "strengths": []}
        apply_event(ev(job, seq + n, "proposal", summary=f"Round {n}", items=[{"path": "style/base/adult.blend", "old": old, "new": new}],
                       round={"n": n, "fixes": [], "renders": {}, "review": rv}))
    apply_event(ev(job, seq + len(scores_per_round) + 1, "done", rounds=[{"round": n} for n in range(1, len(news) + 1)],
                   stopped=stopped))
    return news


def test_a_campaign_continues_from_the_best_round_and_tries_computer_use(setup, spawned, store, django_capture_on_commit_callbacks):
    c, p, u = setup
    rid = _reviewed_base(c, store, spawned, _scores(3))
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    job = start_job(p, "character.rounds", user=u, target="style/base/adult",
                    params={"review": rid, "rounds": 40, "cap": {"target": 8}, "campaign": {"target": 8, "max_runs": 4}})
    assert job.params["control"] == "scripts"
    with django_capture_on_commit_callbacks(execute=True):
        news = _run(job, store, old, [_scores(5), _scores(6, hands=4), _scores(4)])
    # run 2 starts from run 1's best round (the highest lowest score: round 1), still replacing the project's file
    nxt = Job.objects.filter(type="character.rounds").exclude(pk=job.pk).get()
    best = Review.objects.get(item__new_hash=news[0])
    assert nxt.params["review"] == best.id and nxt.params["control"] == "computer_use"
    call = next(x for x in reversed(spawned) if x["fn"] == "character_rounds")
    assert call["control"] == "computer_use" and call["old"] == old and call["inputs"]["style/base/adult.blend"] == news[0]
    hist = Job.objects.get(pk=job.pk).params["campaign"]["history"]
    assert hist[0]["control"] == "scripts" and round(hist[0]["gain"], 3) == round((5 - 3) / 3, 3)
    # run 2 (computer use) reaches 8 on every aspect: the campaign ends there
    with django_capture_on_commit_callbacks(execute=True):
        _run(nxt, store, old, [_scores(8, hands=9)], stopped="target_met")
    assert Job.objects.filter(type="character.rounds").count() == 2
    assert Job.objects.get(pk=nxt.pk).params["campaign"]["ended"] == "target_met"


def test_the_mode_that_gains_more_per_round_is_kept():
    h = lambda *xs: [{"control": c, "gain": g} for c, g in xs]
    assert next_mode([]) == "scripts"
    assert next_mode(h(("scripts", 0.5))) == "computer_use"                                   # always tried once
    assert next_mode(h(("scripts", 0.5), ("computer_use", 0.9))) == "computer_use"
    assert next_mode(h(("scripts", 0.5), ("computer_use", 0.1))) == "scripts"
    assert next_mode(h(("scripts", 0.5), ("computer_use", 0.1), ("scripts", 0.0), ("computer_use", 0.9))) == "computer_use"
