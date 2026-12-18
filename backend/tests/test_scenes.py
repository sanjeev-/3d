import json
import time
from pathlib import Path

import pytest

from jobs.models import Job
from jobs.services import apply_event
from production.services import scene_inputs, scene_source
from projects.revisions import commit, files_at

from .test_production import SCRIV, setup, spawned, store  # noqa: F401  (fixtures)


def ev(job, seq, kind, **data):
    return {"job_id": job.id, "seq": seq, "type": kind, "ts": time.time(), "data": data}


def test_scene_inputs_and_cache_key(setup, store):
    c, p, _ = setup
    files = files_at(p)
    inputs = scene_inputs(files, "sh010")
    assert "scenes/sh010/sh010.blend" in inputs and "settings/lounge/lounge.blend" in inputs
    assert "characters/viktor/viktor.blend" in inputs and not any(k.startswith("screenplay/") for k in inputs)
    key = scene_source(inputs)
    # approving a change to the set changes every scene's cache key
    commit(p, dict(files, **{"settings/lounge/lounge.blend": store.put_bytes(b"lounge v2")}), "set edit", "t", 1, store=store)
    assert scene_source(scene_inputs(files_at(p), "sh010")) != key


def test_opening_scenes_prepares_them_once(setup, spawned):
    c, p, _ = setup
    d = c.get("/api/projects/poc/scenes/").json()
    assert [i["slug"] for i in d["items"]] == ["sh010"] and d["items"][0]["status"] == "preparing"
    assert spawned[-1]["fn"] == "derive_scene" and spawned[-1]["target"] == "scenes/sh010/sh010.blend"
    n = len(spawned)
    assert c.get("/api/projects/poc/scenes/").json()["items"][0]["status"] == "preparing" and len(spawned) == n


def test_prepared_scene_serves_its_sheet(setup, spawned, store):
    c, p, _ = setup
    c.get("/api/projects/poc/scenes/")
    job = Job.objects.get(type="derive.scene")
    sheet = {"fps": 24, "frame_range": [1, 571], "cameras": [{"name": "SH010 Camera"}], "shots": [], "characters": []}
    sh, glb, th = store.put_bytes(json.dumps(sheet).encode()), store.put_bytes(b"glTF..."), store.put_bytes(b"\x89PNG")
    apply_event(ev(job, 1, "done", source=job.params["source"], sheet=sh, glb=glb, thumb=th))
    item = c.get("/api/projects/poc/scenes/").json()["items"][0]
    assert item["status"] == "ready" and item["thumb"] == th and item["glb"] == glb
    d = c.get("/api/projects/poc/scenes/sh010/").json()
    assert d["sheet_data"]["cameras"][0]["name"] == "SH010 Camera"
    assert c.get(f"/api/projects/poc/blob/{glb}/").status_code == 302
    r = c.get(f"/api/projects/poc/blob/{glb}/?stream=1")
    assert r.status_code == 200 and b"".join(r.streaming_content) == b"glTF..." and "immutable" in r["Cache-Control"]


@pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")
def test_link_scene_to_script(setup, spawned):
    c, p, _ = setup
    c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json")
    d = c.get("/api/projects/poc/scenes/sh010/").json()
    first = d["script_choices"][0]["id"]
    r = c.put("/api/projects/poc/scenes/sh010/links/", {"script_scenes": [first]}, format="json")
    p.refresh_from_db()
    assert r.status_code == 200 and "scenes/sh010/scene.json" in files_at(p)
    d = c.get("/api/projects/poc/scenes/sh010/").json()
    assert d["script_scenes"][0]["heading"] == "INT. PRIVATE CLUB - LOUNGE - NIGHT"
    lst = c.get("/api/projects/poc/scenes/").json()
    assert lst["script"][0]["scene_files"] == ["sh010"] and lst["unlinked"] == [] and len(lst["script"]) == 5
    assert d["script"][0]["elements"][0]["type"] == "scene_heading"
    assert c.put("/api/projects/poc/scenes/sh010/links/", {"script_scenes": "nope"}, format="json").status_code == 400


def _prepared(c, store):
    c.get("/api/projects/poc/scenes/")
    job = Job.objects.get(type="derive.scene")
    sheet = {"fps": 24, "frame_range": [1, 100], "cameras": [{"name": "Cam"}], "shots": [], "characters": []}
    apply_event(ev(job, 1, "done", source=job.params["source"], sheet=store.put_bytes(json.dumps(sheet).encode()),
                   glb=store.put_bytes(b"glTF"), thumb=store.put_bytes(b"\x89PNG")))
    return job.params["source"]


def test_apply_commits_your_edits(setup, spawned, store):
    c, p, _ = setup
    src = _prepared(c, store)
    edits = [{"op": "set_camera", "camera": "Cam", "frame": None, "lens": 35}]
    assert c.post("/api/projects/poc/scenes/sh010/apply/", {"edits": []}, format="json").status_code == 400
    assert c.post("/api/projects/poc/scenes/sh010/apply/", {"edits": edits, "source": "stale"}, format="json").status_code == 400
    r = c.post("/api/projects/poc/scenes/sh010/apply/", {"edits": edits, "source": src}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "apply_scene" and call["edits"] == edits and call["base_sheet"]
    job = Job.objects.get(pk=r.json()["id"])
    old = files_at(p)["scenes/sh010/sh010.blend"]
    new = store.put_bytes(b"sh010 v2")
    apply_event(ev(job, 1, "done", applied=True, path="scenes/sh010/sh010.blend", old=old, new=new, edits=1,
                   source="newsrc", sheet=store.put_bytes(b"{}"), glb=store.put_bytes(b"g2"), thumb=None))
    job.refresh_from_db(); p.refresh_from_db()
    assert job.status == "done" and job.result["committed"] and files_at(p)["scenes/sh010/sh010.blend"] == new


def test_apply_conflict_and_rejection_fail_visibly(setup, spawned, store):
    c, p, _ = setup
    src = _prepared(c, store)
    edits = [{"op": "set_camera", "camera": "Cam", "frame": None, "lens": 35}]
    j1 = Job.objects.get(pk=c.post("/api/projects/poc/scenes/sh010/apply/", {"edits": edits, "source": src}, format="json").json()["id"])
    apply_event(ev(j1, 1, "done", applied=False, error="Cam changed since you opened the scene; reopen it"))
    j1.refresh_from_db()
    assert j1.status == "failed" and "changed since" in j1.error
    j2 = Job.objects.get(pk=c.post("/api/projects/poc/scenes/sh010/apply/", {"edits": edits, "source": src}, format="json").json()["id"])
    apply_event(ev(j2, 1, "done", applied=True, path="scenes/sh010/sh010.blend", old="0" * 64, new=store.put_bytes(b"x"), edits=1))
    j2.refresh_from_db()
    assert j2.status == "failed" and "changed in the project" in j2.error


def test_look_job_and_its_image(setup, spawned, store):
    c, p, _ = setup
    src = _prepared(c, store)
    r = c.post("/api/projects/poc/scenes/sh010/look/", {"camera": "Cam", "frame": 40, "edits": [], "source": src}, format="json")
    assert r.status_code == 201 and spawned[-1]["fn"] == "look_frame" and spawned[-1]["frame"] == 40
    job = Job.objects.get(pk=r.json()["id"])
    png = store.put_bytes(b"\x89PNG look")
    apply_event(ev(job, 1, "done", ok=True, png=png))
    assert c.get(f"/api/projects/poc/blob/{png}/").status_code == 302
