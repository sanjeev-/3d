import json

from django.core.files.uploadedfile import SimpleUploadedFile

from jobs.models import Job
from jobs.services import apply_event
from production.models import Review
from projects.revisions import files_at

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)
from .test_scenes import ev


def test_review_a_base_model_then_approve_and_fix(setup, spawned, store):
    c, p, _ = setup
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    c.post("/api/projects/poc/style/refs/", {"files": [SimpleUploadedFile("look.png", b"\x89PNG ref")]})
    assert c.post("/api/projects/poc/reviews/", {"target": "nonsense"}, format="json").status_code == 400
    r = c.post("/api/projects/poc/reviews/", {"target": "style/base/adult", "notes": "check the hands"}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "review_render" and call["target"] == "style/base/adult.blend" and "style/refs/look.png" in call["inputs"]
    job = Job.objects.get(type="review.render")
    stills = {k: [store.put_bytes(f"{k}{i}".encode())] for i, k in enumerate(("turntable", "walk", "talk"))}
    apply_event(ev(job, 1, "done", report={"rendered": ["turntable"]}, videos={"turntable": store.put_bytes(b"mp4")}, stills=stills,
                   expressions={"smile": store.put_bytes(b"smile")}, talk_line="x"))
    ai_call = spawned[-1]
    assert ai_call["fn"] == "review_ai" and ai_call["name"] == "Adult (base model)" and ai_call["notes"] == "check the hands"
    assert len(ai_call["refs"]) == 1 and ai_call["images"]["expressions"]["smile"]
    rows = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["reviews"]
    assert rows[0]["state"] == "reviewing" and rows[0]["current"]
    ai_job = Job.objects.get(type="review.ai")
    verdict = {"verdict": "close", "summary": "Nearly there.", "scores": {"hands": 5}, "strengths": ["face"],
               "issues": [{"aspect": "hands", "severity": "high", "where": "turntable 90°", "what": "fingers too long", "fix": "shorten fingers 8%"}]}
    apply_event(ev(ai_job, 1, "done", **verdict))
    row = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["reviews"][0]
    assert row["state"] == "reviewed" and row["ai"]["issues"][0]["what"] == "fingers too long"
    # the review renders are served to the page
    assert c.get(f"/api/projects/poc/blob/{stills['walk'][0]}/").status_code == 302
    # fix with an agent: instructions built from the chosen issue, on the base model's own files
    rid = row["id"]
    assert c.post(f"/api/projects/poc/reviews/{rid}/fix/", {"issues": []}, format="json").status_code == 400
    r = c.post(f"/api/projects/poc/reviews/{rid}/fix/", {"issues": [0], "extra": "keep the nails"}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "agent_job" and call["target"] == "style/base/adult.blend" and "shorten fingers 8%" in call["instructions"]
    assert "keep the nails" in call["instructions"] and all(k.startswith("style/") for k in call["inputs"])
    # approve: recorded in style.json
    assert c.post(f"/api/projects/poc/reviews/{rid}/approve/").status_code == 200
    p.refresh_from_db()
    style = json.loads(store.get_bytes(files_at(p)["style/style.json"]))
    assert style["approved_bases"]["adult"]["review"] == rid
    # a new version of the base: the old review can't approve it
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v2")})
    assert c.post(f"/api/projects/poc/reviews/{rid}/approve/").status_code == 409
    assert not c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["reviews"][0]["current"]


def _reviewed_base(c, store, spawned, scores):
    """A base model with one finished review (scores given); returns the review id."""
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    rid = c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json").json()["reviews"][0]["id"]
    job = Job.objects.filter(type="review.render").latest("created")
    apply_event(ev(job, 1, "done", stills={"turntable": [store.put_bytes(b"t")]}, expressions={}))
    ai = Job.objects.filter(type="review.ai").latest("created")
    apply_event(ev(ai, 1, "done", verdict="not_yet", summary="Crouched walk.", scores=scores, strengths=[],
                   issues=[{"aspect": "motion", "severity": "high", "where": "walk", "what": "knees stay bent", "fix": "straighten"}]))
    return rid


def test_a_proposed_fix_is_reviewed_before_you_look(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3, "feet": 4})
    fix = Job.objects.get(pk=c.post(f"/api/projects/poc/reviews/{rid}/fix/", {"issues": [0]}, format="json").json()["id"])
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    new = store.put_bytes(b"BLENDER base v1 straighter knees")
    apply_event(ev(fix, 1, "proposal", summary="Straightened the knees", items=[{"path": "style/base/adult.blend", "old": old, "new": new}]))
    # the proposed version (not the project's) is rendered for review, alongside the before/after motion videos
    call = next(x for x in reversed(spawned) if x["fn"] == "review_render")
    assert call["inputs"]["style/base/adult.blend"] == new and any(x["fn"] == "change_motion" for x in spawned)
    auto = Review.objects.get(item__isnull=False)
    assert auto.blend_hash == new and auto.fix_of_id == rid and "knees stay bent" in auto.notes
    item = c.get("/api/projects/poc/changesets/?target=style/base/adult").json()[0]["items"][0]
    assert item["review"]["state"] == "rendering" and item["review"]["fix_of"] == rid
    # the AI review finishes: the card shows each aspect before -> after
    apply_event(ev(auto.render_job, 1, "done", stills={"turntable": [store.put_bytes(b"t2")]}, expressions={}))
    ai = Job.objects.filter(type="review.ai").latest("created")
    assert "proposed fix" in next(x for x in reversed(spawned) if x["fn"] == "review_ai")["notes"]
    apply_event(ev(ai, 1, "done", verdict="close", summary="Better.", scores={"motion": 4, "feet": 3}, strengths=[], issues=[]))
    rv = c.get("/api/projects/poc/changesets/?target=style/base/adult").json()[0]["items"][0]["review"]
    assert rv["state"] == "reviewed" and rv["verdict_before"] == "not_yet" and rv["verdict_after"] == "close"
    assert rv["scores"] == [{"aspect": "feet", "before": 4, "after": 3}, {"aspect": "motion", "before": 3, "after": 4}]
    # the proposal's review is listed with the base's reviews, marked as a proposed version (not current)
    rows = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["reviews"]
    assert rows[0]["item"] == auto.item_id and not rows[0]["current"]


def test_proposal_reviews_can_be_turned_off(setup, spawned, store):
    c, p, _ = setup
    assert c.get("/api/projects/poc/settings/").json()["review_proposals"] is True        # default on
    assert c.patch("/api/projects/poc/settings/", {"review_proposals": "no"}, format="json").status_code == 400
    assert c.patch("/api/projects/poc/settings/", {"bogus": 1}, format="json").status_code == 400
    assert c.patch("/api/projects/poc/settings/", {"review_proposals": False}, format="json").json()["review_proposals"] is False
    rid = _reviewed_base(c, store, spawned, {"motion": 3})
    fix = Job.objects.get(pk=c.post(f"/api/projects/poc/reviews/{rid}/fix/", {"issues": [0]}, format="json").json()["id"])
    n = len(spawned)
    p.refresh_from_db()
    apply_event(ev(fix, 1, "proposal", summary="x", items=[{"path": "style/base/adult.blend", "old": files_at(p)["style/base/adult.blend"],
                                                            "new": store.put_bytes(b"v2")}]))
    assert [x["fn"] for x in spawned[n:]] == ["change_motion"] and not Review.objects.filter(item__isnull=False).exists()
    assert c.get("/api/projects/poc/changesets/").json()[0]["items"][0]["review"] is None


def _finish(store, verdict, scores):
    job = Job.objects.filter(type="review.render").latest("created")
    apply_event(ev(job, 1, "done", stills={"turntable": [store.put_bytes(b"t")]}, expressions={}))
    ai = Job.objects.filter(type="review.ai").latest("created")
    apply_event(ev(ai, 1, "done", verdict=verdict, summary="", scores=scores, strengths=[], issues=[]))


def test_review_history_and_style_status(setup, spawned, store):
    c, p, _ = setup
    up = lambda body: c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", body)})
    up(b"BLENDER v1")
    base = c.get("/api/projects/poc/style/").json()["base_models"][0]
    assert base["review"] == {"latest_verdict": None, "latest_review": None, "current_verdict": None, "reviewed_current": False,
                              "approved_current": False, "reviews": 0}
    c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json")
    _finish(store, "not_yet", {"motion": 3})
    c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json")     # same version again
    _finish(store, "close", {"motion": 4})
    up(b"BLENDER v2")
    rid = c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json").json()["reviews"][0]["id"]
    _finish(store, "reads_as_human", {"motion": 8})
    c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json")     # still rendering: not a point
    h = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["history"]
    assert [x["scores"]["motion"] for x in h] == [4, 8] and [x["current"] for x in h] == [False, True]   # one point per version
    base = c.get("/api/projects/poc/style/").json()["base_models"][0]["review"]
    assert base["latest_verdict"] == "reads_as_human" and base["reviewed_current"] and not base["approved_current"]
    c.post(f"/api/projects/poc/reviews/{rid}/approve/")
    assert c.get("/api/projects/poc/style/").json()["base_models"][0]["review"]["approved_current"]
    up(b"BLENDER v3")                                    # a new version: no longer the approved one, not reviewed
    base = c.get("/api/projects/poc/style/").json()["base_models"][0]["review"]
    assert not base["approved_current"] and not base["reviewed_current"] and base["latest_verdict"] == "reads_as_human"
