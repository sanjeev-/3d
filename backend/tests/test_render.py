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


def test_animate_on_twos_defaults_from_style_and_reaches_the_worker(setup, spawned, store):
    c, p, _ = setup
    prepared(c, store)
    st = c.get("/api/projects/poc/style/").json()["style"]["settings"]
    assert st == {"animate_on_twos": False, "variable_line_thickness": False}            # both off by default
    c.post("/api/projects/poc/shots/sh010/renders/", {"quality": "preview"}, format="json")
    assert "on_twos" not in spawned[-1]                                                  # off: not sent at all
    assert c.put("/api/projects/poc/style/", {"style": {"settings": {"animate_on_twos": "yes"}}}, format="json").status_code == 400
    assert c.put("/api/projects/poc/style/", {"style": {"settings": {"bogus": True}}}, format="json").status_code == 400
    d = c.put("/api/projects/poc/style/", {"style": {"settings": {"animate_on_twos": True}}}, format="json").json()
    assert d["style"]["settings"] == {"animate_on_twos": True, "variable_line_thickness": False}
    d = c.put("/api/projects/poc/style/", {"style": {"settings": {"variable_line_thickness": True}}}, format="json").json()
    assert d["style"]["settings"] == {"animate_on_twos": True, "variable_line_thickness": True}    # partial updates merge
    from production.services import style_guide
    from projects.revisions import files_at
    p.refresh_from_db()
    assert "Animate on twos" in style_guide(files_at(p), store)                          # agents read it
    c.get("/api/projects/poc/scenes/")                    # the style is a shot input: prepare the shot again
    job = Job.objects.filter(type="derive.scene").latest("created")
    apply_event(ev(job, 1, "done", source=job.params["source"], glb=store.put_bytes(b"g"), thumb=None,
                   sheet=store.put_bytes(json.dumps({"fps": 24, "frame_range": [1, 100], "cameras": [], "shots": [], "characters": []}).encode())))
    rows = c.post("/api/projects/poc/shots/sh010/renders/", {"quality": "preview"}, format="json").json()
    assert spawned[-1]["on_twos"] is True and rows[0]["on_twos"] is True                 # Style's default
    rows = c.post("/api/projects/poc/shots/sh010/renders/", {"quality": "final", "on_twos": False}, format="json").json()
    assert "on_twos" not in spawned[-1] and rows[0]["on_twos"] is False                  # the Render checkbox wins
    assert c.post("/api/projects/poc/shots/sh010/renders/", {"on_twos": "1"}, format="json").status_code == 400
    job = Job.objects.filter(type="render.shot").latest("created")
    apply_event(ev(job, 1, "done", mp4="m", mov="v", on_twos_applied=False))
    assert Render.objects.get(job=job).outputs["on_twos_applied"] is False
