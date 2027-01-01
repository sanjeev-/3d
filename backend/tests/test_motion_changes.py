"""The motion check across versions: in What changed and on Style's base-model cards (production.motion_changes)."""
import datetime as dt

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from jobs.models import Job
from production.models import Review
from production.motion_changes import motion_changes

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)
from .test_scenes import ev
from jobs.services import apply_event


def issue(kind, joint, frame, text=None):
    return {"kind": kind, "joint": joint, "frame": frame, "value": 1, "unit": "mm", "severity": "high",
            "text": text or f"{joint} {kind} at frame {frame}"}


def check(*issues, skipped=None):
    if skipped:
        return {"skipped": skipped}
    return {"frames": [1, 96], "ok": not issues, "issues": list(issues), "issue_count": len(issues), "feet": {}, "joints": {}}


def test_matching_is_the_twin_of_motion_ts():
    # the same case as frontend/tests/motion.test.ts "motionChanges": nearest in frames, one for one, by kind and joint
    before = check(issue("foot_slide", "L ankle", 40), issue("foot_slide", "L ankle", 80), issue("joint_pop", "R knee", 12))
    after = check(issue("foot_slide", "L ankle", 78), issue("ik_flip", "L knee", 50), issue("foot_slide", "L ankle", 79))
    ch = motion_changes(before, after)
    assert ch["status"] == ["still", "new", "still"]
    assert [x["frame"] for x in ch["fixed"]] == [12] and ch["counts"] == {"fixed": 1, "still": 2, "new": 1}
    assert motion_changes(None, after) is None and motion_changes(before, check(skipped="no rig")) is None
    assert motion_changes(check(), check())["counts"] == {"fixed": 0, "still": 0, "new": 0}


def _review(c, store, motion, tests=None, verdict="close", target="style/base/adult"):
    """Request a review of the current version and bring back its renders (with ``motion``) and AI verdict."""
    rid = c.post("/api/projects/poc/reviews/", {"target": target}, format="json").json()["reviews"][0]["id"]
    job = Job.objects.filter(type="review.render").latest("created")
    data = {"stills": {"turntable": [store.put_bytes(b"t")]}, "expressions": {}}
    if motion is not None:
        data["motion"] = motion
    if tests:
        data["tests"] = tests
    apply_event(ev(job, 1, "done", **data))
    Job.objects.filter(pk=job.pk).update(finished=timezone.now())
    ai = Job.objects.filter(type="review.ai").latest("created")
    apply_event(ev(ai, 1, "done", verdict=verdict, summary="", scores={"motion": 5}, strengths=[], issues=[]))
    return rid


def test_what_changed_and_style_card(setup, spawned, store):
    c, p, _ = setup
    up = lambda body: c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", body)})
    card = lambda: c.get("/api/projects/poc/style/").json()["base_models"][0]["review"]["walk_motion"]
    up(b"BLENDER v1")
    _review(c, store, None)                                         # measured nothing: not listed, no card line
    assert c.get("/api/projects/poc/activity/").json()["reviews"] == [] and card() is None

    first = _review(c, store, check(issue("foot_slide", "L ankle", 40, "left foot slides 14 mm"), issue("joint_pop", "R knee", 12)))
    rows = c.get("/api/projects/poc/activity/").json()["reviews"]   # none before: issues, nothing to compare with
    assert [r["review"] for r in rows] == [first]
    walk = rows[0]["motion"][0]
    assert walk["key"] == "walk" and walk["issues"] == 2 and walk["against"] is None and walk["counts"] is None
    assert rows[0]["name"] == "Adult (base model)" and rows[0]["verdict"] == "close"
    assert card()["issues"] == 2 and card()["counts"] is None

    up(b"BLENDER v2")                                               # fewer: the pop fixed, the slide still there
    fewer = _review(c, store, check(issue("foot_slide", "L ankle", 42)),
                    tests={"turn": {"label": "Turn in place", "motion": check(skipped="no rig")}})
    rows = c.get("/api/projects/poc/activity/").json()["reviews"]
    assert [r["review"] for r in rows] == [fewer, first]
    walk, turn = rows[0]["motion"]
    assert walk["against"] == first and walk["counts"] == {"fixed": 1, "still": 1, "new": 0} and walk["fixed"] == ["R knee joint_pop at frame 12"]
    assert turn["key"] == "test_turn" and turn["label"] == "Turn in place test" and turn["skipped"] == "no rig" and turn["counts"] is None
    w = card()
    assert w["review"] == fewer and w["issues"] == 1 and w["counts"]["fixed"] == 1

    up(b"BLENDER v3")                                               # more: two new
    more = _review(c, store, check(issue("foot_slide", "L ankle", 41), issue("ik_flip", "L knee", 50, "left knee flips"),
                                   issue("hand_in_body", "L wrist", 60)))
    walk = c.get("/api/projects/poc/activity/").json()["reviews"][0]["motion"][0]
    assert walk["against"] == fewer and walk["counts"] == {"fixed": 0, "still": 1, "new": 2} and walk["new"][0] == "left knee flips"
    assert card()["review"] == more and card()["counts"]["new"] == 2

    up(b"BLENDER v4")                                               # skipped: measured nothing to compare
    _review(c, store, check(skipped="the walk has no keys"))
    walk = c.get("/api/projects/poc/activity/").json()["reviews"][0]["motion"][0]
    assert walk["skipped"] and walk["issues"] == 0 and walk["counts"] is None
    assert card()["skipped"] and card()["counts"] is None

    old = timezone.now() - dt.timedelta(days=3)                     # out of the window: only in the week's
    Job.objects.filter(type="review.render").update(finished=old)
    assert c.get("/api/projects/poc/activity/").json()["counts"]["reviews"] == 0
    assert c.get("/api/projects/poc/activity/?hours=168").json()["counts"]["reviews"] == 4
    assert Review.objects.count() == 5


def test_characters_list_shows_each_review(setup, spawned, store):
    """Each character card with a .blend: its latest verdict, whether the current version is reviewed and its look
    approved, and its walk's motion issues; the list's queries don't grow with the number of characters."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from projects.revisions import commit, files_at
    c, p, _ = setup

    def put(files):
        p.refresh_from_db()
        commit(p, dict(files_at(p), **{k: store.put_bytes(v) for k, v in files.items()}), "t", "t", p.head_revision, store=store)

    def cards():
        with CaptureQueriesContext(connection) as q:
            items = c.get("/api/projects/poc/characters/").json()["items"]
        return {i["slug"]: i.get("review") for i in items}, len(q)

    put({"characters/mira/mira.blend": b"mira v1"})                  # Mira: a .blend, never reviewed
    put({"characters/notes/character.json": b'{"name": "Notes"}'})  # no .blend: no review status at all
    rid = _review(c, store, check(issue("foot_slide", "L ankle", 40, "left foot slides 14 mm")), target="characters/viktor")
    assert c.post(f"/api/projects/poc/reviews/{rid}/approve/").status_code == 200
    got, n2 = cards()
    v = got["viktor"]
    assert v["latest_verdict"] == "close" and v["reviewed_current"] and v["approved_current"] and v["reviews"] == 1
    assert v["current_review"] == rid and v["walk_motion"]["issues"] == 1 and v["walk_motion"]["review"] == rid
    assert got["mira"]["reviews"] == 0 and not got["mira"]["reviewed_current"] and got["mira"]["walk_motion"] is None
    assert got["notes"] is None

    put({"characters/viktor/viktor.blend": b"viktor v2"})            # a new version: not reviewed, nor approved
    v = cards()[0]["viktor"]
    assert v["latest_verdict"] == "close" and not v["reviewed_current"] and not v["approved_current"]
    assert v["current_review"] is None and v["walk_motion"] is None

    _review(c, store, check(), target="characters/mira")                # one query for the list: more reviewed
    put({**{f"characters/x{i}/x{i}.blend": b"x" for i in range(4)}})  # characters cost no more queries
    for i in range(4):
        _review(c, store, check(issue("joint_pop", "R knee", 12)), target=f"characters/x{i}")
    got, n6 = cards()
    assert got["mira"]["walk_motion"]["issues"] == 0 and got["x3"]["walk_motion"]["issues"] == 1
    assert n6 == n2


def test_review_history_carries_the_motion_check(setup, spawned, store):
    c, p, _ = setup
    up = lambda body: c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", body)})
    up(b"BLENDER v1")
    walk = dict(check(issue("foot_slide", "L ankle", 40), issue("joint_pop", "R knee", 12)),
                feet={"L": {"max_slide_mm": 31.2}, "R": {"max_slide_mm": 4}})
    _review(c, store, walk, tests={"turn": {"label": "Turn in place", "motion": check(issue("ik_flip", "L knee", 9))}})
    up(b"BLENDER v2")
    _review(c, store, dict(check(issue("foot_slide", "L ankle", 41)), feet={"L": {"max_slide_mm": 14}}),
            tests={"turn": {"label": "Turn in place", "motion": check(skipped="no rig")}})
    up(b"BLENDER v3")
    _review(c, store, None)                                         # nothing measured
    h = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["history"]
    assert [x["motion"] for x in h] == [
        {"walk": {"label": "Walk", "issues": 2, "slide_mm": 31.2}, "test_turn": {"label": "Turn in place test", "issues": 1, "slide_mm": None}},
        {"walk": {"label": "Walk", "issues": 1, "slide_mm": 14.0}},            # the skipped turn is left out
        {}]


def test_fix_rounds_show_the_motion_check_round_by_round(setup, spawned, store):
    """Each fix round's walk and tests against the round before it (round 1 against the run's starting review), and
    the run in brief: the walk's issues where it started and in the last round that measured it."""
    from projects.revisions import files_at
    c, p, _ = setup
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER v1")})
    walk0 = check(issue("foot_slide", "L ankle", 40), issue("joint_pop", "R knee", 12), issue("ik_flip", "L knee", 70))
    rid = _review(c, store, walk0, tests={"turn": {"label": "Turn in place", "motion": check(skipped="no rig")}})
    Review.objects.filter(pk=rid).update(ai={"verdict": "not_yet", "summary": "", "scores": {"motion": 3}, "strengths": [],
                                             "issues": [{"aspect": "motion", "severity": "high", "where": "walk", "what": "slides", "fix": "x"}]})
    assert c.post(f"/api/projects/poc/reviews/{rid}/rounds/", {"focus": ["motion"], "rounds": 4}, format="json").status_code == 201
    job = Job.objects.get(type="character.rounds")
    assert c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["rounds"][0]["motion"] == []   # no rounds yet
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    renders = [
        {"motion": check(issue("foot_slide", "L ankle", 42)),                                        # fewer: 2 fixed, 1 still
         "tests": {"turn": {"label": "Turn in place", "motion": check(issue("joint_pop", "L knee", 30))}}},
        {"motion": check(skipped="no rig"),                                                           # skipped
         "tests": {"turn": {"label": "Turn in place", "motion": check(issue("joint_pop", "L knee", 31), issue("ik_flip", "R knee", 5))}}},
        {},                                                                                           # none measured
    ]
    for n, rd in enumerate(renders, 1):
        rv = {"verdict": "close", "summary": "", "scores": {"motion": 4 + n}, "issues": [], "strengths": []}
        apply_event(ev(job, n, "proposal", summary=f"Round {n}", items=[{"path": "style/base/adult.blend", "old": old,
                                                                         "new": store.put_bytes(f"v{n}".encode())}],
                       round={"n": n, "fixes": [], "renders": rd, "review": rv}))
    run = c.get("/api/projects/poc/reviews/?target=style/base/adult").json()["rounds"][0]
    r1, r2, r3 = [{x["key"]: x for x in r["motion"]} for r in run["rounds"]]
    assert list(r1) == ["walk", "test_turn"] and r1["walk"]["issues"] == 1 and r1["walk"]["against"] == rid
    assert r1["walk"]["counts"] == {"fixed": 2, "still": 1, "new": 0} and r1["walk"]["fixed"] == ["R knee joint_pop at frame 12", "L knee ik_flip at frame 70"]
    assert r1["test_turn"]["counts"] is None and r1["test_turn"]["issues"] == 1          # the start didn't measure the turn
    assert r2["walk"]["skipped"] == "no rig" and r2["walk"]["counts"] is None
    assert r2["test_turn"]["counts"] == {"fixed": 0, "still": 1, "new": 1} and r2["test_turn"]["new"] == ["R knee ik_flip at frame 5"]
    assert r2["test_turn"]["against"] == run["rounds"][0]["review"]
    assert r3 == {}
    assert run["motion"] == [{"key": "walk", "label": "Walk", "before": 3, "after": 1, "round": 1},
                             {"key": "test_turn", "label": "Turn in place test", "before": None, "after": 2, "round": 2}]


def test_characters_list_counts_each_cards_stubborn_issues(setup, spawned, store):
    """Each character card says how many of its current review's issues have been there three reviews in a row or
    more, and since when, from the same queries whatever the list's length."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from projects.revisions import commit, files_at
    c, p, _ = setup
    knee = {"aspect": "motion", "severity": "high", "where": "walk", "what": "knees stay bent", "fix": "x"}
    foot = {"aspect": "feet_contact", "severity": "medium", "where": "walk 40%", "what": "left foot slides at heel strike", "fix": "x"}
    eyes = {"aspect": "eyes", "severity": "low", "where": "talk", "what": "eyes don't follow the head turn", "fix": "x"}

    def version(who, body, issues):
        p.refresh_from_db()
        commit(p, dict(files_at(p), **{f"characters/{who}/{who}.blend": store.put_bytes(body)}), "t", "t", p.head_revision, store=store)
        rid = c.post("/api/projects/poc/reviews/", {"target": f"characters/{who}"}, format="json").json()["reviews"][0]["id"]
        apply_event(ev(Job.objects.filter(type="review.render").latest("created"), 1, "done", stills={"turntable": [store.put_bytes(body)]}, expressions={}))
        apply_event(ev(Job.objects.filter(type="review.ai").latest("created"), 1, "done", verdict="not_yet", summary="",
                       scores={"motion": 3}, strengths=[], issues=issues))
        return rid

    def cards():
        with CaptureQueriesContext(connection) as q:
            items = c.get("/api/projects/poc/characters/").json()["items"]
        return {i["slug"]: (i.get("review") or {}).get("stubborn") for i in items}, len(q)

    r1 = version("viktor", b"v1", [knee, foot])
    version("viktor", b"v2", [dict(knee, what="the knees stay bent in the stride"), foot])
    assert cards()[0]["viktor"] is None                                # two reviews in a row: not yet stubborn
    r3 = version("viktor", b"v3", [eyes, dict(knee, what="knees still bent"), foot])
    got, n1 = cards()
    s = got["viktor"]
    assert s["count"] == 2 and s["versions"] == 3 and s["review"] == r3   # the knee and the foot, three reviews each
    assert s["since"].startswith(Review.objects.get(pk=r1).created.isoformat().replace("+00:00", "Z")[:19])
    # a new version not reviewed yet: the card shows the last review's
    p.refresh_from_db()
    commit(p, dict(files_at(p), **{"characters/viktor/viktor.blend": store.put_bytes(b"v4")}), "t", "t", p.head_revision, store=store)
    assert cards()[0]["viktor"]["review"] == r3
    # more characters with their own chains cost no more queries
    for who in ("mira", "otto"):
        for i in range(3):
            version(who, f"{who} {i}".encode(), [knee])
    got, n2 = cards()
    assert got["mira"]["count"] == 1 and got["otto"]["versions"] == 3 and n2 == n1
