"""Dialogue that doesn't fit its shot: a recorded take's speech against the shot's frames (timing.py). Report only."""
import json

from dolly_core.scenes import scene_inputs, scene_source
from production.models import DerivedFile, Shot
from production.timing import fit, needs_reapply, propose_start, shot_issues, speech_span, take_start
from projects.revisions import commit, files_at
from screenplay.services import record_import

from .test_dialogue import script
from .test_production import setup, spawned, store  # noqa: F401  (fixtures)

SHEET = {"frame_range": [1001, 1072], "fps": 24}          # 3.0 s


def take(words=None, start_frame=1001, applied=None, transcript=True, name="Viktor", duration=None):
    """An audio item whose words are [(start, end)] seconds into the take."""
    tr = {"words": [{"word": "w", "start": a, "end": b} for a, b in words or []], "lines": [],
          "duration": duration if duration is not None else (words[-1][1] if words else 0)} if transcript else None
    return {"id": "a1", "kind": "audio", "name": "take.wav", "character_name": name, "start_frame": start_frame,
            "applied": applied or [], "transcript": tr}


def test_speech_span_and_where_the_take_sits():
    assert speech_span(None) is None
    assert speech_span({"words": [], "lines": [], "duration": 0}) is None
    assert speech_span({"words": [{"start": 0.4, "end": 0.9}, {"start": 1.0, "end": 2.1}]}) == (0.4, 2.1)
    assert speech_span({"words": [], "lines": [{"start": 0.2, "end": 1.4}, {"start": 1.6, "end": 2.0}]}) == (0.2, 2.0)
    assert speech_span({"words": [], "lines": [], "duration": 2.5}) == (0.0, 2.5)
    assert take_start({"start_frame": 12}) == 12 and take_start({}) == 1
    assert take_start({"start_frame": 12, "applied": [{"start_frame": 20}, {"start_frame": 30}]}) == 30   # the last applied


def test_fits():
    f = fit(take([(0.5, 1.0), (1.2, 2.4)]), SHEET, "sc01_sh020")
    assert f["state"] == "fits" and f["message"] is None
    assert f["speech"] == [0.5, 2.4] and f["shot_seconds"] == 3.0 and f["take_seconds"] == 1.9


def test_too_long():
    f = fit(take([(0.1, 2.0), (2.2, 4.3)], name="Mira"), SHEET, "sc01_sh020")
    assert f["state"] == "too_long" and f["message"] == "Mira's take runs 4.2 s; sc01_sh020 is 3.0 s."


def test_past_a_cut_or_close_to_one():
    late = fit(take([(0.5, 1.5)], start_frame=1001 + 48), SHEET, "sh020")          # speech from 2.5 s to 3.5 s
    assert late["state"] == "past_cut" and late["message"] == "Viktor's line runs 0.5 s past the end of sh020 (frame 1072)."
    early = fit(take([(0.1, 1.0)], start_frame=1001 - 12), SHEET, "sh020")         # starts 0.4 s before the shot
    assert early["state"] == "before_cut" and early["message"] == "Viktor's line starts 0.4 s before sh020 does (frame 1001)."
    tight = fit(take([(0.1, 1.0)]), SHEET, "sh020")
    assert tight["state"] == "near_cut" and tight["message"] == "Viktor's line starts 0.10 s after the cut into sh020."
    end = fit(take([(1.0, 2.9)]), SHEET, "sh020")
    assert end["state"] == "near_cut" and end["message"] == "Viktor's line ends 0.10 s before the cut out of sh020."
    # where it was applied counts, not where it was uploaded
    moved = fit(take([(0.5, 1.5)], start_frame=1001 + 48, applied=[{"start_frame": 1001}]), SHEET, "sh020")
    assert moved["state"] == "fits"


def test_no_transcript_or_no_sheet_is_not_an_issue():
    assert fit(take(transcript=False), SHEET, "sh020") == {"state": "untimed", "message": None}
    assert fit(take([(0.5, 1.0)]), None, "sh020") == {"state": "no_sheet", "message": None}
    assert fit(take([(0.5, 1.0)]), {"fps": 24}, "sh020")["state"] == "no_sheet"
    assert shot_issues([take(transcript=False), take([(0.5, 1.0)])], None, "sh020") == []
    # another rate: 25 fps, 75 frames is 3.0 s; the face takes and references are never dialogue
    assert fit(take([(0.5, 2.6)], start_frame=1), {"frame_range": [1, 75], "fps": 25}, "sh020")["state"] == "fits"
    assert shot_issues([dict(take([(0.1, 9.0)]), kind="face")], SHEET, "sh020") == []


def test_on_the_board_and_the_dialogue_panel(setup, store):
    c, p, u = setup
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=6, text_hash="x")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=1, slug="sc01_sh020", start=7, end=10, text_hash="y")
    files = files_at(p)
    long = dict(take([(0.1, 2.0), (2.2, 4.3)]), lines=[])
    long["transcript"]["lines"] = [{"element": 4, "speaker": "VIKTOR", "text": "Leave it on the table.", "start": 0.1, "end": 4.3, "matched": 0.9}]
    perf = {"items": [long, dict(take([(0.5, 1.0)], name="Mira"), id="a2", name="mira.wav"),
                      dict(take(transcript=False), id="a3", name="untimed.wav")]}
    files.update({"characters/viktor/character.json": store.put_bytes(json.dumps({"name": "Viktor", "aliases": ["Vik"]}).encode()),
                  "scenes/sh010/performance.json": store.put_bytes(json.dumps(perf).encode()),
                  "scenes/sh010/sh010.blend": store.put_bytes(b"sh010"),
                  "scenes/sc01_sh020/sc01_sh020.blend": store.put_bytes(b"sh020")})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    p.refresh_from_db()
    files = files_at(p)
    for slug in ("sh010", "sc01_sh020"):
        DerivedFile.objects.create(project=p, source_hash=scene_source(scene_inputs(files, slug)), kind="sheet",
                                   blob=store.put_bytes(json.dumps(dict(SHEET, characters=[], libraries=[])).encode()))
    d = c.get("/api/projects/poc/continuity/").json()
    sc = next(s for s in d["scenes"] if s["id"] == str(sc1.dolly_id))
    timing = [i for i in sc["issues"] if i["kind"] == "dialogue_timing"]
    assert timing == [{"kind": "dialogue_timing", "severity": "warning", "character": "Viktor", "shots": ["sh010"],
                       "take": "take.wav", "message": "Viktor's take runs 4.2 s; sh010 is 3.0 s.",
                       "new": True}]      # Mira's fits; new: the files came in today
    dl = c.get("/api/projects/poc/characters/viktor/dialogue/").json()
    first = dl["lines"][0]
    assert first["takes"][0]["fit"] == {"state": "too_long", "message": "Viktor's take runs 4.2 s; sh010 is 3.0 s."}
    assert first["takes"][1]["fit"] == {"state": "untimed", "message": None}
    assert dl["timing"] == [{"shot": "sh010", "item": "a1", "name": "take.wav", "state": "too_long",
                             "message": "Viktor's take runs 4.2 s; sh010 is 3.0 s."}]    # once, though it's on every line of the shot


def test_a_start_frame_that_fits_is_proposed():
    late = propose_start(take([(0.5, 1.5)], start_frame=1049), SHEET)                # speech 2.5–3.5 s of a 3.0 s shot
    assert late == {"start_frame": 1031, "from": 1049, "shift": -18,
                    "message": "Start at frame 1031 instead of 1049: the line then clears both cuts by 0.25 s."}
    early = propose_start(take([(0.1, 1.0)], start_frame=989), SHEET)                # starts 0.4 s before the shot
    assert early["start_frame"] == 1005 and early["shift"] == 16
    tight = propose_start(take([(0.1, 1.0)]), SHEET)                                 # 0.1 s after the cut in
    assert tight["start_frame"] == 1005 and tight["from"] == 1001
    end = propose_start(take([(1.0, 2.9)]), SHEET)                                   # 0.1 s before the cut out
    assert end["start_frame"] == 997
    for p, words in ((tight, (0.1, 1.0)), (end, (1.0, 2.9)), (late, (0.5, 1.5)), (early, (0.1, 1.0))):
        f = fit(take([words], start_frame=p["start_frame"]), SHEET, "sh020")
        assert f["state"] == "fits" and f["speech"][0] >= 0.25 and f["shot_seconds"] - f["speech"][1] >= 0.25 - 1e-9
    assert propose_start(take([(0.5, 1.0), (1.2, 2.4)]), SHEET) is None              # fits
    assert propose_start(take([(0.1, 2.0), (2.2, 4.3)]), SHEET) is None              # too long: the filmmaker's call
    assert propose_start(take([(0.1, 2.7)]), SHEET) is None                          # can't clear both cuts by 0.25 s
    assert propose_start(take(transcript=False), SHEET) is None and propose_start(take([(0.1, 1.0)]), None) is None


def test_a_take_with_lip_sync_applied():
    applied = take([(0.5, 1.5)], start_frame=1049, applied=[{"job": "j", "start_frame": 1049, "frames": 36}])
    assert propose_start(applied, SHEET)["start_frame"] == 1031 and needs_reapply(applied) is None
    approved = dict(applied, start_frame=1031)                      # approved: the lip sync still sits at 1049
    assert needs_reapply(approved) == {"applied": 1049, "start_frame": 1031}
    assert fit(approved, SHEET, "sh020")["state"] == "past_cut"     # where it sits in the shot now
    assert propose_start(approved, SHEET) is None                   # nothing more to propose until it's applied again


def test_approve_writes_the_start_frame(setup, store):
    c, p, _ = setup
    late = dict(take([(0.5, 1.5)], start_frame=1049, applied=[{"job": "j", "start_frame": 1049, "frames": 36, "head": False}]),
                character="CHAR_viktor", files={})
    perf = {"items": [late, dict(take([(0.1, 2.0), (2.2, 4.3)]), id="a2", name="long.wav", character="CHAR_viktor", files={})]}
    files = dict(files_at(p), **{"scenes/sh010/performance.json": store.put_bytes(json.dumps(perf).encode())})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    p.refresh_from_db()
    DerivedFile.objects.create(project=p, source_hash=scene_source(scene_inputs(files_at(p), "sh010")), kind="sheet",
                               blob=store.put_bytes(json.dumps(dict(SHEET, characters=[], libraries=[])).encode()))
    items = c.get("/api/projects/poc/shots/sh010/performance/").json()["items"]
    assert items[0]["start_proposal"]["start_frame"] == 1031 and items[0]["reapply"] is None
    assert items[1]["fit"]["state"] == "too_long" and items[1]["start_proposal"] is None
    head = p.head_revision
    url = "/api/projects/poc/shots/sh010/performance/a1/start/"
    assert c.post(url, {"start_frame": 1030}, format="json").status_code == 409                  # not what was proposed
    assert c.post(url, {}, format="json").status_code == 400
    assert c.post("/api/projects/poc/shots/sh010/performance/a2/start/", {"start_frame": 1001}, format="json").status_code == 409
    p.refresh_from_db()
    assert p.head_revision == head                                  # nothing moved without an approval
    r = c.post(url, {"start_frame": 1031}, format="json")
    assert r.status_code == 200
    d = r.json()
    assert d["note"] == "take.wav now starts at frame 1031. Its lip sync was applied at frame 1049: apply it again to move it."
    row = d["items"][0]
    assert row["start_frame"] == 1031 and row["reapply"] == {"applied": 1049, "start_frame": 1031} and row["start_proposal"] is None
    p.refresh_from_db()
    assert p.revisions.get(number=p.head_revision).message == "Start take.wav at frame 1031 in sh010 (was 1049)"
    assert c.post(url, {"start_frame": 1031}, format="json").status_code == 409                  # already approved
    assert c.post("/api/projects/poc/shots/sh010/performance/zz/start/", {"start_frame": 1}, format="json").status_code == 404


def test_the_dialogue_panel_times_each_take_and_proposes_its_start(setup, store):
    """The character page's Dialogue panel: each recorded take once, against its shot's cuts (the Performance panel's
    bar), with the start frame Dolly proposes; approved through the Performance panel's endpoint."""
    c, p, u = setup
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=10, text_hash="x")
    late = dict(take([(0.5, 1.5)], start_frame=1049, applied=[{"job": "j", "start_frame": 1049}]), files={})
    late["transcript"]["lines"] = [{"element": 4, "speaker": "VIKTOR", "text": "Leave it on the table.", "start": 0.5, "end": 1.5, "matched": 0.9}]
    ok = dict(take([(0.8, 1.6)]), id="a2", name="fits.wav", files={})
    ok["transcript"]["lines"] = [{"element": 9, "speaker": "VIKTOR", "text": "The red one.", "start": 0.8, "end": 1.6, "matched": 1.0}]
    mira = dict(take([(0.5, 1.0)], name="Mira"), id="a3", name="mira.wav", files={})
    files = dict(files_at(p), **{"characters/viktor/character.json": store.put_bytes(json.dumps({"name": "Viktor"}).encode()),
                                 "scenes/sh010/performance.json": store.put_bytes(json.dumps({"items": [late, ok, mira]}).encode()),
                                 "scenes/sh010/sh010.blend": store.put_bytes(b"sh010")})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    p.refresh_from_db()
    DerivedFile.objects.create(project=p, source_hash=scene_source(scene_inputs(files_at(p), "sh010")), kind="sheet",
                               blob=store.put_bytes(json.dumps(dict(SHEET, characters=[], libraries=[])).encode()))
    takes = c.get("/api/projects/poc/characters/viktor/dialogue/").json()["takes"]
    assert [(t["shot"], t["item"]) for t in takes] == [("sh010", "a1"), ("sh010", "a2")]        # once each; not Mira's
    a1, a2 = takes
    assert a1["start_frame"] == 1049 and a1["scene_number"] == 1 and a1["reapply"] is None
    assert a1["fit"]["state"] == "past_cut" and a1["fit"]["speech"] == [2.5, 3.5] and a1["fit"]["shot_seconds"] == 3.0
    assert a1["start_proposal"]["start_frame"] == 1031 and a1["start_proposal"]["from"] == 1049
    assert a2["fit"]["state"] == "fits" and a2["start_proposal"] is None
    r = c.post("/api/projects/poc/shots/sh010/performance/a1/start/", {"start_frame": a1["start_proposal"]["start_frame"]}, format="json")
    assert r.status_code == 200
    line = c.get("/api/projects/poc/characters/viktor/dialogue/").json()["lines"][0]
    assert line["shot"]["seconds"] == 3.0 and line["shot"]["timed"] is True                 # the Scene sheet's length
    a1 = c.get("/api/projects/poc/characters/viktor/dialogue/").json()["takes"][0]
    assert a1["start_frame"] == 1031 and a1["start_proposal"] is None and a1["reapply"] == {"applied": 1049, "start_frame": 1031}


def test_the_characters_list_counts_each_characters_lines_once(setup, store, monkeypatch):
    """Characters: each character's voice and lines recorded ("1 of 4 lines recorded · 1 take doesn't fit"), every
    character from one pass over the script: each shot's sheet is read once for the whole list."""
    c, p, u = setup
    items = lambda: {e["slug"]: e for e in c.get("/api/projects/poc/characters/").json()["items"]}
    assert "dialogue" not in items()["viktor"]                              # no script imported: nothing to count
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=10, text_hash="x")
    late = dict(take([(0.5, 1.5)], start_frame=1049), files={})          # runs past the cut
    late["transcript"]["lines"] = [{"element": 4, "speaker": "VIKTOR", "text": "Leave it on the table.", "start": 0.5, "end": 1.5, "matched": 0.9}]
    near = dict(take([(0.1, 1.0)]), id="a2", name="near.wav", files={})  # starts 0.1 s after the cut: a note
    mira = dict(take([(0.5, 1.0)], name="Mira"), id="a3", name="mira.wav", files={})
    mira["transcript"]["lines"] = [{"element": 6, "speaker": "MIRA", "text": "Which one?", "start": 0.5, "end": 1.0, "matched": 1.0}]
    voice = {"kind": "synthetic", "provider": "", "voice_id": "", "recordings": [], "notes": ""}
    files = dict(files_at(p), **{"characters/viktor/character.json": store.put_bytes(json.dumps({"name": "Viktor", "aliases": ["Vik"], "voice": voice}).encode()),
                                 "characters/mira/character.json": store.put_bytes(json.dumps({"name": "Mira"}).encode()),
                                 "scenes/sh010/performance.json": store.put_bytes(json.dumps({"items": [late, near, mira]}).encode()),
                                 "scenes/sh010/sh010.blend": store.put_bytes(b"sh010")})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    p.refresh_from_db()
    DerivedFile.objects.create(project=p, source_hash=scene_source(scene_inputs(files_at(p), "sh010")), kind="sheet",
                               blob=store.put_bytes(json.dumps(dict(SHEET, characters=[], libraries=[])).encode()))
    import production.dialogue as dialogue
    reads = []
    real = dialogue.current_sheet
    monkeypatch.setattr(dialogue, "current_sheet", lambda *a: reads.append(a[-1]) or real(*a))
    got = items()
    assert reads == ["sh010"]                                            # once for the whole list, not per character
    v, m = got["viktor"], got["mira"]
    assert v["dialogue"] == {"lines": 4, "recorded": 1, "takes": 2, "takes_off": 1, "takes_near": 1, "no_lip_sync": 2}
    assert m["dialogue"] == {"lines": 1, "recorded": 1, "takes": 1, "takes_off": 0, "takes_near": 0, "no_lip_sync": 1}
    assert v["voice"]["kind"] == "synthetic" and v["voice_status"]["missing"] == ["a provider", "a voice id"]
    assert m["voice"] is None and m["voice_status"] == {"ready": False, "missing": ["a voice"]}
    # the same numbers as each character's own Dialogue panel
    for slug, e in got.items():
        if e.get("dialogue"):
            d = c.get(f"/api/projects/poc/characters/{slug}/dialogue/").json()
            assert e["dialogue"]["lines"] == d["counts"]["lines"] and e["dialogue"]["recorded"] == d["counts"]["recorded"]
            assert e["dialogue"]["takes"] == len(d["takes"])


def test_the_board_says_how_many_of_each_shots_lines_are_recorded(setup, store, monkeypatch):
    """Board: each shot's lines and how many have a recorded take, from the Dialogue panel's own pass (every character
    at once, no Scene sheet read)."""
    c, p, u = setup
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=6, text_hash="x")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=1, slug="sc01_sh020", start=7, end=10, text_hash="y")
    from changes.models import Changeset, ChangesetItem
    from jobs.models import Job
    j = Job.objects.create(project=p, type="perf.apply", target="scenes/sh010", status="done")
    ChangesetItem.objects.create(changeset=Changeset.objects.create(project=p, job=j, target="scenes/sh010"),
                                 path="scenes/sh010/sh010.blend", old_hash="a", new_hash="b", state="approved")
    heard = lambda t, el, who="VIKTOR": dict(t, files={}, transcript=dict(t["transcript"], lines=[{"element": el, "speaker": who, "text": "x", "start": 0.5, "end": 1.0, "matched": 0.9}]))
    viktor = heard(take([(0.5, 1.0)], applied=[{"job": j.id, "start_frame": 1}]), 4)        # lip synced
    mira = heard(dict(take([(0.5, 1.0)], name="Mira"), id="a2", name="mira.wav"), 6, "MIRA")
    red = heard(dict(take([(0.5, 1.0)]), id="a3", name="red.wav"), 9)
    files = dict(files_at(p), **{"characters/viktor/character.json": store.put_bytes(json.dumps({"name": "Viktor"}).encode()),
                                 "characters/mira/character.json": store.put_bytes(json.dumps({"name": "Mira"}).encode()),
                                 "scenes/sh010/performance.json": store.put_bytes(json.dumps({"items": [viktor, mira]}).encode()),
                                 "scenes/sc01_sh020/sc01_sh020.blend": store.put_bytes(b"sh020"),
                                 "scenes/sc01_sh020/performance.json": store.put_bytes(json.dumps({"items": [red]}).encode())})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    import production.dialogue as dialogue
    monkeypatch.setattr(dialogue, "current_sheet", lambda *a: (_ for _ in ()).throw(AssertionError("no sheet needed")))
    b = c.get("/api/projects/poc/board/").json()
    shots = {s["slug"]: s for s in b["shots"]}
    # Viktor's and Mira's lines, both heard; only Viktor's lip synced
    assert shots["sh010"]["dialogue"] == {"lines": 2, "recorded": 2, "lip_synced": 1, "to_lip_sync": 1, "off_voice": 0, "by_character": {
        "Viktor": {"lines": 1, "recorded": 1, "lip_synced": 1, "to_lip_sync": 0, "off_voice": 0},
        "Mira": {"lines": 1, "recorded": 1, "lip_synced": 0, "to_lip_sync": 1, "off_voice": 0}}}
    assert shots["sc01_sh020"]["dialogue"] == {"lines": 2, "recorded": 1, "lip_synced": 0, "to_lip_sync": 1, "off_voice": 0,   # "The red one." but not "Please."
                                               "by_character": {"Viktor": {"lines": 2, "recorded": 1, "lip_synced": 0, "to_lip_sync": 1, "off_voice": 0}}}
    assert b["counts"]["lines"] == 4 and b["counts"]["lines_recorded"] == 3 and b["counts"]["lines_lip_synced"] == 1
    assert b["counts"]["lines_off_voice"] == 0
    # Viktor's lip sync checked against his take's voice: its mouth doesn't follow it
    ChangesetItem.objects.filter(changeset__job=j).update(checks={"lipsync": {"voice": {
        "from": "audio", "ok": False, "issues": [{"kind": "mouth_shut_loud", "text": "mouth shut on a loud sound, frames 12–20 (0.38 s)"}]}}})
    b = c.get("/api/projects/poc/board/").json()
    sh = {s["slug"]: s for s in b["shots"]}["sh010"]["dialogue"]
    assert sh["off_voice"] == 1 and sh["by_character"]["Viktor"]["off_voice"] == 1 and sh["by_character"]["Mira"]["off_voice"] == 0
    assert b["counts"]["lines_off_voice"] == 1
    # a shot with no dialogue says nothing
    Shot.objects.filter(slug="sh010").update(start=0, end=1)
    assert {s["slug"]: s for s in c.get("/api/projects/poc/board/").json()["shots"]}["sh010"]["dialogue"] is None


def test_each_takes_lip_sync_on_the_dialogue_panel_and_the_list(setup, store):
    """Each take's lip sync from its last application: none, applying (a job running), waiting for you, approved,
    rejected; the Characters list counts the takes with none approved or on its way."""
    from changes.models import Changeset, ChangesetItem
    from jobs.models import Job
    c, p, u = setup
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=10, text_hash="x")

    def applied_job(state, status="done"):
        j = Job.objects.create(project=p, type="perf.apply", target="scenes/sh010", status=status)
        cs = Changeset.objects.create(project=p, job=j, target="scenes/sh010")
        ChangesetItem.objects.create(changeset=cs, path="scenes/sh010/sh010.blend", old_hash="a", new_hash="b", state=state)
        return {"job": j.id, "start_frame": 1010, "frames": 48}

    rejected, approved = applied_job("rejected"), applied_job("approved")
    takes = {
        "none": dict(take([(0.5, 1.0)]), id="t1"),
        "approved": dict(take([(0.5, 1.0)], applied=[rejected, approved]), id="t2"),     # the last application counts
        "rejected": dict(take([(0.5, 1.0)], applied=[rejected]), id="t3"),
        "pending": dict(take([(0.5, 1.0)], applied=[applied_job("pending")]), id="t4"),
        "applying": dict(take([(0.5, 1.0)], applied=[approved]), id="t5"),               # applied again: a job running
    }
    for i, t in enumerate(takes.values()):
        t["name"] = f"{t['id']}.wav"
        t["transcript"]["lines"] = [{"element": 4, "speaker": "VIKTOR", "text": "", "start": 0.5, "end": 1.0, "matched": 0.9}] if i == 0 else []
    Job.objects.create(project=p, type="perf.apply", target="scenes/sh010", status="running", params={"shot": "sh010", "item": "t5"})
    files = dict(files_at(p), **{"characters/viktor/character.json": store.put_bytes(json.dumps({"name": "Viktor"}).encode()),
                                 "scenes/sh010/performance.json": store.put_bytes(json.dumps({"items": list(takes.values())}).encode())})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    got = {t["item"]: t["lip_sync"] for t in c.get("/api/projects/poc/characters/viktor/dialogue/").json()["takes"]}
    assert got == {"t1": {"state": "none", "start_frame": None}, "t2": {"state": "approved", "start_frame": 1010},
                   "t3": {"state": "rejected", "start_frame": 1010}, "t4": {"state": "pending", "start_frame": 1010},
                   "t5": {"state": "applying", "start_frame": 1010}}
    v = next(i for i in c.get("/api/projects/poc/characters/").json()["items"] if i["slug"] == "viktor")
    assert v["dialogue"]["takes"] == 5 and v["dialogue"]["no_lip_sync"] == 2           # none and rejected
    # a lip sync checked against the take's voice says how it reads
    shut = {"kind": "mouth_shut_loud", "text": "mouth shut on a loud sound, frames 1030–1040 (0.46 s)"}
    ChangesetItem.objects.filter(changeset__job_id=takes["pending"]["applied"][0]["job"]).update(
        checks={"lipsync": {"voice": {"from": "audio", "ok": False, "issues": [shut], "summary": shut["text"]}}})
    ChangesetItem.objects.filter(changeset__job_id=approved["job"]).update(
        checks={"lipsync": {"voice": {"from": "words", "ok": True, "issues": [], "summary": "in sync"}}})
    got = {t["item"]: t["lip_sync"] for t in c.get("/api/projects/poc/characters/viktor/dialogue/").json()["takes"]}
    assert got["t4"]["voice"] == {"ok": False, "from": "audio", "issues": 1, "first": shut["text"], "skipped": None}
    assert got["t2"]["voice"]["ok"] and "voice" not in got["t5"] and "voice" not in got["t1"]   # t5 is being redone


def test_lip_sync_every_take_that_has_none(setup, spawned, store):
    """The Dialogue panel's "Lip sync N takes": one perf.apply per take with a transcript and no lip sync approved or
    on its way, at the take's start frame, each a change to approve; the others skipped with why."""
    from changes.models import Changeset, ChangesetItem
    from jobs.models import Job
    from .test_performance import prepared
    c, p, u = setup
    prepared(c, store)
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=10, text_hash="x")

    def applied(state):
        j = Job.objects.create(project=p, type="perf.apply", target="scenes/sh010", status="done")
        ChangesetItem.objects.create(changeset=Changeset.objects.create(project=p, job=j, target="scenes/sh010"),
                                     path="scenes/sh010/sh010.blend", old_hash="a", new_hash="b", state=state)
        return [{"job": j.id, "start_frame": 30, "frames": 24}]

    def mk(id_, start, **kw):
        t = dict(take([(0.5, 1.0)], start_frame=start, **kw), id=id_, name=f"{id_}.wav", character="CHAR • Viktor",
                 files={"source": f"scenes/sh010/performance/audio/{id_}/{id_}.wav"})
        if t["transcript"]:
            t["transcript"]["lines"] = [{"element": 4, "speaker": "VIKTOR", "text": "", "start": 0.5, "end": 1.0, "matched": 0.9}]
        return t

    items = [mk("t1", 12), mk("t2", 1, transcript=False), mk("t3", 30, applied=applied("approved")), mk("t4", 40, applied=applied("rejected"))]
    files = dict(files_at(p), **{"characters/viktor/character.json": store.put_bytes(json.dumps({"name": "Viktor"}).encode()),
                                 "scenes/sh010/performance.json": store.put_bytes(json.dumps({"items": items}).encode()),
                                 **{t["files"]["source"]: store.put_bytes(b"RIFF") for t in items}})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    url = "/api/projects/poc/characters/viktor/dialogue/lipsync/"
    assert c.post(url, {"takes": []}, format="json").status_code == 400
    assert c.post("/api/projects/poc/characters/nobody/dialogue/lipsync/", {"takes": [{"shot": "sh010", "item": "t1"}]}, format="json").status_code == 404
    r = c.post(url, {"takes": [{"shot": "sh010", "item": i} for i in ("t1", "t2", "t3", "t4", "zz")]}, format="json")
    assert r.status_code == 201, r.json()
    assert [(x["item"]) for x in r.json()["started"]] == ["t1", "t4"]
    assert {x["item"]: x["why"] for x in r.json()["skipped"]} == {"t2": "no transcript yet", "t3": "already lip synced",
                                                                   "zz": "not one of this character's takes"}
    calls = [x for x in spawned if x["fn"] == "perf_apply"]
    assert [(x["kind"], x["start_frame"]) for x in calls] == [("lipsync", 12), ("lipsync", 40)]
    d = c.get("/api/projects/poc/characters/viktor/dialogue/").json()
    assert {t["item"]: t["lip_sync"]["state"] for t in d["takes"]} == {"t1": "applying", "t2": "none", "t3": "approved", "t4": "applying"}
    assert d["lip_sync_each_usd"] is None                                   # no lip sync has finished yet
    # again: nothing left to start
    r = c.post(url, {"takes": [{"shot": "sh010", "item": "t1"}]}, format="json")
    assert r.status_code == 200 and r.json()["started"] == [] and r.json()["skipped"][0]["why"] == "already lip syncing"
    # once lip syncs have finished, what one cost (the median estimate of the last ten)
    import datetime as dt
    from django.utils import timezone
    now = timezone.now()
    for minutes in (1, 2, 30):
        Job.objects.create(project=p, type="perf.apply", target="scenes/sh010", status="done",
                           started=now - dt.timedelta(minutes=minutes), finished=now)
    from projects import settings as ps
    each = c.get("/api/projects/poc/characters/viktor/dialogue/").json()["lip_sync_each_usd"]
    assert each == round(2 / 60 * 4 * ps.get(p, "cpu_usd_per_core_hour"), 4)
    # "Lip sync again": only a take whose lip sync doesn't follow its voice is redone
    t3 = ChangesetItem.objects.get(changeset__job_id=items[2]["applied"][0]["job"])
    again = lambda: c.post(url, {"takes": [{"shot": "sh010", "item": "t3"}], "again": True}, format="json")
    r = again()
    assert r.status_code == 200 and r.json()["skipped"] == [{"shot": "sh010", "item": "t3", "why": "its lip sync follows the voice"}]
    t3.checks = {"lipsync": {"voice": {"from": "audio", "ok": False, "issues": [{"kind": "mouth_shut_loud", "text": "mouth shut on a loud sound, frames 40–52 (0.54 s)"}]}}}
    t3.save(update_fields=["checks"])
    r = again()
    assert r.status_code == 201 and [x["item"] for x in r.json()["started"]] == ["t3"], r.json()
    assert [x["start_frame"] for x in spawned if x["fn"] == "perf_apply"][-1] == 30           # at its start frame
    r = c.post(url, {"takes": [{"shot": "sh010", "item": "t2"}], "again": True}, format="json")
    assert r.json()["skipped"][0]["why"] == "no transcript yet"
