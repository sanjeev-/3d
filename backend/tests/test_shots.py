import time

import pytest

from jobs.models import Job
from jobs.services import apply_event
from production.models import Shot
from projects.revisions import commit, files_at

from .test_production import SCRIV, setup, spawned, store  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")


def ev(job, seq, kind, **data):
    return {"job_id": job.id, "seq": seq, "type": kind, "ts": time.time(), "data": data}


@pytest.fixture
def scene1(setup, spawned):
    c, p, _ = setup
    c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json")
    sid = c.get("/api/projects/poc/scenes/").json()["script"][0]["id"]
    c.put("/api/projects/poc/scenes/sh010/links/", {"script_scenes": [sid]}, format="json")
    return c, p, sid


def test_rules_breakdown_cuts_at_script_shot_lines_and_keeps_sh010(scene1):
    c, p, sid = scene1
    assert c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {"via": "rules"}, format="json").status_code == 200
    d = c.get(f"/api/projects/poc/script-scenes/{sid}/shots/").json()
    shots = d["shots"]
    assert shots[0]["slug"] == "sh010" and shots[0]["has_file"]               # the existing file is shot 1
    assert shots[1]["slug"] == "sc01_sh020" and not shots[1]["has_file"]
    from dolly_core.shots import is_cut
    assert all(is_cut(d["elements"][s["start"]]) for s in shots[1:])                  # only the writer's cuts
    assert shots[0]["title"] == "MEDIUM WIDE, LOW" and shots[1]["title"] == "INSERT - POLAROID"
    assert shots[-1]["end"] == len(d["elements"]) - 1
    lst = c.get("/api/projects/poc/scenes/").json()
    assert [s["slug"] for s in lst["script"][0]["shots"]][:2] == ["sh010", "sc01_sh020"] and lst["unlinked"] == []


def test_editing_keeps_slugs_and_validates_coverage(scene1):
    c, p, sid = scene1
    c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {"via": "rules"}, format="json")
    d = c.get(f"/api/projects/poc/script-scenes/{sid}/shots/").json()
    s = d["shots"]
    gap = [dict(x) for x in s]; gap[1] = dict(gap[1], start=gap[1]["start"] + 1)
    r = c.put(f"/api/projects/poc/script-scenes/{sid}/shots/", {"shots": gap}, format="json")
    assert r.status_code == 400 and "expected" in r.json()["detail"]
    # split shot 2 in two: the first half keeps its slug, the new half gets a number in between
    a, b = s[1]["start"], s[1]["end"]
    split = [s[0], dict(s[1], end=a), dict(s[1], start=a + 1, slug=None, title="new"), *s[2:]]
    r = c.put(f"/api/projects/poc/script-scenes/{sid}/shots/", {"shots": split, "approve": True}, format="json")
    assert r.status_code == 200, r.json()
    slugs = [x["slug"] for x in r.json()["shots"]]
    assert slugs[:4] == ["sh010", "sc01_sh020", "sc01_sh025", "sc01_sh030"] and all(x["status"] == "approved" for x in r.json()["shots"])
    # dropping the shot that has a file isn't allowed
    merged = [dict(s[0], end=s[1]["end"], slug=None), *s[2:]]
    r = c.put(f"/api/projects/poc/script-scenes/{sid}/shots/", {"shots": [dict(x, slug=None) for x in merged]}, format="json")
    assert r.status_code == 200 and r.json()["shots"][0]["slug"] == "sh010"     # it passes to the overlapping shot


def test_create_needs_the_set_and_every_character(scene1, spawned, store):
    c, p, sid = scene1
    c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {"via": "rules"}, format="json")
    shots = c.get(f"/api/projects/poc/script-scenes/{sid}/shots/").json()["shots"]
    with_mira = next(s for s in shots if "Mira" in s["characters"] and not s["has_file"])
    assert not with_mira["needs"]["ok"] and "Mira" in " ".join(with_mira["needs"]["problems"])
    r = c.post(f"/api/projects/poc/shots/{with_mira['slug']}/create/", {}, format="json")
    assert r.status_code == 400 and "Mira" in r.json()["detail"]
    sh = Shot.objects.get(project=p, slug=with_mira["slug"])
    sh.characters = ["Viktor"]; sh.save()
    r = c.post(f"/api/projects/poc/shots/{sh.slug}/create/", {}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "agent_job" and call["kind"] == "shot" and call["target"] == f"scenes/{sh.slug}/{sh.slug}.blend"
    assert call["spec"]["set"]["file"] == "settings/lounge/lounge.blend"
    assert [x["name"] for x in call["spec"]["characters"]] == ["Viktor"] and call["provider"] == {"kind": "claude_code"}
    assert call["spec"]["resolution"] == [1920, 804] and call["spec"]["fps"] == 24      # scope delivery by default
    # the agent's proposal is a new file; approving it commits it, and it becomes the shot's file
    job = Job.objects.get(pk=r.json()["id"])
    new = store.put_bytes(b"new shot file")
    apply_event(ev(job, 1, "proposal", items=[{"path": call["target"], "old": "", "new": new, "summary": "New shot"}], summary="x"))
    apply_event(ev(job, 2, "done", summary="x"))
    item = job.changeset.items.get()
    assert c.post(f"/api/changeset-items/{item.id}/approve/").status_code == 200
    p.refresh_from_db()
    assert files_at(p)[call["target"]] == new


def test_claude_breakdown_job_saves_a_proposal(scene1, spawned):
    c, p, sid = scene1
    r = c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {}, format="json")
    assert r.status_code == 201 and spawned[-1]["fn"] == "shot_breakdown", r.json()
    assert {"Viktor", "Mira"} <= set(spawned[-1]["cast"]), spawned[-1]["cast"]
    n = len(spawned[-1]["elements"])
    job = Job.objects.get(pk=r.json()["id"])
    assert c.get("/api/projects/poc/scenes/").json()["script"][0]["breaking_down"]
    apply_event(ev(job, 1, "done", shots=[{"start": 0, "end": 10, "title": "Wide", "size": "wide", "characters": ["Viktor"], "description": ""},
                                          {"start": 11, "end": n - 1, "title": "Rest", "size": "medium", "characters": [], "description": ""}]))
    shots = c.get(f"/api/projects/poc/script-scenes/{sid}/shots/").json()["shots"]
    assert [s["slug"] for s in shots] == ["sh010", "sc01_sh020"] and shots[0]["status"] == "proposed"


def test_reproposing_keeps_shots_that_have_files(scene1, store):
    c, p, sid = scene1
    c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {"via": "rules"}, format="json")
    shots = c.get(f"/api/projects/poc/script-scenes/{sid}/shots/").json()["shots"]
    # you split shot 1 and the second half got a file
    a = shots[0]
    split = [dict(a, end=a["start"] + 1), dict(a, start=a["start"] + 2, slug=None), *shots[1:]]
    new = c.put(f"/api/projects/poc/script-scenes/{sid}/shots/", {"shots": split, "approve": True}, format="json").json()["shots"]
    filed = new[1]["slug"]
    p.refresh_from_db()
    commit(p, dict(files_at(p), **{f"scenes/{filed}/{filed}.blend": store.put_bytes(b"x")}), "file", "t", p.head_revision, store=store)
    r = c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {"via": "rules"}, format="json")
    assert r.status_code == 200, r.json()
    again = c.get(f"/api/projects/poc/script-scenes/{sid}/shots/").json()["shots"]
    kept = next(x for x in again if x["slug"] == filed)
    assert (kept["start"], kept["end"]) == (new[1]["start"], new[1]["end"]) and kept["has_file"]


def test_new_shot_files_use_the_projects_delivery_format(scene1, spawned):
    c, p, sid = scene1
    assert c.patch("/api/projects/poc/settings/", {"resolution": [1920, 803]}, format="json").status_code == 400   # odd
    assert c.patch("/api/projects/poc/settings/", {"resolution": [1920]}, format="json").status_code == 400
    assert c.patch("/api/projects/poc/settings/", {"fps": 23.976}, format="json").status_code == 400
    assert c.patch("/api/projects/poc/settings/", {"fps": True}, format="json").status_code == 400
    s = c.patch("/api/projects/poc/settings/", {"resolution": [2048, 858], "fps": 25}, format="json").json()
    assert s["resolution"] == [2048, 858] and s["fps"] == 25 and s["review_proposals"] is True
    c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {"via": "rules"}, format="json")
    sh = Shot.objects.filter(project=p).exclude(slug="sh010").first()
    sh.characters = ["Viktor"]; sh.save()
    assert c.post(f"/api/projects/poc/shots/{sh.slug}/create/", {}, format="json").status_code == 201
    assert spawned[-1]["spec"]["resolution"] == [2048, 858] and spawned[-1]["spec"]["fps"] == 25


def test_a_camera_set_up_is_proposed_from_the_shots_own_mark(scene1, spawned, store):
    c, p, sid = scene1
    c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {"via": "rules"}, format="json")
    sh = Shot.objects.get(project=p, slug="sh010")
    sh.characters = ["Viktor"]; sh.save()
    d = c.get(f"/api/projects/poc/script-scenes/{sid}/shots/").json()
    cam = d["shots"][0]["camera"]
    assert cam["line"].startswith("MEDIUM WIDE, LOW") and cam["reading"] == "medium wide · low angle · on Viktor"
    assert cam["said"]["size"] and cam["said"]["angle"] and not cam["said"]["subjects"]       # who it's on: a guess
    assert c.get("/api/projects/poc/shots/sh010/camera/").json()["size"] == "medium wide"
    r = c.post("/api/projects/poc/shots/sh010/camera/", {}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "shot_camera" and call["target"] == "scenes/sh010/sh010.blend" and call["target"] in call["inputs"]
    assert call["mark"]["size"] == "medium wide" and call["mark"]["angle"] == "low" and call["mark"]["subjects"] == ["Viktor"]
    job = Job.objects.get(type="shot.camera")
    assert job.target == "scenes/sh010" and job.params["mark"]["reading"].startswith("medium wide")
    assert c.get("/api/projects/poc/shots/sh010/camera/").json()["job"]["id"] == job.id
    # the result is a change to review; nothing lands until it's approved
    blend = files_at(p)["scenes/sh010/sh010.blend"]
    new = store.put_bytes(b"camera moved")
    apply_event(ev(job, 1, "proposal", summary="Camera from the script", items=[{"path": "scenes/sh010/sh010.blend", "old": blend, "new": new}]))
    apply_event(ev(job, 2, "done", summary="Camera from the script"))
    job.refresh_from_db()
    assert job.status == "waiting_approval" and files_at(p)["scenes/sh010/sh010.blend"] == blend
    sets = c.get("/api/projects/poc/changesets/?target=scenes/sh010").json()
    assert any(cs["job"] == job.id for cs in sets)
    # an insert frames an object the words don't place: refused, nothing runs
    ins = next(s for s in d["shots"] if s["title"].startswith("INSERT"))
    r = c.post(f"/api/projects/poc/shots/{ins['slug']}/camera/", {}, format="json")
    assert r.status_code == 400 and "insert" in r.json()["detail"]
