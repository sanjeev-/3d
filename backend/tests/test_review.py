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
    # the references it's judged against, shown beside the renders: the style's, and the ones its AI review was given
    d = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()
    assert d["refs"] == [{"path": "style/refs/look.png", "hash": ai_call["refs"][0], "name": "look.png", "own": False}]
    assert rows[0]["refs_used"] == ai_call["refs"]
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
                              "approved_current": False, "reviews": 0, "waiting": None, "walk_motion": None, "current_review": None,
                              "stubborn": None}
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


def test_fix_rounds_overnight_each_round_a_reviewed_change(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3, "feet_contact": 4, "face": 6})
    assert c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["face"]}, format="json").status_code == 400   # no face issues
    assert c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["motion"], "cap": {"gpu_minutes": 0}}, format="json").status_code == 400
    r = c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["motion", "feet_contact", "nonsense"], "rounds": 3,
                                                           "cap": {"gpu_minutes": 45, "usage_usd": 12}}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "character_rounds" and call["target"] == "style/base/adult.blend"
    assert call["focus"] == ["motion", "feet_contact"] and call["cap"] == {"rounds": 3, "gpu_minutes": 45.0, "usage_usd": 12.0}
    assert call["start_review"]["id"] == rid and call["start_review"]["ai"]["issues"][0]["what"] == "knees stay bent"
    assert call["kind_label"] == "base model" and call["name"] == "Adult (base model)" and all(k.startswith("style/") for k in call["inputs"])
    job = Job.objects.get(type="character.rounds")
    assert job.status == "queued"
    rounds = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["rounds"]
    assert rounds[0]["job"] == job.id and rounds[0]["focus"] == ["motion", "feet_contact"] and rounds[0]["rounds"] == []
    apply_event(ev(job, 1, "heartbeat", message="Round 1 of 3: rendering", progress=0.2))
    assert c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["rounds"][0]["message"] == "Round 1 of 3: rendering"
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    news = [store.put_bytes(f"BLENDER base round {n}".encode()) for n in (1, 2)]
    for n, (new, motion) in enumerate(zip(news, (5, 7)), 1):
        rv = {"verdict": "close", "summary": f"Round {n} better.", "scores": {"motion": motion, "feet_contact": 5, "face": 6},
              "issues": [], "strengths": []}
        apply_event(ev(job, 1 + n, "proposal", summary=f"Round {n}: straighter knees", message=f"Round {n} of 3: ready for review",
                       items=[{"path": "style/base/adult.blend", "old": old, "new": new, "summary": f"Round {n}: straighter knees"}],
                       round={"n": n, "fixes": [{"aspect": "motion", "what": "knees stay bent"}], "focus_score": motion,
                              "renders": {"stills": {"turntable": ["t"]}, "videos": {"walk": "w"}}, "review": rv}))
    apply_event(ev(job, 4, "done", rounds=[{"round": 1}, {"round": 2}], stopped="no_improvement",
                   stopped_text="the focus scores stopped improving", gpu_seconds=1200, cost_usd=4.5))
    job.refresh_from_db()
    assert job.status == "waiting_approval" and float(job.cost_usd) == 4.5
    # both rounds are changes on one changeset, each with its own review (round 2 fixes round 1's), none re-rendered
    cs = job.changeset
    items = list(cs.items.order_by("id"))
    assert [i.new_hash for i in items] == news and all(i.old_hash == old for i in items)
    revs = [Review.objects.get(item=i) for i in items]
    assert [r.fix_of_id for r in revs] == [rid, revs[0].id] and revs[1].ai["scores"]["motion"] == 7
    assert not any(x["fn"] == "review_render" and x["inputs"]["style/base/adult.blend"] in news for x in spawned)
    card = c.get("/api/projects/poc/changesets/?target=style/base/adult").json()[0]
    assert [i["review"]["state"] for i in card["items"]] == ["reviewed", "reviewed"]
    assert {"aspect": "motion", "before": 5, "after": 7} in card["items"][1]["review"]["scores"]
    got = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()
    rd = got["rounds"][0]
    assert rd["stopped_text"] == "the focus scores stopped improving" and rd["status"] == "waiting_approval"
    assert [x["review"] for x in rd["rounds"]] == [r.id for r in revs] and rd["rounds"][1]["scores"]["motion"] == 7
    # approve round 2: the base model becomes it, and round 1 conflicts
    assert c.post(f"/api/changeset-items/{items[1].id}/approve/").status_code == 200
    p.refresh_from_db()
    assert files_at(p)["style/base/adult.blend"] == news[1]
    c.post(f"/api/changeset-items/{items[0].id}/approve/")
    items[0].refresh_from_db()
    assert items[0].state == "conflict"
    # the budget counts the rounds' GPU time
    from jobs.budget import extra_gpu_hours
    assert extra_gpu_hours(job) == 1200 / 3600


def test_issues_across_versions_fixed_still_there_or_new(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3})              # v1: "knees stay bent"
    v1 = Review.objects.get(pk=rid)
    v1.ai["issues"].append({"aspect": "feet_contact", "severity": "medium", "where": "walk 40%", "what": "left foot slides at heel strike", "fix": "lock it"})
    v1.save()
    row = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["reviews"][0]
    assert row["issue_changes"] is None                                  # nothing earlier to compare with
    # v2 of the base, reviewed: the knee issue is rephrased (still there), the foot is gone (fixed), the eyes are new
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v2")})
    c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json")
    apply_event(ev(Job.objects.filter(type="review.render").latest("created"), 1, "done", stills={"turntable": [store.put_bytes(b"t")]}, expressions={}))
    ai = Job.objects.filter(type="review.ai").latest("created")
    apply_event(ev(ai, 1, "done", verdict="close", summary="Better.", scores={"motion": 5}, strengths=[], issues=[
        {"aspect": "eyes", "severity": "low", "where": "talk", "what": "eyes don't follow the head turn", "fix": "x"},
        {"aspect": "motion", "severity": "high", "where": "walk", "what": "the knee is still bent in the stride", "fix": "x"}]))
    row = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["reviews"][0]
    ch = row["issue_changes"]
    assert ch["against"] == rid and ch["status"] == ["new", "still"]
    assert ch["counts"] == {"fixed": 1, "still": 1, "new": 1} and ch["fixed"][0]["what"] == "left foot slides at heel strike"
    assert ch["still"][0]["before"]["what"] == "knees stay bent" and ch["still"][0]["after"] == 1
    # a proposed fix's card compares with the review it was asked to fix
    fix = Job.objects.get(pk=c.post(f"/api/projects/poc/reviews/{row['id']}/fix/", {"issues": [1]}, format="json").json()["id"])
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    apply_event(ev(fix, 1, "proposal", summary="Straighter", items=[{"path": "style/base/adult.blend", "old": old, "new": store.put_bytes(b"v3")}]))
    auto = Review.objects.get(item__isnull=False)
    apply_event(ev(auto.render_job, 1, "done", stills={"turntable": [store.put_bytes(b"t3")]}, expressions={}))
    apply_event(ev(Job.objects.filter(type="review.ai").latest("created"), 1, "done", verdict="close", summary="", scores={"motion": 7},
                   strengths=[], issues=[{"aspect": "eyes", "severity": "low", "where": "talk", "what": "the eyes don't follow the head", "fix": "x"}]))
    card = c.get("/api/projects/poc/changesets/?target=style/base/adult").json()[0]["items"][0]["review"]
    assert card["issues"]["against"] == row["id"] and card["issues"]["counts"] == {"fixed": 1, "still": 1, "new": 0}
    assert card["issues"]["fixed"][0]["what"] == "the knee is still bent in the stride"


def test_motion_tests_are_proposed_next_to_the_walk_and_each_filmed(setup, spawned, store):
    c, p, _ = setup
    assert c.post("/api/projects/poc/motion-tests/", {"target": "style/base/adult"}, format="json").status_code == 400  # no file yet
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    assert c.post("/api/projects/poc/motion-tests/", {"target": "../etc"}, format="json").status_code == 400
    r = c.post("/api/projects/poc/motion-tests/", {"target": "style/base/adult"}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "motion_tests" and call["target"] == "style/base/adult.blend"
    assert all(k.startswith("style/") for k in call["inputs"])
    job = Job.objects.get(pk=r.json()["id"])
    assert job.type == "character.motion_tests" and job.target == "style/base/adult"
    # the worker proposes the file with the tests in it; the motion videos film each test too
    p.refresh_from_db()
    old, new = files_at(p)["style/base/adult.blend"], store.put_bytes(b"BLENDER base v1 + tests")
    tests = {"turn": {"action": "Zen • turn in place — motion test", "label": "Turn in place", "frames": 72, "motion": {"ok": True}},
             "talk": {"action": "Zen • talk — motion test", "label": "Talk", "frames": 177, "motion": {"ok": True}}}
    apply_event(ev(job, 1, "proposal", summary="Motion tests", items=[{"path": "style/base/adult.blend", "old": old, "new": new,
                                                                      "checks": {"motion_tests": tests}}]))
    mo = next(x for x in reversed(spawned) if x["fn"] == "change_motion")
    assert mo["tests"] == {"turn": "Zen • turn in place — motion test", "talk": "Zen • talk — motion test"}
    mjob = Job.objects.filter(type="change.motion").latest("created")
    videos = {"turn": store.put_bytes(b"turn mp4"), "talk": store.put_bytes(b"talk mp4")}
    apply_event(ev(mjob, 1, "done", before=store.put_bytes(b"b"), after=store.put_bytes(b"a"), tests=videos))
    item = c.get("/api/projects/poc/changesets/?target=style/base/adult").json()[0]["items"][0]
    assert item["motion_tests"] == videos and item["checks"]["motion_tests"]["talk"]["frames"] == 177
    assert item["motion_state"] == "ready"


def test_an_ordinary_change_is_filmed_without_tests(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3})
    fix = Job.objects.get(pk=c.post(f"/api/projects/poc/reviews/{rid}/fix/", {"issues": [0]}, format="json").json()["id"])
    p.refresh_from_db()
    apply_event(ev(fix, 1, "proposal", summary="x", items=[{"path": "style/base/adult.blend", "old": files_at(p)["style/base/adult.blend"],
                                                            "new": store.put_bytes(b"v2")}]))
    assert "tests" not in next(x for x in reversed(spawned) if x["fn"] == "change_motion")


def test_the_motion_tests_go_to_the_reviewer_and_are_served(setup, spawned, store):
    """Review renders of a file with turn and talk tests: their stills go to the AI reviewer next to the walk's, and
    their videos are served to the Review page."""
    c, p, _ = setup
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json")
    job = Job.objects.get(type="review.render")
    stills = {k: [store.put_bytes(f"{k}.png".encode())] for k in ("turntable", "walk", "talk", "test_turn", "test_talk")}
    videos = {k: store.put_bytes(f"{k}.mp4".encode()) for k in ("walk", "test_turn", "test_talk")}
    tests = {"turn": {"action": "Zen • turn in place — motion test", "label": "Turn in place", "about": "a turn", "frames": 72,
                      "motion": {"ok": True, "issues": [], "hands_in_body": []}}}
    apply_event(ev(job, 1, "done", report={"rendered": ["walk", "test_turn", "test_talk"], "tests": {"turn": {}}},
                   videos=videos, stills=stills, expressions={}, talk_line="x", tests=tests))
    ai_call = spawned[-1]
    assert ai_call["fn"] == "review_ai"
    assert ai_call["images"]["test_turn"] == stills["test_turn"] and ai_call["images"]["test_talk"] == stills["test_talk"]
    assert ai_call["images"]["walk"] == stills["walk"]
    row = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["reviews"][0]
    assert row["renders"]["tests"]["turn"]["label"] == "Turn in place"
    assert c.get(f"/api/projects/poc/blob/{videos['test_turn']}/").status_code == 302


def test_the_reviewer_gets_the_motion_check_of_the_walk_and_each_test(setup, spawned, store):
    """The review renders' motion check (the walk and each motion test) and the frame of each still go to the AI
    reviewer, which reads them as text next to the stills, so its issues can name the frame."""
    from dolly_core.motioncheck import as_text
    c, p, _ = setup
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json")
    job = Job.objects.get(type="review.render")
    stills = {k: [store.put_bytes(f"{k}.png".encode())] for k in ("turntable", "walk", "talk", "test_turn")}
    pop = {"kind": "joint_pop", "joint": "L knee", "frame": 26, "value": 40.0, "unit": "deg", "severity": "medium",
           "text": "left knee pops at frame 26 (the angle jumps +12° then -11°)"}
    walk = {"frames": [1, 120], "issues": [pop], "issue_count": 1, "ok": False, "summary": "1 joint pop: left knee pops at frame 26."}
    turn = {"frames": [1, 72], "issues": [], "issue_count": 0, "ok": True, "summary": "No foot slide, pops or flipped knees.",
            "hands_in_body": []}
    tests = {"turn": {"action": "Zen • turn in place — motion test", "label": "Turn in place", "about": "a turn", "frames": 72,
                      "motion": turn},
             "talk": {"action": "Zen • talk — motion test", "label": "Talk", "about": "a line", "frames": 96,
                      "motion": {"skipped": "no rig"}}}
    apply_event(ev(job, 1, "done", report={"rendered": ["walk", "test_turn"], "tests": {"turn": {}, "talk": {}}},
                   videos={}, stills=stills, still_frames={"walk": [26]}, expressions={}, talk_line="x", tests=tests,
                   motion=walk))
    ai_call = spawned[-1]
    assert ai_call["fn"] == "review_ai" and ai_call["frames"] == {"walk": [26]}
    assert ai_call["motion"] == {"walk": walk, "test_turn": turn, "test_talk": {"skipped": "no rig"}}
    seen = as_text(ai_call["motion"]["walk"], "The walk")                 # what the reviewer reads
    assert "The walk, frames 1–120" in seen and "- [medium] left knee pops at frame 26" in seen
    assert "hands: clear" in as_text(ai_call["motion"]["test_turn"], "The turn in place test")


def test_a_characters_own_references_come_first():
    from production.review import refs_listed
    files = {"style/refs/look.png": "s1", "characters/mira/refs/face.jpg": "m1", "characters/mira/refs/notes.txt": "x",
             "characters/viktor/refs/v.png": "v1", "style/refs/b.webp": "w"}
    assert refs_listed(files, "characters/mira") == [
        {"path": "characters/mira/refs/face.jpg", "hash": "m1", "name": "face.jpg", "own": True},
        {"path": "style/refs/look.png", "hash": "s1", "name": "look.png", "own": False}]
    assert [r["hash"] for r in refs_listed(files, "style/base/male")] == ["s1"]


def _rounds_run(c, p, store, rid, n_rounds, tag=""):
    """A finished fix-round run on the base with ``n_rounds`` rounds, each a pending change made from the current file."""
    assert c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["motion"], "rounds": n_rounds}, format="json").status_code == 201
    job = Job.objects.filter(type="character.rounds").latest("created")
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    for n in range(1, n_rounds + 1):
        rv = {"verdict": "close", "summary": f"Round {n}.", "scores": {"motion": 3 + n}, "issues": [], "strengths": []}
        apply_event(ev(job, n, "proposal", summary=f"Round {n}", items=[{"path": "style/base/adult.blend", "old": old,
                       "new": store.put_bytes(f"BLENDER {tag} round {n}".encode()), "summary": f"Round {n}: knees"}],
                       round={"n": n, "fixes": [], "renders": {}, "review": rv}))
    apply_event(ev(job, n_rounds + 1, "done", rounds=[{"round": n} for n in range(1, n_rounds + 1)], stopped="rounds"))
    return job


def test_fix_rounds_decided_from_their_rows(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3})
    job = _rounds_run(c, p, store, rid, 3)
    run = lambda: c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["rounds"][0]
    rows = run()["rounds"]
    assert [x["state"] for x in rows] == ["pending"] * 3 and not any(x["stale"] for x in rows)
    assert {x["path"] for x in rows} == {"style/base/adult.blend"}
    # reject round 1 from its row, then approve round 3: the base model becomes round 3, round 2 conflicts at once
    assert c.post(f"/api/changeset-items/{rows[0]['item']}/reject/").status_code == 200
    assert c.post(f"/api/changeset-items/{rows[2]['item']}/approve/").status_code == 200
    p.refresh_from_db()
    assert store.get_bytes(files_at(p)["style/base/adult.blend"]) == b"BLENDER  round 3"
    assert [x["state"] for x in run()["rounds"]] == ["rejected", "conflict", "approved"]
    job.refresh_from_db()
    assert job.status == "done" and job.changeset.status == "closed"         # nothing left to decide on the run
    # refused once another round is approved: approving round 2 now changes nothing
    c.post(f"/api/changeset-items/{rows[1]['item']}/approve/")
    p.refresh_from_db()
    assert store.get_bytes(files_at(p)["style/base/adult.blend"]) == b"BLENDER  round 3"


def test_fix_round_made_from_an_older_file_says_so(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3})
    _rounds_run(c, p, store, rid, 1, tag="b")
    run = lambda: c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["rounds"][0]
    # the file changed since (a new upload): its pending round says so, and approving it conflicts
    assert not run()["rounds"][0]["stale"]
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER by hand")})
    row = run()["rounds"][0]
    assert row["state"] == "pending" and row["stale"]
    c.post(f"/api/changeset-items/{row['item']}/approve/")
    assert run()["rounds"][0]["state"] == "conflict"


def test_what_changed_shows_a_fix_round_run_in_brief(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3, "feet_contact": 4})
    job = _rounds_run(c, p, store, rid, 3)                       # focus motion: rounds score 4, 5, 6
    work = lambda: {w["id"]: w for w in c.get("/api/projects/poc/activity/?hours=24").json()["work"]}
    w = work()[job.id]
    assert w["label"] == "Fix rounds" and w["waiting"]
    b = w["rounds"]
    assert b["rounds"] == 3 and b["focus"] == ["motion"] and b["stopped"] == "rounds" and b["pending"] == 3
    assert b["start_score"] == 3 and b["best"]["round"] == 3 and b["best"]["score"] == 6 and b["best"]["state"] == "pending"
    assert b["review"] == rid and b["target"] == "style/base/adult" and b["motion"] == []      # no round filmed motion here
    rows = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["rounds"][0]["rounds"]
    c.post(f"/api/changeset-items/{rows[1]['item']}/approve/")
    b = work()[job.id]["rounds"]
    assert b["pending"] == 0 and b["best"]["state"] == "conflict"     # round 2 was approved, so the best one conflicts


def test_a_fix_round_run_with_no_measured_rounds_or_failed(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3})
    # stopped before any round was reviewed
    assert c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["motion"], "rounds": 2}, format="json").status_code == 201
    none = Job.objects.filter(type="character.rounds").latest("created")
    apply_event(ev(none, 1, "done", rounds=[], stopped="cap", stopped_text="the GPU cap was reached"))
    # failed after its first round
    failed = _rounds_run_failing(c, p, store, rid)
    work = {w["id"]: w for w in c.get("/api/projects/poc/activity/?hours=24").json()["work"]}
    b = work[none.id]["rounds"]
    assert b["rounds"] == 0 and b["best"] is None and b["start_score"] == 3 and b["stopped_text"] == "the GPU cap was reached"
    w = work[failed.id]
    assert w["status"] == "failed" and w["error"] == "the agent crashed"
    assert w["rounds"]["rounds"] == 1 and w["rounds"]["best"]["round"] == 1 and w["rounds"]["best"]["score"] == 5
    assert "rounds" not in next(x for x in work.values() if x["type"] == "review.ai")        # only fix-round runs


def _rounds_run_failing(c, p, store, rid):
    assert c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["motion"], "rounds": 3}, format="json").status_code == 201
    job = Job.objects.filter(type="character.rounds").latest("created")
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    rv = {"verdict": "close", "summary": "Round 1.", "scores": {"motion": 5}, "issues": [], "strengths": []}
    apply_event(ev(job, 1, "proposal", summary="Round 1", items=[{"path": "style/base/adult.blend", "old": old,
                   "new": store.put_bytes(b"BLENDER failing round 1"), "summary": "Round 1"}],
                   round={"n": 1, "fixes": [], "renders": {}, "review": rv}))
    apply_event(ev(job, 2, "failed", error="the agent crashed"))
    return job


def test_a_finished_fix_round_run_waits_for_you_as_one_decision(setup, spawned, store, monkeypatch):
    c, p, _ = setup
    monkeypatch.setattr("production.waiting.store_from_env", lambda: store)
    rid = _reviewed_base(c, store, spawned, {"motion": 3})
    # still running: not yet a decision
    assert c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["motion"], "rounds": 3}, format="json").status_code == 201
    job = Job.objects.filter(type="character.rounds").latest("created")
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    for n, score in ((1, 5), (2, 7), (3, 6)):
        rv = {"verdict": "close", "summary": f"Round {n}.", "scores": {"motion": score}, "issues": [], "strengths": []}
        apply_event(ev(job, n, "proposal", summary=f"Round {n}", items=[{"path": "style/base/adult.blend", "old": old,
                       "new": store.put_bytes(f"BLENDER w round {n}".encode()), "summary": f"Round {n}"}],
                       round={"n": n, "fixes": [], "renders": {}, "review": rv}))
    rows = lambda: c.get("/api/projects/poc/waiting/").json()["rows"]
    assert not any(r["kind"] == "rounds" for r in rows())
    apply_event(ev(job, 4, "done", rounds=[{"round": n} for n in (1, 2, 3)], stopped="no_improvement",
                   stopped_text="the focus scores stopped improving"))
    got = rows()
    assert not any(r["kind"] == "changes" for r in got)                   # not one row per round under Changes
    (row,) = [r for r in got if r["kind"] == "rounds"]
    assert row["target"] == "style/base/adult" and row["count"] == 1
    assert row["text"] == "Fix rounds on Adult (base model): 3 rounds to decide"
    assert row["what"] == "Stopped: the focus scores stopped improving · best round 2: focus 7.0 (from 3.0)"
    best = Review.objects.get(pk=row["review"])
    assert best.ai["scores"]["motion"] == 7
    a = row["approve"]
    assert a["label"] == "Approve round 2" and a["path"] == f"/changeset-items/{best.item_id}/approve/" and a["method"] == "POST"
    assert "style/base/adult.blend becomes round 2's version" in a["writes"] and "other rounds conflict" in a["writes"]
    # approve it from the row: the base model becomes round 2, the other rounds conflict, nothing waits
    assert c.post(f"/api{a['path']}").status_code == 200
    p.refresh_from_db()
    assert store.get_bytes(files_at(p)["style/base/adult.blend"]) == b"BLENDER w round 2"
    assert sorted(job.changeset.items.values_list("state", flat=True)) == ["approved", "conflict", "conflict"]
    assert not any(r["kind"] in ("rounds", "changes") for r in rows())


def test_a_fix_round_run_made_from_an_older_file_is_decided_on_the_review_page(setup, spawned, store, monkeypatch):
    c, p, _ = setup
    monkeypatch.setattr("production.waiting.store_from_env", lambda: store)
    rid = _reviewed_base(c, store, spawned, {"motion": 3})
    _rounds_run(c, p, store, rid, 2, tag="old")
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER by hand v2")})
    (row,) = [r for r in c.get("/api/projects/poc/waiting/").json()["rows"] if r["kind"] == "rounds"]
    assert "approve" not in row and row["what"].endswith("the file has changed since: decide on the Review page")


def test_how_long_each_issue_has_been_there(setup, spawned, store):
    """Each issue's age: since which review it has been found, and in how many reviews in a row, following the chain
    of previous reviews; an issue that was fixed and comes back starts again."""
    c, p, _ = setup
    knee = {"aspect": "motion", "severity": "high", "where": "walk", "what": "knees stay bent", "fix": "x"}
    foot = {"aspect": "feet_contact", "severity": "medium", "where": "walk 40%", "what": "left foot slides at heel strike", "fix": "x"}
    eyes = {"aspect": "eyes", "severity": "low", "where": "talk", "what": "eyes don't follow the head turn", "fix": "x"}

    def version(body, issues):
        c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", body)})
        rid = c.post("/api/projects/poc/reviews/", {"target": "style/base/adult"}, format="json").json()["reviews"][0]["id"]
        apply_event(ev(Job.objects.filter(type="review.render").latest("created"), 1, "done", stills={"turntable": [store.put_bytes(body)]}, expressions={}))
        apply_event(ev(Job.objects.filter(type="review.ai").latest("created"), 1, "done", verdict="not_yet", summary="",
                       scores={"motion": 3}, strengths=[], issues=issues))
        return rid

    r1 = version(b"BLENDER v1", [knee, foot])
    r2 = version(b"BLENDER v2", [dict(knee, what="the knees stay bent in the stride"), eyes])     # the foot fixed
    r3 = version(b"BLENDER v3", [eyes, dict(knee, what="knees still bent"), foot])               # the foot is back
    rows = {r["id"]: r for r in c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["reviews"]}
    created = {i: Review.objects.get(pk=i).created.isoformat().replace("+00:00", "Z") for i in (r1, r2, r3)}
    age = lambda rid: [(a["review"], a["versions"]) for a in rows[rid]["issue_age"]]
    assert age(r1) == [(r1, 1), (r1, 1)]
    assert age(r2) == [(r1, 2), (r2, 1)]
    assert age(r3) == [(r2, 2), (r1, 3), (r3, 1)]                    # the knee: three reviews in a row
    assert rows[r3]["issue_age"][1]["since"].startswith(created[r1][:19])


def test_fix_rounds_stopped_by_modals_spend_limit_keep_their_rounds(setup, spawned, store):
    from dolly_core.rounds import STOP_TEXT
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3, "feet_contact": 4, "face": 6})
    assert c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["motion"], "rounds": 3}, format="json").status_code == 201
    job = Job.objects.get(type="character.rounds")
    p.refresh_from_db()
    old, new = files_at(p)["style/base/adult.blend"], store.put_bytes(b"BLENDER base round 1")
    rv = {"verdict": "close", "summary": "Better.", "scores": {"motion": 5}, "issues": [], "strengths": []}
    apply_event(ev(job, 1, "proposal", summary="Round 1: straighter knees", message="Round 1 of 3: ready for review",
                   items=[{"path": "style/base/adult.blend", "old": old, "new": new, "summary": "Round 1: straighter knees"}],
                   round={"n": 1, "fixes": [], "focus_score": 5, "renders": {"stills": {}}, "review": rv}))
    apply_event(ev(job, 2, "heartbeat", message="Stopped: Modal's spend limit is reached (round 2 wasn't reviewed; round 1 kept for approval)"))
    apply_event(ev(job, 3, "done", rounds=[{"round": 1}], stopped="spend_limit", stopped_text=STOP_TEXT["spend_limit"],
                   cut_round=2, gpu_seconds=300, cost_usd=1.0))
    job.refresh_from_db()
    assert job.status == "waiting_approval"                       # not failed: its round waits for you
    rd = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["rounds"][0]
    assert rd["stopped"] == "spend_limit" and rd["stopped_text"] == "Modal's spend limit is reached"
    assert len(rd["rounds"]) == 1 and rd["rounds"][0]["state"] == "pending"
    assert rd["message"].startswith("Stopped: Modal's spend limit is reached")


def test_a_campaign_ends_at_modals_spend_limit():
    from production.campaign import CONTINUE_ON
    assert "spend_limit" not in CONTINUE_ON                       # the next run would be refused too
