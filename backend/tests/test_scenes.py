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
    assert d["script"][0]["elements"][0]["type"] == "scene_heading"
    assert c.put("/api/projects/poc/scenes/sh010/links/", {"script_scenes": "nope"}, format="json").status_code == 400
