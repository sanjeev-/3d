import json

from jobs.models import Job
from jobs.services import apply_event
from production.models import Render, Shot

from .test_performance import prepared
from .test_production import setup, spawned, store  # noqa: F401  (fixtures)
from .test_scenes import ev


def test_render_a_shot_and_the_scene_export_manifest(setup, spawned, store):
    c, p, _ = setup
    assert c.post("/api/projects/poc/shots/sh010/renders/", {"quality": "final"}, format="json").status_code == 400  # not prepared
    prepared(c, store)
    r = c.post("/api/projects/poc/shots/sh010/renders/", {"quality": "preview"}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "render_shot" and (call["first"], call["last"]) == (1, 100) and call["quality"] == "preview"
    job = Job.objects.get(type="render.shot")
    out = {"mp4": store.put_bytes(b"mp4"), "mov": store.put_bytes(b"mov"), "wav": None, "poster": store.put_bytes(b"png"),
           "frames": 100, "width": 960, "height": 540, "gpus": ["NVIDIA L4"], "mov_bytes": 3}
    apply_event(ev(job, 1, "done", **out))
    rows = c.get("/api/projects/poc/shots/sh010/renders/").json()
    assert rows[0]["status"] == "done" and rows[0]["outputs"]["mov"] == out["mov"] and not rows[0]["stale"]
    # export: shots in order, with the best render and a signed URL for its .mov
    sid = "11111111-1111-1111-1111-111111111111"
    Shot.objects.create(project=p, scene_id=sid, order=0, slug="sh010", start=0, end=3, text_hash="x", status="approved")
    from unittest import mock
    with mock.patch("production.shots.script_scene", return_value=mock.Mock(dolly_id=sid, order=0, heading="INT. LOUNGE - NIGHT")):
        m = c.get(f"/api/projects/poc/script-scenes/{sid}/export/").json()
    assert [s["slug"] for s in m["shots"]] == ["sh010"] and m["shots"][0]["frames"] == 100 and m["shots"][0]["width"] == 960
    assert m["shots"][0]["quality"] == "preview" and m["shots"][0]["url"].startswith("http")
    # scene render skips shots whose current version already has one
    r = c.post(f"/api/projects/poc/script-scenes/{sid}/render/", {"quality": "preview"}, format="json").json()
    assert r["started"] == [] and r["skipped"] == ["sh010"]
    r = c.post(f"/api/projects/poc/script-scenes/{sid}/render/", {"quality": "final"}, format="json").json()
    assert r["started"] == ["sh010"] and Render.objects.filter(quality="final").count() == 1
