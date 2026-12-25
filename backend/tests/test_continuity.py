"""Continuity checks across a scene's shots, from their Scene sheets and the script. Report only."""
import json

import pytest

from dolly_core.scenes import scene_inputs, scene_source
from production.continuity import on_screen_speakers, project_path, time_in
from production.models import DerivedFile, Shot
from projects.revisions import commit, files_at

from .test_production import SCRIV, setup, spawned, store  # noqa: F401  (fixtures)
from .test_shots import scene1  # noqa: F401

pytestmark = pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")

LINKED = {"name": "Viktor", "collection": "CHAR • Viktor", "source": "override", "library": "//../../characters/viktor/viktor.blend"}
LOCAL = {"name": "Viktor", "collection": "Viktor", "source": "local", "library": None}


def test_helpers():
    assert project_path("//../../characters/viktor/viktor.blend") == "characters/viktor/viktor.blend"
    assert time_in("settings/lounge/lounge_day.blend") == "DAY" and time_in("settings/lounge/lounge.blend") is None
    assert on_screen_speakers([{"type": "character", "text": "VIKTOR (O.S.)"}, {"type": "character", "text": "MIRA (CONT'D)"}]) == ["MIRA"]


def test_continuity_across_a_scenes_shots(scene1, store):
    c, p, sid = scene1
    p.refresh_from_db()
    files = files_at(p)
    sheets = {  # A: Viktor linked · B: a local copy, and the day version of the set · C: no Viktor · D: linked again
        "sc01_sh010": [LINKED], "sc01_sh020": [LOCAL], "sc01_sh030": [], "sc01_sh040": [LINKED],
    }
    libs = {"sc01_sh020": ["//../../settings/lounge/lounge_day.blend"]}
    for i, slug in enumerate(sheets):
        Shot.objects.create(project=p, scene_id=sid, order=i, slug=slug, start=i * 2, end=i * 2 + 1, text_hash="x", status="approved")
        files[f"scenes/{slug}/{slug}.blend"] = store.put_bytes(slug.encode())
    Shot.objects.create(project=p, scene_id=sid, order=9, slug="sc01_sh090", start=8, end=9, text_hash="x")    # no file: unchecked
    commit(p, files, "shots", "t", expected_parent=p.head_revision, store=store)
    p.refresh_from_db()
    files = files_at(p)
    for slug, chars in sheets.items():
        sheet = {"characters": chars, "libraries": libs.get(slug, ["//../../settings/lounge/lounge.blend"])}
        DerivedFile.objects.create(project=p, source_hash=scene_source(scene_inputs(files, slug)), kind="sheet",
                                   blob=store.put_bytes(json.dumps(sheet).encode()))
    d = c.get("/api/projects/poc/continuity/").json()
    sc = next(s for s in d["scenes"] if s["id"] == sid)
    assert sc["checked"] == list(sheets) and sc["unchecked"] == [{"shot": "sc01_sh090", "why": "no shot file"}]
    kinds = {(i["kind"], tuple(i["shots"])) for i in sc["issues"]}
    assert ("wardrobe", ("sc01_sh010", "sc01_sh020")) in kinds
    assert ("time_of_day", ("sc01_sh020",)) in kinds
    gap = [i for i in sc["issues"] if i["kind"] in ("gap", "missing") and "sc01_sh030" in i["shots"] and i["character"] == "Viktor"]
    assert gap, sc["issues"]
    assert all(i["severity"] in ("warning", "note") for i in sc["issues"])
    assert [i["severity"] for i in sc["issues"]] == sorted((i["severity"] for i in sc["issues"]), key=["warning", "note"].index)
    only = c.get(f"/api/projects/poc/continuity/?scene={sid}").json()
    assert [s["id"] for s in only["scenes"]] == [sid] and only["issues"] == len(sc["issues"])


# ---------- screen direction ----------
from dolly_core.camera import look_at_euler  # noqa: E402

from production.continuity import camera_setups, crossings, screen_x  # noqa: E402

VIKTOR_AT, MIRA_AT = [-1.0, 0.0, 0.0], [1.0, 0.0, 0.0]


def cam(name, at, active=False):
    return {"name": name, "location": at, "rotation_euler": look_at_euler(at, [0, 0, 1.3]), "lens": 35.0,
            "sensor_width": 36.0, "active": active}


FRONT, FRONT_RIGHT, BEHIND = cam("CAM_A", [0, -6, 1.5]), cam("CAM_B", [2.5, -6, 1.5]), cam("CAM_C", [0, 6, 1.5])


def two_shot(*cams, chars=None):
    return {"resolution": [1920, 804], "cameras": list(cams),
            "shots": [{"camera": c["name"], "start": 1 + 24 * i, "end": 24 * (i + 1)} for i, c in enumerate(cams)],
            "characters": chars if chars is not None else [dict(LINKED, mark=VIKTOR_AT),
                                                           {"name": "Mira", "source": "local", "library": None, "mark": MIRA_AT}]}


def test_who_is_on_which_side_of_frame():
    canon = lambda n: n
    s = two_shot(FRONT)
    assert [c["name"] for c in camera_setups(s)] == ["CAM_A"]
    x = screen_x(s, FRONT, canon)
    assert x["Viktor"] < 0 < x["Mira"]                                   # from the front: Viktor on the left
    y = screen_x(s, BEHIND, canon)
    assert y["Viktor"] > 0 > y["Mira"]
    off = cam("CAM_D", [0, -6, 1.5])
    off["rotation_euler"] = look_at_euler(off["location"], [8, 0, 1.3])   # looking well off to the right
    assert "Viktor" not in screen_x(s, off, canon)                       # out of frame: no side
    assert camera_setups({"cameras": [dict(FRONT, active=True), BEHIND], "shots": []}) == [dict(FRONT, active=True)]


def test_a_cut_that_swaps_two_characters_is_named_and_one_that_doesnt_isnt():
    canon = lambda n: n
    s = two_shot(FRONT, FRONT_RIGHT, BEHIND)
    a, b, c = (("sh010 (%s)" % k["name"], screen_x(s, k, canon)) for k in (FRONT, FRONT_RIGHT, BEHIND))
    assert crossings(a, b) == []                                         # same side of the line
    x = crossings(b, c)
    assert len(x) == 1 and x[0]["pair"] == ["Mira", "Viktor"]
    assert x[0]["message"] == ("Mira is screen right of Viktor in sh010 (CAM_B) and screen left in sh010 (CAM_C): "
                               "the camera crosses the line between them.")
    # one character in frame, or two standing in line with the lens: no sides to swap
    alone = two_shot(FRONT, BEHIND, chars=[dict(LINKED, mark=VIKTOR_AT)])
    assert crossings(("a", screen_x(alone, FRONT, canon)), ("b", screen_x(alone, BEHIND, canon))) == []
    lined = two_shot(FRONT, BEHIND, chars=[dict(LINKED, mark=[0, -1, 0]), {"name": "Mira", "mark": [0, 1, 0]}])
    assert crossings(("a", screen_x(lined, FRONT, canon)), ("b", screen_x(lined, BEHIND, canon))) == []


def test_screen_direction_across_a_scenes_shots(scene1, store):
    """sh010 cuts from the front to front-right (same side), sh020 is from behind (crossed), sh030 has no cameras."""
    c, p, sid = scene1
    p.refresh_from_db()
    files = files_at(p)
    sheets = {"sc01_sh010": two_shot(FRONT, FRONT_RIGHT), "sc01_sh020": two_shot(BEHIND),
              "sc01_sh030": dict(two_shot(), cameras=[], shots=[])}
    for i, slug in enumerate(sheets):
        Shot.objects.create(project=p, scene_id=sid, order=i, slug=slug, start=i * 2, end=i * 2 + 1, text_hash="x", status="approved")
        files[f"scenes/{slug}/{slug}.blend"] = store.put_bytes(slug.encode())
    commit(p, files, "shots", "t", expected_parent=p.head_revision, store=store)
    p.refresh_from_db()
    files = files_at(p)
    for slug, sheet in sheets.items():
        DerivedFile.objects.create(project=p, source_hash=scene_source(scene_inputs(files, slug)), kind="sheet",
                                   blob=store.put_bytes(json.dumps(sheet).encode()))
    sc = next(s for s in c.get("/api/projects/poc/continuity/").json()["scenes"] if s["id"] == sid)
    sd = [i for i in sc["issues"] if i["kind"] == "screen_direction"]
    assert len(sd) == 1, sc["issues"]
    assert sd[0]["shots"] == ["sc01_sh010", "sc01_sh020"] and sd[0]["character"] == "Mira and Viktor"
    assert sd[0]["severity"] == "warning"
    assert "in sc01_sh010 (CAM_B) and screen left in sc01_sh020: the camera crosses the line" in sd[0]["message"]
