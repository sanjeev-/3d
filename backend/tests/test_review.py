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
