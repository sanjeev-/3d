"""Approved and Latest versions: the refresh proposes upgrades a base model doesn't have, each arrives reviewed, and
approving the Latest makes it the Approved version (and its look)."""
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile

from dolly_core.upgrades import UPGRADES
from jobs.models import Job
from jobs.services import apply_event
from production.models import Review
from projects.revisions import files_at

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)
from .test_review import _reviewed_base
from .test_scenes import ev

UP = UPGRADES[0]


def _latest_from_refresh(c, p, store, spawned):
    r = c.post("/api/projects/poc/latest/refresh/", {}, format="json").json()["results"]
    row = next(x for x in r if x["target"] == "style/base/adult")
    assert row["started"] and row["version"] == UP.version
    job = Job.objects.get(pk=row["job"])
    assert job.type == UP.job_type and job.params["upgrade"] == UP.id
    p.refresh_from_db()
    old, new = files_at(p)["style/base/adult.blend"], store.put_bytes(b"BLENDER base v1 + tests")
    apply_event(ev(job, 1, "proposal", summary="Motion tests", items=[{"path": "style/base/adult.blend", "old": old, "new": new,
                                                                      "summary": UP.title}]))
    return job, old, new


def test_refresh_proposes_a_reviewed_latest_version_once(setup, spawned, store):
    c, p, _ = setup
    rid = _reviewed_base(c, store, spawned, {"motion": 3})
    v = c.get("/api/projects/poc/latest/?target=style/base/adult").json()
    assert v["latest"] is None and v["approved"]["review"]["id"] == rid and not v["approved"]["look_approved"]
    job, old, new = _latest_from_refresh(c, p, store, spawned)
    # the Latest version is reviewed before you look, compared with the Approved version's review
    call = next(x for x in reversed(spawned) if x["fn"] == "review_render")
    assert call["inputs"]["style/base/adult.blend"] == new
    auto = Review.objects.get(item__isnull=False)
    assert auto.fix_of_id == rid and auto.blend_hash == new
    v = c.get("/api/projects/poc/latest/?target=style/base/adult").json()
    assert v["approved"]["blend_hash"] == old and v["latest"]["blend_hash"] == new and v["pending"] == 1
    assert v["latest"]["upgrade"] == UP.id and v["latest"]["review"]["id"] == auto.id and not v["latest"]["review"]["done"]
    # the same upgrade version isn't proposed again
    again = c.post("/api/projects/poc/latest/refresh/", {}, format="json").json()["results"]
    assert next(x for x in again if x["target"] == "style/base/adult")["reason"] == "already proposed"


def test_approving_the_latest_makes_it_the_approved_version_and_look(setup, spawned, store):
    c, p, _ = setup
    _reviewed_base(c, store, spawned, {"motion": 3})
    job, old, new = _latest_from_refresh(c, p, store, spawned)
    rj = Job.objects.filter(type="review.render").latest("created")
    apply_event(ev(rj, 1, "done", stills={"turntable": [store.put_bytes(b"t2")]}, expressions={}))
    aj = Job.objects.filter(type="review.ai").latest("created")
    apply_event(ev(aj, 1, "done", verdict="close", summary="Better.", scores={"motion": 6}, strengths=[], issues=[]))
    item = c.get("/api/projects/poc/latest/?target=style/base/adult").json()["latest"]["item"]
    r = c.post("/api/projects/poc/latest/approve/", {"target": "style/base/adult", "item": item}, format="json")
    assert r.status_code == 200, r.json()
    v = r.json()
    assert v["state"] == "approved" and v["latest"] is None
    assert v["approved"]["blend_hash"] == new and v["approved"]["look_approved"] and v["approved"]["review"]["verdict"] == "close"


def test_a_rejected_latest_isnt_proposed_again_and_a_failed_one_is(setup, spawned, store):
    c, p, _ = setup
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    job, _, _ = _latest_from_refresh(c, p, store, spawned)
    item = c.get("/api/projects/poc/latest/?target=style/base/adult").json()["latest"]["item"]
    assert c.post(f"/api/changeset-items/{item}/reject/", {}, format="json").status_code == 200
    rows = c.post("/api/projects/poc/latest/refresh/", {}, format="json").json()["results"]
    assert next(x for x in rows if x["target"] == "style/base/adult")["reason"] == "already proposed"
    Job.objects.filter(pk=job.pk).update(status=Job.Status.FAILED)
    rows = c.post("/api/projects/poc/latest/refresh/", {}, format="json").json()["results"]
    assert next(x for x in rows if x["target"] == "style/base/adult")["started"]


def test_refresh_command_reports_each_base(setup, spawned, store, capsys):
    c, p, _ = setup
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    call_command("refresh_versions", project="poc")
    assert f"style/base/adult  {UP.id} {UP.version}: started" in capsys.readouterr().out
    call_command("refresh_versions", project="poc")
    assert "skipped (already proposed)" in capsys.readouterr().out


def test_upgrade_versions_follow_their_code():
    assert len(UP.version) == 12 and UP.version == UPGRADES[0].version


def test_upgrades_are_proposed_one_at_a_time_each_on_the_last(setup, spawned, store):
    c, p, _ = setup
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    nxt = UPGRADES[1]
    assert nxt.job_type == "character.contact_ease" and nxt.id == "contact_ease"
    rows = c.post("/api/projects/poc/latest/refresh/", {}, format="json").json()["results"]
    first, second = (next(x for x in rows if x["upgrade"] == u.id) for u in (UP, nxt))
    assert first["started"] and not second["started"] and second["reason"] == "another upgrade is waiting for approval"
    job = Job.objects.get(pk=first["job"])
    p.refresh_from_db()
    old, new = files_at(p)["style/base/adult.blend"], store.put_bytes(b"BLENDER base v1 + tests")
    apply_event(ev(job, 1, "proposal", summary="Motion tests", items=[{"path": "style/base/adult.blend", "old": old, "new": new,
                                                                      "summary": UP.title}]))
    apply_event(ev(job, 2, "done", summary="Motion tests"))
    rows = c.post("/api/projects/poc/latest/refresh/", {}, format="json").json()["results"]
    assert next(x for x in rows if x["upgrade"] == nxt.id)["reason"] == "another upgrade is waiting for approval"
    item = c.get("/api/projects/poc/latest/?target=style/base/adult").json()["latest"]["item"]
    assert c.post("/api/projects/poc/latest/approve/", {"target": "style/base/adult", "item": item}, format="json").status_code == 200
    # the motion tests are approved: the next upgrade starts, from the version they made
    rows = c.post("/api/projects/poc/latest/refresh/", {}, format="json").json()["results"]
    row = next(x for x in rows if x["upgrade"] == nxt.id)
    assert row["started"] and row["version"] == nxt.version
    call = next(x for x in reversed(spawned) if x["fn"] == "contact_ease")
    assert call["inputs"]["style/base/adult.blend"] == new


def test_an_upgrade_that_conflicted_is_proposed_again(setup, spawned, store):
    from changes.models import ChangesetItem
    c, p, _ = setup
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v1")})
    job, _, _ = _latest_from_refresh(c, p, store, spawned)
    apply_event(ev(job, 2, "done", summary="Motion tests"))
    ChangesetItem.objects.filter(changeset__job=job).update(state=ChangesetItem.State.CONFLICT)   # the file changed under it
    rows = c.post("/api/projects/poc/latest/refresh/", {}, format="json").json()["results"]
    assert next(x for x in rows if x["upgrade"] == UP.id)["started"]


def test_the_panel_shows_the_best_reviewed_version_not_the_newest(setup, spawned, store):
    """Fix rounds end on whatever round came last; the panel offers the best-reviewed one that still applies."""
    from dolly_core.rounds import ASPECTS
    c, p, u = setup
    rid = _reviewed_base(c, store, spawned, {a: 3 for a in ASPECTS})
    p.refresh_from_db()
    old = files_at(p)["style/base/adult.blend"]
    job = Job.objects.create(project=p, type="character.rounds", target="style/base/adult", params={"review": rid}, created_by=u)
    news = []
    for n, v in enumerate((5, 7, 4), 1):                          # round 2 is the best; round 3 the newest
        new = store.put_bytes(f"BLENDER round {n}".encode()); news.append(new)
        rv = {"verdict": "not_yet", "summary": "", "scores": {a: v for a in ASPECTS}, "issues": [], "strengths": []}
        apply_event(ev(job, n, "proposal", summary=f"Round {n}", items=[{"path": "style/base/adult.blend", "old": old, "new": new}],
                       round={"n": n, "fixes": [], "renders": {}, "review": rv}))
    v = c.get("/api/projects/poc/latest/?target=style/base/adult").json()
    assert v["latest"]["blend_hash"] == news[1] and v["latest"]["picked"] == "best" and v["pending"] == 3
