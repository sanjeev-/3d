"""Dialogue that doesn't fit its shot: a recorded take's speech against the shot's frames (timing.py). Report only."""
import json

from dolly_core.scenes import scene_inputs, scene_source
from production.models import DerivedFile, Shot
from production.timing import fit, shot_issues, speech_span, take_start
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
                       "take": "take.wav", "message": "Viktor's take runs 4.2 s; sh010 is 3.0 s."}]      # Mira's fits
    dl = c.get("/api/projects/poc/characters/viktor/dialogue/").json()
    first = dl["lines"][0]
    assert first["takes"][0]["fit"] == {"state": "too_long", "message": "Viktor's take runs 4.2 s; sh010 is 3.0 s."}
    assert first["takes"][1]["fit"] == {"state": "untimed", "message": None}
    assert dl["timing"] == [{"shot": "sh010", "item": "a1", "name": "take.wav", "state": "too_long",
                             "message": "Viktor's take runs 4.2 s; sh010 is 3.0 s."}]    # once, though it's on every line of the shot
