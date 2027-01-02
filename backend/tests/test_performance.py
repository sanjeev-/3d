import json

from django.core.files.uploadedfile import SimpleUploadedFile

from jobs.models import Job
from jobs.services import apply_event
from production.services import scene_inputs
from projects.revisions import files_at

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)
from .test_scenes import ev

CHAR = "CHAR • Viktor"


def prepared(c, store):
    c.get("/api/projects/poc/scenes/")
    job = Job.objects.get(type="derive.scene")
    sheet = {"fps": 24, "frame_range": [1, 100], "cameras": [], "shots": [], "characters": [{"collection": CHAR, "name": "Viktor"}]}
    apply_event(ev(job, 1, "done", source=job.params["source"], sheet=store.put_bytes(json.dumps(sheet).encode()),
                   glb=store.put_bytes(b"g"), thumb=None))


def test_audio_upload_transcribes_then_lipsync_is_a_reviewed_change(setup, spawned, store):
    c, p, _ = setup
    prepared(c, store)
    r = c.post("/api/projects/poc/shots/sh010/performance/audio/upload/", {"files": [SimpleUploadedFile("line 1.wav", b"RIFFwav")], "character": "Nobody"})
    assert r.status_code == 400
    r = c.post("/api/projects/poc/shots/sh010/performance/audio/upload/", {"files": [SimpleUploadedFile("line 1.wav", b"RIFFwav")],
                                                                         "character": CHAR, "start_frame": 40})
    assert r.status_code == 201, r.json()
    it = r.json()["items"][0]
    assert it["files"]["source"].endswith("/line_1.wav") and it["start_frame"] == 40
    call = spawned[-1]
    assert call["fn"] == "perf_transcribe" and call["audio"] == it["files"]["source"]
    # audio stays in the shot's inputs (sound strips); performance.json doesn't
    p.refresh_from_db()
    ins = scene_inputs(files_at(p), "sh010")
    assert it["files"]["source"] in ins and "scenes/sh010/performance.json" not in ins
    job = Job.objects.get(type="perf.transcribe")
    apply_event(ev(job, 1, "done", words=[{"text": "Leave", "start": 0.1, "end": 0.4}], lines=[], duration=0.4))
    d = c.get("/api/projects/poc/shots/sh010/performance/").json()
    assert d["items"][0]["transcript"]["words"][0]["text"] == "Leave"
    # how it sits in the shot (frames 1–100 at 24 fps): its one word at 1.725–2.025 s, clear of both cuts
    assert d["items"][0]["fit"] == {"state": "fits", "message": None, "speech": [1.725, 2.025], "shot_seconds": 4.167}
    r = c.post(f"/api/projects/poc/shots/sh010/performance/{it['id']}/apply/", {}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "perf_apply" and call["kind"] == "lipsync" and call["character"] == CHAR and call["start_frame"] == 40
    assert call["audio"] == it["files"]["source"] and call["words"][0]["text"] == "Leave" and call["fps"] == 24
    # once the lip sync is approved, the shot's motion check judges Viktor's mouth against this take
    from production.builders import scene as scene_builder
    assert "voices" not in scene_builder(p, "scenes/sh010", {})       # applied but not approved: not in the file yet
    aj = Job.objects.get(type="perf.apply")
    p.refresh_from_db()
    old = files_at(p)["scenes/sh010/sh010.blend"]
    apply_event(ev(aj, 1, "proposal", summary="Lip sync", items=[{"path": "scenes/sh010/sh010.blend", "old": old,
                                                                   "new": store.put_bytes(b"BLENDER lip synced"), "summary": "Lip sync"}]))
    apply_event(ev(aj, 2, "done", frames=48, meshes=["face"]))
    assert "voices" not in scene_builder(p, "scenes/sh010", {})
    item = aj.changeset.items.get()
    assert c.post(f"/api/changeset-items/{item.id}/approve/").status_code == 200
    p.refresh_from_db()
    assert scene_builder(p, "scenes/sh010", {})["voices"] == {CHAR: [{"audio": it["files"]["source"], "start_frame": 40}]}


def test_face_take_and_reference_video(setup, spawned, store):
    c, p, _ = setup
    prepared(c, store)
    take = json.dumps({"videoTargetFrameRate": 60}).encode()
    r = c.post("/api/projects/poc/shots/sh010/performance/face/upload/", {"files": [
        SimpleUploadedFile("take.csv", b"Timecode,BlendshapeCount\n"), SimpleUploadedFile("take.mov", b"movie"),
        SimpleUploadedFile("take.json", take)], "character": CHAR})
    assert r.status_code == 201, r.json()
    face = r.json()["items"][0]
    assert face["info"]["take_fps"] == 60 and spawned[-1]["fn"] == "perf_prepare" and spawned[-1]["audio"] is True
    job = Job.objects.get(type="perf.prepare")
    apply_event(ev(job, 1, "done", web=store.put_bytes(b"mp4"), audio=store.put_bytes(b"wav")))
    face = c.get("/api/projects/poc/shots/sh010/performance/").json()["items"][0]
    assert face["files"]["web"].endswith("web.mp4") and face["files"]["audio"].endswith("audio.wav")
    c.post(f"/api/projects/poc/shots/sh010/performance/{face['id']}/apply/", {"head": False}, format="json")
    assert spawned[-1]["kind"] == "face" and spawned[-1]["head"] is False and spawned[-1]["audio"] == face["files"]["audio"]
    r = c.post("/api/projects/poc/shots/sh010/performance/reference/upload/", {"files": [SimpleUploadedFile("walk.mp4", b"vid")], "character": CHAR})
    assert r.status_code == 201, r.json()
    assert [x["fn"] for x in spawned[-2:]] == ["perf_prepare", "perf_capture"]
    ref = r.json()["items"][-1]
    cap = Job.objects.get(type="perf.capture")
    apply_event(ev(cap, 1, "done", capture=store.put_bytes(b"{}"), overlay=store.put_bytes(b"mp4"), frames=120))
    d = c.get("/api/projects/poc/shots/sh010/performance/").json()
    assert next(x for x in d["items"] if x["id"] == ref["id"])["files"]["overlay"].endswith("overlay.mp4")
    d = c.delete(f"/api/projects/poc/shots/sh010/performance/{ref['id']}/").json()
    p.refresh_from_db()
    assert all(x["id"] != ref["id"] for x in d["items"]) and not any(f"/{ref['id']}/" in k for k in files_at(p))


def test_an_applied_face_take_is_on_the_timeline(setup, spawned, store):
    c, p, _ = setup
    prepared(c, store)
    c.post("/api/projects/poc/shots/sh010/performance/face/upload/", {"files": [
        SimpleUploadedFile("take.csv", b"Timecode,BlendshapeCount\n")], "character": CHAR, "start_frame": 12})
    face = c.get("/api/projects/poc/shots/sh010/performance/").json()["items"][0]
    assert face["applied"] == []
    r = c.post(f"/api/projects/poc/shots/sh010/performance/{face['id']}/apply/", {"start_frame": 20}, format="json")
    assert r.status_code == 201, r.json()
    job = Job.objects.get(type="perf.apply")
    assert spawned[-1]["start_frame"] == 20 and job.params["applied_start"] == 20
    p.refresh_from_db()
    blend = files_at(p)["scenes/sh010/sh010.blend"]
    apply_event(ev(job, 1, "proposal", summary="Face take", items=[{"path": "scenes/sh010/sh010.blend", "old": blend, "new": store.put_bytes(b"keyed")}]))
    apply_event(ev(job, 2, "done", summary="Face take", frames=96, head=True, meshes=["Face"], sound=None))
    face = c.get("/api/projects/poc/shots/sh010/performance/").json()["items"][0]
    assert face["applied"] == [{"job": job.id, "start_frame": 20, "frames": 96, "head": True, "state": "pending"}]
    item = job.changeset.items.get()
    assert c.post(f"/api/changeset-items/{item.id}/approve/").status_code == 200
    face = c.get("/api/projects/poc/shots/sh010/performance/").json()["items"][0]
    assert face["applied"][0]["state"] == "approved"
    apply_event(ev(job, 3, "done", frames=96))                      # a repeated event changes nothing
    assert len(c.get("/api/projects/poc/shots/sh010/performance/").json()["items"][0]["applied"]) == 1


def test_body_reference_makes_keyframes_then_applies_them_as_a_reviewed_change(setup, spawned, store):
    c, p, _ = setup
    prepared(c, store)
    r = c.post("/api/projects/poc/shots/sh010/performance/reference/upload/", {"files": [SimpleUploadedFile("walk.mp4", b"vid")],
                                                                             "character": CHAR, "start_frame": 9})
    ref = r.json()["items"][-1]
    assert ref["start_frame"] == 9
    # nothing to make keyframes from until the capture is in
    assert c.post(f"/api/projects/poc/shots/sh010/performance/{ref['id']}/retarget/").status_code == 400
    assert c.post(f"/api/projects/poc/shots/sh010/performance/{ref['id']}/apply/", {}, format="json").status_code == 400
    cap = Job.objects.get(type="perf.capture")
    apply_event(ev(cap, 1, "done", capture=store.put_bytes(b'{"fps": 30, "frames": []}'), overlay=store.put_bytes(b"mp4"), frames=120))
    # settings that can't be used are refused before anything runs
    for bad in ({"smoothing": 7}, {"trim": [40, 10]}, {"trim": [1, 500]}):
        r = c.post(f"/api/projects/poc/shots/sh010/performance/{ref['id']}/retarget/", bad, format="json")
        assert r.status_code == 400, bad
    r = c.post(f"/api/projects/poc/shots/sh010/performance/{ref['id']}/retarget/")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "perf_retarget" and call["fps"] == 24 and call["capture"].endswith("/capture.json")
    assert call["options"] == {"trim": None, "smoothing": 1.0, "foot_lock": True, "hands_off_body": True, "toes_clear": True}
    # the shot file and what it links go too, so the worker can measure the character's body from its mesh
    assert call["blend"] == "scenes/sh010/sh010.blend" and call["blend"] in call["inputs"] and call["capture"] in call["inputs"]
    assert call["character"] == CHAR
    assert "cont_ik_fk_L Thigh 1.003" in call["rig"]["bones"]              # the rig travels with the job
    assert c.post(f"/api/projects/poc/shots/sh010/performance/{ref['id']}/apply/", {}, format="json").status_code == 400
    job = Job.objects.get(type="perf.retarget")
    plan = store.put_bytes(json.dumps({"kind": "body", "frames": 96, "controls": {}}).encode())
    apply_event(ev(job, 1, "done", plan=plan, summary="96 frames at 24 fps from 120 captured; 7 foot contacts",
                   report={"frames": 96, "contacts": {"L": 4, "R": 3}}, options={"trim": None, "smoothing": 1.0, "foot_lock": True}))
    d = c.get("/api/projects/poc/shots/sh010/performance/").json()
    it = next(x for x in d["items"] if x["id"] == ref["id"])
    assert it["files"]["keys"].endswith(f"/{ref['id']}/keys.json") and it["blobs"]["keys"] == plan
    assert it["info"]["retarget"]["contacts"] == {"L": 4, "R": 3} and it["info"]["retarget_summary"].startswith("96 frames")
    assert it["info"]["retarget_options"]["foot_lock"] is True
    p.refresh_from_db()
    assert "scenes/sh010/performance.json" not in scene_inputs(files_at(p), "sh010")
    r = c.post(f"/api/projects/poc/shots/sh010/performance/{ref['id']}/apply/", {"start_frame": 30}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "perf_apply" and call["kind"] == "body" and call["plan"] == it["files"]["keys"]
    assert call["start_frame"] == 30 and call["character"] == CHAR and call["inputs"][call["plan"]] == plan
    apply_job = Job.objects.get(type="perf.apply")
    blend = files_at(p)["scenes/sh010/sh010.blend"]
    motion = {"frames": [30, 125], "ok": False, "summary": "1 foot slide: left foot slides 14 mm at frame 40 (heel, planted frames 30–44).",
              "issues": [{"kind": "foot_slide", "joint": "L foot", "frame": 40, "value": 14.0, "unit": "mm", "severity": "medium",
                          "text": "left foot slides 14 mm at frame 40 (heel, planted frames 30–44)"}], "issue_count": 1}
    apply_event(ev(apply_job, 1, "proposal", summary="Body", items=[{"path": "scenes/sh010/sh010.blend", "old": blend, "new": store.put_bytes(b"keyed"),
                                                                    "checks": {"motion": motion}}]))
    apply_event(ev(apply_job, 2, "done", summary="Body", frames=96))
    apply_job.refresh_from_db()
    assert apply_job.status == "waiting_approval"                       # nothing lands until it's approved
    card = c.get("/api/projects/poc/changesets/").json()
    card = card["changesets"] if isinstance(card, dict) else card
    item = next(i for cs in card if cs["job"] == apply_job.id for i in cs["items"])
    assert item["checks"]["motion"]["issues"][0]["text"].startswith("left foot slides 14 mm at frame 40")   # the change card shows it
    it = next(x for x in c.get("/api/projects/poc/shots/sh010/performance/").json()["items"] if x["id"] == ref["id"])
    assert it["applied"] == [{"job": apply_job.id, "start_frame": 30, "frames": 96, "head": False, "state": "pending"}]
    # tuned again before applying: trim, lighter smoothing, feet not locked go to the worker as they are
    r = c.post(f"/api/projects/poc/shots/sh010/performance/{ref['id']}/retarget/", {"trim": [10, 100], "smoothing": 0.5, "foot_lock": False,
                                                                                    "hands_off_body": False, "toes_clear": False},
               format="json")
    assert r.status_code == 201, r.json()
    assert spawned[-1]["fn"] == "perf_retarget" and spawned[-1]["options"] == {"trim": [10, 100], "smoothing": 0.5, "foot_lock": False,
                                                                                         "hands_off_body": False, "toes_clear": False}


def test_blinks_and_eye_movement_are_proposed_for_a_character_in_the_shot(setup, spawned, store):
    c, p, _ = setup
    prepared(c, store)
    assert c.post("/api/projects/poc/shots/sh010/eyes/", {"character": "Nobody"}, format="json").status_code == 400
    assert c.post("/api/projects/poc/shots/nope/eyes/", {"character": CHAR}, format="json").status_code == 400
    r = c.post("/api/projects/poc/shots/sh010/eyes/", {"character": CHAR}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "perf_eyes" and call["character"] == CHAR and call["character_name"] == "Viktor"
    assert call["target"] == "scenes/sh010/sh010.blend" and call["target"] in call["inputs"]
    job = Job.objects.get(type="perf.eyes")
    p.refresh_from_db()
    old = files_at(p)["scenes/sh010/sh010.blend"]
    apply_event(ev(job, 1, "proposal", summary="Blinks", items=[{"path": "scenes/sh010/sh010.blend", "old": old, "new": store.put_bytes(b"v2"),
                                                                 "checks": {"eyes": {"report": {"added": [10]}}}}]))
    item = c.get("/api/projects/poc/changesets/?target=scenes/sh010").json()[0]["items"][0]
    assert item["checks"]["eyes"]["report"]["added"] == [10] and item["state"] == "pending"
