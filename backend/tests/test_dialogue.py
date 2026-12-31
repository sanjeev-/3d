"""A character's dialogue: lines in script order, the shot each falls in, the voice, and recorded takes."""
import json

from dolly_core.screenplay.model import Element, Scene, Screenplay
from production.models import Shot
from projects.revisions import commit, files_at
from screenplay.services import record_import

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)

E = Element


def script():
    s1 = Scene("INT. LOUNGE - NIGHT", [E("scene_heading", "INT. LOUNGE - NIGHT"), E("action", "Viktor waits."),
                                       E("character", "VIKTOR"), E("parenthetical", "(quietly)"), E("dialogue", "Leave it on the table."),
                                       E("character", "MIRA"), E("dialogue", "Which one?"),
                                       E("shot", "CLOSE ON VIKTOR"),
                                       E("character", "VIKTOR (CONT'D)"), E("dialogue", "The red one."), E("dialogue", "Please.")])
    s2 = Scene("EXT. STREET - DAY", [E("scene_heading", "EXT. STREET - DAY"), E("character", "VIK (V.O.)"), E("dialogue", "I knew."),
                                     E("action", "Rain."), E("dialogue", "Not a line of his")])
    return Screenplay(title="T", scenes=[s1, s2])


def test_a_characters_lines_shots_voice_and_takes(setup, store):
    c, p, u = setup
    assert c.get("/api/projects/poc/characters/nobody/dialogue/").status_code == 404
    d = c.get("/api/projects/poc/characters/viktor/dialogue/").json()
    assert d["imported"] is False and d["lines"] == [] and d["voice_status"] == {"ready": False, "missing": ["a voice"]}
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1, sc2 = imp.scenes.order_by("order")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=6, text_hash="x")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=1, slug="sc01_sh020", start=7, end=10, text_hash="y")
    files = files_at(p)
    spec = {"name": "Viktor", "aliases": ["Vik"], "voice": {"kind": "recorded", "provider": "", "voice_id": "", "recordings": [], "notes": ""}}
    perf = {"items": [
        {"id": "a1", "kind": "audio", "name": "take1.wav", "character": "CHAR • Viktor", "character_name": "Viktor", "start_frame": 1,
         "files": {}, "info": {}, "transcript": {"words": [], "duration": 2, "lines": [{"element": 4, "speaker": "VIKTOR", "text": "Leave it on the table.",
                                                                                     "start": 0.2, "end": 1.4, "matched": 0.9}]}},
        {"id": "a2", "kind": "audio", "name": "mira.wav", "character": "CHAR • Mira", "character_name": "Mira", "start_frame": 1,
         "files": {}, "info": {}, "transcript": None},
        {"id": "a3", "kind": "audio", "name": "untimed.wav", "character": "CHAR • Viktor", "character_name": "Viktor", "start_frame": 1,
         "files": {}, "info": {}, "transcript": None}]}
    files.update({"characters/viktor/character.json": store.put_bytes(json.dumps(spec).encode()),
                  "scenes/sh010/performance.json": store.put_bytes(json.dumps(perf).encode())})
    commit(p, files, "spec + takes", "t", p.head_revision, store=store)
    d = c.get("/api/projects/poc/characters/viktor/dialogue/").json()
    assert [l["text"] for l in d["lines"]] == ["Leave it on the table.", "The red one.", "Please.", "I knew."]
    first, red, please, knew = d["lines"]
    assert first["parenthetical"] == "(quietly)" and first["cue"] == "VIKTOR" and first["scene_number"] == 1
    assert first["shot"] == {"slug": "sh010", "title": "", "has_file": True, "seconds": 2.0, "timed": False}   # the script's estimate
    assert first["before"] is None and red["before"] == {"cue": "MIRA", "text": "Which one?"}     # the line it answers
    assert please["before"] is None and knew["before"] is None                                  # his own line just before
    assert first["takes"] == [{"item": "a1", "name": "take1.wav", "transcribed": True, "heard": 0.9, "start": 0.2,
                               "fit": {"state": "no_sheet", "message": None}},          # sh010 isn't prepared: no frames to fit
                              {"item": "a3", "name": "untimed.wav", "transcribed": False, "heard": 0.0, "start": None,
                               "fit": {"state": "untimed", "message": None}}]
    assert red["shot"]["slug"] == "sc01_sh020" and red["shot"]["has_file"] is False and red["takes"] == []
    assert please["parenthetical"] == "" and please["cue"] == "VIKTOR (CONT'D)"
    assert knew["shot"] is None and knew["extension"] == "VO" and knew["heading"] == "EXT. STREET - DAY"   # matched by alias
    assert d["timing"] == []
    assert d["counts"] == {"lines": 4, "scenes": 2, "in_shots": 3, "with_file": 1, "recorded": 1}
    assert d["voice"]["kind"] == "recorded" and d["voice_status"]["missing"] == ["a recording"]
    mira = c.get("/api/projects/poc/characters/viktor/dialogue/")      # Mira's take never counts for Viktor
    assert all(t["item"] != "a2" for l in mira.json()["lines"] for t in l["takes"])


def test_a_scenes_lines_for_its_recording_sheet(setup, store):
    """A scene's recording sheet: every line in it, whoever speaks it (a cue with no character yet included), in script
    order, with its shot and whether a take was heard on it."""
    c, p, u = setup
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1, sc2 = imp.scenes.order_by("order")
    assert c.get("/api/projects/poc/script-scenes/00000000-0000-0000-0000-000000000000/dialogue/").status_code == 404
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=6, text_hash="x")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=1, slug="sc01_sh020", start=7, end=10, text_hash="y")
    take = {"id": "a1", "kind": "audio", "name": "take1.wav", "character": "CHAR • Viktor", "character_name": "Viktor", "start_frame": 1,
            "files": {}, "info": {}, "transcript": {"words": [], "duration": 2, "lines": [{"element": 4, "speaker": "VIKTOR",
                                                                                           "text": "Leave it on the table.", "start": 0.2, "end": 1.4, "matched": 0.9}]}}
    files = dict(files_at(p), **{"characters/viktor/character.json": store.put_bytes(json.dumps({"name": "Viktor", "aliases": ["Vik"]}).encode()),
                                 "scenes/sh010/performance.json": store.put_bytes(json.dumps({"items": [take]}).encode())})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    d = c.get(f"/api/projects/poc/script-scenes/{sc1.dolly_id}/dialogue/").json()
    assert d["scene"] == {"id": str(sc1.dolly_id), "number": 1, "heading": "INT. LOUNGE - NIGHT"} and d["imported"]
    assert [(l["character"]["name"], l["text"]) for l in d["lines"]] == [
        ("Viktor", "Leave it on the table."), ("Mira", "Which one?"), ("Viktor", "The red one."), ("Viktor", "Please.")]
    viktor, mira, red, _ = d["lines"]
    assert viktor["character"]["slug"] == "viktor" and mira["character"]["slug"] is None     # Mira has no character yet
    assert viktor["takes"][0]["heard"] == 0.9 and mira["takes"] == [] and mira["shot"]["slug"] == "sh010"
    assert red["before"] == {"cue": "MIRA", "text": "Which one?"} and mira["before"] == {"cue": "VIKTOR", "text": "Leave it on the table."}
    assert d["counts"] == {"lines": 4, "recorded": 1, "characters": 2}
    d2 = c.get(f"/api/projects/poc/script-scenes/{sc2.dolly_id}/dialogue/").json()
    assert [l["text"] for l in d2["lines"]] == ["I knew."] and d2["lines"][0]["character"]["slug"] == "viktor"   # by alias


def test_what_changed_dialogue_recorded(setup, store):
    """Takes added to shots in the window, by character, from the revisions' performance.json before and after;
    with each character's lines recorded at the window's start and end. A take from before the window isn't new."""
    import datetime as dt
    from django.utils import timezone
    from projects.models import Revision
    c, p, u = setup
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1, _ = imp.scenes.order_by("order")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=6, text_hash="x")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=1, slug="sc01_sh020", start=7, end=10, text_hash="y")

    def take(id_, who, element=None):
        lines = [{"element": element, "speaker": who.upper(), "text": "", "start": 0.1, "end": 1, "matched": 0.9}] if element else []
        return {"id": id_, "kind": "audio", "name": f"{id_}.wav", "character": f"CHAR • {who}", "character_name": who, "start_frame": 1,
                "files": {}, "info": {}, "transcript": {"words": [], "duration": 1, "lines": lines} if element else None}

    def put(message, **perf):
        p.refresh_from_db()
        files = files_at(p)
        files.update({f"scenes/{shot}/performance.json": store.put_bytes(json.dumps({"items": items}).encode()) for shot, items in perf.items()})
        if message == "setup":
            files.update({"characters/viktor/character.json": store.put_bytes(json.dumps({"name": "Viktor", "aliases": ["Vik"]}).encode()),
                          "characters/mira/character.json": store.put_bytes(b'{"name": "Mira"}'),
                          "scenes/sc01_sh020/sc01_sh020.blend": store.put_bytes(b"scene 2")})
        commit(p, files, message, "t", p.head_revision, store=store)

    put("setup", sh010=[take("a1", "Viktor", 4)])                       # before the window: already recorded
    Revision.objects.filter(project=p).update(created=timezone.now() - dt.timedelta(days=3))
    assert c.get("/api/projects/poc/activity/").json()["dialogue"] == []
    put("takes", sh010=[take("a1", "Viktor", 4), take("a3", "Viktor"), take("a2", "Mira", 6)])
    put("more takes", sc01_sh020=[take("a4", "Viktor", 9), take("g1", "Ghost")])
    put("an edit with no takes")
    d = c.get("/api/projects/poc/activity/").json()
    rows = {r["character"]["name"]: r for r in d["dialogue"]}
    v, m, g = rows["Viktor"], rows["Mira"], rows["Ghost"]
    assert v["character"]["slug"] == "viktor" and v["takes"] == 2 and v["shots"] == ["sh010", "sc01_sh020"]
    assert (v["recorded_before"], v["recorded"], v["lines"]) == (1, 2, 4)
    assert m["takes"] == 1 and m["shots"] == ["sh010"] and (m["recorded_before"], m["recorded"], m["lines"]) == (0, 1, 1)
    assert g["character"]["slug"] is None and g["takes"] == 1 and g["lines"] is None     # not a character in the project
    assert d["dialogue"][-1]["character"]["name"] == "Mira"                              # the latest first
    assert d["counts"]["dialogue"] == 4
    # a week's window holds the first take too
    v = next(r for r in c.get("/api/projects/poc/activity/?hours=168").json()["dialogue"] if r["character"]["name"] == "Viktor")
    assert v["takes"] == 3 and v["recorded_before"] == 0
