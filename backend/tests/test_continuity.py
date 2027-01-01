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


# ---------- positions ----------
from production.continuity import mark_moves, may_travel  # noqa: E402

LOUNGE = ["//../../settings/lounge/lounge.blend"]
WALK = {"kind": "nla", "track": "NlaTrack", "name": "walk", "action": "walk", "range": [1, 96], "muted": False}
POSE = {"kind": "action", "name": "sit", "range": [1, 1]}


def at(name, mark, *clips):
    return {"name": name, "source": "local", "library": None, "mark": mark, "clips": list(clips)}


def placed(*chars, libs=LOUNGE):
    return {"libraries": libs, "characters": list(chars)}


def test_what_could_walk_a_character_there():
    assert not may_travel(at("Viktor", [0, 0, 0]))
    assert not may_travel(at("Viktor", [0, 0, 0], POSE))                  # a held pose
    assert not may_travel(at("Viktor", [0, 0, 0], dict(WALK, muted=True)))
    assert may_travel(at("Viktor", [0, 0, 0], WALK))
    assert may_travel(at("Viktor", [0, 0, 0], {"kind": "action", "name": "take", "range": None}))   # unknown: may
    assert not may_travel(at("Viktor", [0, 0, 0], dict(WALK, moves=False)))   # a sheet that knows it doesn't
    assert may_travel(at("Viktor", [0, 0, 0], dict(POSE, moves=True)))


def test_a_mark_that_moves_between_shots_is_noted():
    still = placed(at("Viktor", [1.0, 2.0, 0.0]), at("Mira", [-1.0, 0.0, 0.0]))
    near = placed(at("Viktor", [1.3, 2.2, 0.0]), at("Mira", [-1.0, 0.0, 0.0]))       # 0.36 m: within the mark
    far = placed(at("Viktor", [2.2, 2.0, 0.4]), at("Mira", [-1.0, 0.0, 0.0]))        # 1.2 m across the floor
    assert mark_moves(("sh010", still), ("sh020", still)) == []
    assert mark_moves(("sh010", still), ("sh020", near)) == []
    x = mark_moves(("sh010", still), ("sh020", far))
    assert x == [{"character": "Viktor", "distance": 1.2, "message": "Viktor's mark moves 1.2 m between sh010 and sh020."}]
    walked = placed(at("Viktor", [2.2, 2.0, 0.0], WALK))
    assert mark_moves(("sh010", still), ("sh020", walked)) == []           # a walk in the shot explains it
    assert mark_moves(("sh010", placed(at("Viktor", [1.0, 2.0, 0.0], WALK))), ("sh020", far)) == []
    other_set = placed(at("Viktor", [2.2, 2.0, 0.0]), libs=["//../../settings/street/street.blend"])
    assert mark_moves(("sh010", still), ("sh020", other_set)) == []         # another set: marks don't compare
    assert mark_moves(("sh010", placed(at("Viktor", [1, 2, 0]), libs=[])), ("sh020", placed(at("Viktor", [5, 2, 0]), libs=[]))) == []
    only_one = placed(at("Mira", [-1.0, 0.0, 0.0]))
    assert mark_moves(("sh010", still), ("sh020", only_one)) == []          # Viktor in one shot only


def test_positions_across_a_scenes_shots(scene1, store):
    """sh010 → sh020: Viktor jumps 1.2 m (noted); sh020 → sh030: he walks back (explained); Mira only in sh030."""
    c, p, sid = scene1
    p.refresh_from_db()
    files = files_at(p)
    viktor = lambda mark, *clips: dict(LINKED, mark=mark, clips=list(clips))
    sheets = {"sc01_sh010": placed(viktor([1.0, 2.0, 0.0])), "sc01_sh020": placed(viktor([2.2, 2.0, 0.0])),
              "sc01_sh030": placed(viktor([1.0, 2.0, 0.0], WALK), at("Mira", [-1.0, 0.0, 0.0]))}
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
    pos = [{k: v for k, v in i.items() if k != "new"} for i in sc["issues"] if i["kind"] == "position"]   # (new: the Board's tag)
    assert pos == [{"kind": "position", "severity": "note", "character": "Viktor", "shots": ["sc01_sh010", "sc01_sh020"],
                    "message": "Viktor's mark moves 1.2 m between sc01_sh010 and sc01_sh020."}], sc["issues"]


# ---------- props ----------
from production.continuity import prop_gaps, prop_moves, props_of  # noqa: E402


def obj(name, centre, size=0.1, linked=False, floor=False):
    (x, y), h = centre, size / 2
    return {"name": name, "min": [x - h, y - h], "max": [x + h, y + h], "z": [0.7, 0.8], "floor": floor, "linked": linked}


def furnished(*objects, libs=LOUNGE):
    return {"libraries": libs, "characters": [], "plan": {"objects": list(objects)}}


SET_TABLE = obj("Table", (0.0, 0.0), 1.2, linked=True)
FLOOR = obj("Floor", (0.0, 0.0), 8.0, floor=True)


def test_only_a_shots_own_props_count():
    assert props_of(furnished(SET_TABLE, FLOOR, obj("Cup", (0.2, 0.1)))) == {"Cup": (0.2, 0.1)}
    assert props_of({"plan": None}) == {} and props_of({}) == {}


def test_a_prop_that_moves_between_shots_is_noted():
    here = furnished(SET_TABLE, obj("Cup", (0.2, 0.1)))
    near = furnished(SET_TABLE, obj("Cup", (0.4, 0.1)))                      # 0.2 m: same spot on the table
    far = furnished(SET_TABLE, obj("Cup", (0.8, 0.1)))                       # 0.6 m
    assert prop_moves(("sh010", here), ("sh020", here)) == []
    assert prop_moves(("sh010", here), ("sh020", near)) == []
    assert prop_moves(("sh010", here), ("sh020", far)) == [
        {"prop": "Cup", "distance": 0.6, "message": "“Cup” moves 0.6 m between sh010 and sh020 (fine if someone moves it)."}]
    moved_set = furnished(obj("Table", (3.0, 0.0), 1.2, linked=True), obj("Cup", (0.2, 0.1)))
    assert prop_moves(("sh010", here), ("sh020", moved_set)) == []           # the set's own objects are the set's
    street = furnished(obj("Cup", (3.0, 0.1)), libs=["//../../settings/street/street.blend"])
    assert prop_moves(("sh010", here), ("sh020", street)) == []              # another set: nothing compares
    assert prop_moves(("sh010", furnished(obj("Cup", (0, 0)), libs=[])), ("sh020", furnished(obj("Cup", (3, 0)), libs=[]))) == []


def test_a_prop_missing_from_the_shot_between_is_noted():
    cup, bare = furnished(obj("Cup", (0.2, 0.1))), furnished(SET_TABLE)
    assert prop_gaps(("sh010", cup), ("sh020", bare), ("sh030", cup)) == [{"prop": "Cup", "message": "“Cup” is in sh010 and sh030 but not in sh020."}]
    assert prop_gaps(("sh010", cup), ("sh020", cup), ("sh030", cup)) == []
    assert prop_gaps(("sh010", cup), ("sh020", bare), ("sh030", bare)) == []      # gone for good: not a gap
    street = furnished(libs=["//../../settings/street/street.blend"])
    assert prop_gaps(("sh010", cup), ("sh020", street), ("sh030", cup)) == []     # the middle shot is elsewhere


def test_props_across_a_scenes_shots(scene1, store):
    """sh010 → sh020: the cup moves 0.6 m (noted); sh030 has no cup, sh040 has it back (noted); the set's table moves
    with the set and isn't noted."""
    c, p, sid = scene1
    p.refresh_from_db()
    files = files_at(p)
    sheets = {"sc01_sh010": furnished(SET_TABLE, FLOOR, obj("Cup", (0.2, 0.1))),
              "sc01_sh020": furnished(SET_TABLE, FLOOR, obj("Cup", (0.8, 0.1))),
              "sc01_sh030": furnished(obj("Table", (2.0, 0.0), 1.2, linked=True), FLOOR),
              "sc01_sh040": furnished(SET_TABLE, FLOOR, obj("Cup", (0.8, 0.1)))}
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
    props = [(i["prop"], i["shots"], i["severity"]) for i in sc["issues"] if i["kind"] == "prop"]
    assert props == [("Cup", ["sc01_sh010", "sc01_sh020"], "note"), ("Cup", ["sc01_sh020", "sc01_sh030", "sc01_sh040"], "note")], sc["issues"]


# ---------- eyelines ----------
from production.continuity import eyelines, sideways  # noqa: E402


def cu(name, at, on):
    """A close-up camera at ``at`` on the character standing at ``on``."""
    return {"name": name, "location": at, "rotation_euler": look_at_euler(at, [on[0], on[1], 1.3]), "lens": 85.0,
            "sensor_width": 36.0, "active": True}


MIRA_CU, MIRA_CU_BEHIND = cu("CU_M", [-0.4, -2.2, 1.5], MIRA_AT), cu("CU_M2", [-0.4, 2.2, 1.5], MIRA_AT)
VIKTOR_CU, VIKTOR_CU_BEHIND = cu("CU_V", [0.4, -2.2, 1.5], VIKTOR_AT), cu("CU_V2", [0.4, 2.2, 1.5], VIKTOR_AT)


def test_who_looks_which_way_from_a_close_up():
    canon = lambda n: n
    s = two_shot()
    side, seen = sideways(s, MIRA_CU, canon)
    assert seen == {"Mira"} and side["Viktor"][0] < side["Mira"][0]       # Viktor off screen, to Mira's left on screen
    side, seen = sideways(s, VIKTOR_CU, canon)
    assert seen == {"Viktor"} and side["Mira"][0] > side["Viktor"][0]


def test_eyelines_across_a_cut():
    canon = lambda n: n
    s = two_shot()
    look = lambda c: (c["name"], sideways(s, c, canon))
    assert eyelines(look(MIRA_CU), look(VIKTOR_CU)) == []                 # a reverse from the same side: opposite looks
    same = eyelines(look(MIRA_CU), look(MIRA_CU_BEHIND))
    assert same == [{"pair": ["Mira", "Viktor"], "message": "Mira looks screen left toward Viktor in CU_M and screen right in CU_M2: "
                     "the eyelines don't match (the camera crosses the line between them)."}]
    rev = eyelines(look(MIRA_CU), look(VIKTOR_CU_BEHIND))
    assert len(rev) == 1 and rev[0]["message"] == (
        "Mira looks screen left toward Viktor in CU_M, and Viktor looks screen left toward Mira in CU_V2: looking at each "
        "other across a cut, they should look opposite ways (the camera crosses the line between them).")
    assert eyelines(look(FRONT), look(BEHIND)) == []                      # both in frame both times: screen direction's
    assert eyelines(look(FRONT), look(MIRA_CU_BEHIND))                    # a two-shot, then a crossed close-up
    lined = two_shot(chars=[dict(LINKED, mark=[1, -1, 0]), {"name": "Mira", "mark": MIRA_AT}])   # Viktor behind the lens's line
    lk = lambda c: (c["name"], sideways(lined, c, canon))
    assert eyelines(lk(MIRA_CU), lk(MIRA_CU_BEHIND)) == []
    away = cu("AWAY", [0, -6, 1.5], [8, 0])                               # neither in frame: nothing to read
    assert eyelines(look(away), look(MIRA_CU_BEHIND)) == []


def test_eyelines_across_a_scenes_shots(scene1, store):
    c, p, sid = scene1
    p.refresh_from_db()
    files = files_at(p)
    sheets = {"sc01_sh010": two_shot(MIRA_CU), "sc01_sh020": two_shot(VIKTOR_CU), "sc01_sh030": two_shot(MIRA_CU_BEHIND)}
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
    ey = [i for i in sc["issues"] if i["kind"] == "eyeline"]
    assert len(ey) == 1, sc["issues"]                                     # sh010 → sh020 matches; sh020 → sh030 doesn't
    assert ey[0]["shots"] == ["sc01_sh020", "sc01_sh030"] and ey[0]["severity"] == "note"
    assert ey[0]["message"].startswith("Viktor looks screen right toward Mira in sc01_sh020, and Mira looks screen right toward Viktor in sc01_sh030")
    assert not [i for i in sc["issues"] if i["kind"] == "screen_direction"]


# ---------- what changed ----------
def test_what_changed_lists_continuity_issues_new_and_gone(scene1, store):
    """What changed: the issues new over the window (a character's file swapped in one shot) and the ones gone (the
    day version of the set swapped back), checking the files at the window's start and at its end."""
    import datetime as dt
    from django.utils import timezone
    from projects.models import Revision
    c, p, sid = scene1

    def sheets(files, by_slug):
        for slug, (chars, lib) in by_slug.items():
            DerivedFile.objects.get_or_create(project=p, source_hash=scene_source(scene_inputs(files, slug)), kind="sheet",
                                              defaults={"blob": store.put_bytes(json.dumps({"characters": chars, "libraries": [lib]}).encode())})

    lounge, day = "//../../settings/lounge/lounge.blend", "//../../settings/lounge/lounge_day.blend"
    p.refresh_from_db()
    files = files_at(p)
    slugs = ["sc01_sh010", "sc01_sh020", "sc01_sh030", "sc01_sh040"]
    for i, slug in enumerate(slugs):
        Shot.objects.create(project=p, scene_id=sid, order=i, slug=slug, start=i * 2, end=i * 2 + 1, text_hash="x", status="approved")
        files[f"scenes/{slug}/{slug}.blend"] = store.put_bytes(slug.encode())
    commit(p, files, "shots", "t", expected_parent=p.head_revision, store=store)
    p.refresh_from_db()
    files = files_at(p)
    sheets(files, {"sc01_sh010": ([LINKED], lounge), "sc01_sh020": ([LINKED], lounge), "sc01_sh030": ([LINKED], lounge),
                   "sc01_sh040": ([LINKED], day)})                       # the day set in a night scene
    Revision.objects.filter(project=p).update(created=timezone.now() - dt.timedelta(days=3))
    assert c.get("/api/projects/poc/activity/").json()["continuity"] == {"scenes": [], "new": 0, "gone": 0}

    files.update({"scenes/sc01_sh020/sc01_sh020.blend": store.put_bytes(b"sh020 v2"),
                  "scenes/sc01_sh040/sc01_sh040.blend": store.put_bytes(b"sh040 v2")})
    commit(p, files, "a local Viktor in sh020, the night set in sh040", "t", expected_parent=p.head_revision, store=store)
    p.refresh_from_db()
    sheets(files_at(p), {"sc01_sh020": ([LOCAL], lounge), "sc01_sh040": ([LINKED], lounge)})
    d = c.get("/api/projects/poc/activity/").json()
    sc = next(s for s in d["continuity"]["scenes"] if s["id"] == sid)
    assert {(i["kind"], tuple(i["shots"])) for i in sc["new"]} == {("wardrobe", ("sc01_sh010", "sc01_sh020")),
                                                                    ("wardrobe", ("sc01_sh020", "sc01_sh030"))}
    assert not any(i["first_check"] for i in sc["new"])
    assert [(i["kind"], i["shots"]) for i in sc["gone"]] == [("time_of_day", ["sc01_sh040"])]
    assert d["counts"]["continuity"] == d["continuity"]["new"] + d["continuity"]["gone"] >= 3


def test_the_board_marks_continuity_issues_new_in_the_last_day(scene1, store):
    """/continuity/ tags each issue new when it came in over the last day: a wardrobe change committed today is new,
    the day set that has been in a night scene for three days isn't."""
    import datetime as dt
    from django.utils import timezone
    from projects.models import Revision
    c, p, sid = scene1
    lounge, day = "//../../settings/lounge/lounge.blend", "//../../settings/lounge/lounge_day.blend"

    def sheets(files, by_slug):
        for slug, (chars, lib) in by_slug.items():
            DerivedFile.objects.get_or_create(project=p, source_hash=scene_source(scene_inputs(files, slug)), kind="sheet",
                                              defaults={"blob": store.put_bytes(json.dumps({"characters": chars, "libraries": [lib]}).encode())})

    p.refresh_from_db()
    files = files_at(p)
    slugs = ["sc01_sh010", "sc01_sh020", "sc01_sh030"]
    for i, slug in enumerate(slugs):
        Shot.objects.create(project=p, scene_id=sid, order=i, slug=slug, start=i * 2, end=i * 2 + 1, text_hash="x", status="approved")
        files[f"scenes/{slug}/{slug}.blend"] = store.put_bytes(slug.encode())
    commit(p, files, "shots", "t", expected_parent=p.head_revision, store=store)
    p.refresh_from_db()
    sheets(files_at(p), {"sc01_sh010": ([LINKED], lounge), "sc01_sh020": ([LINKED], lounge), "sc01_sh030": ([LINKED], day)})
    Revision.objects.filter(project=p).update(created=timezone.now() - dt.timedelta(days=3))
    d = c.get("/api/projects/poc/continuity/").json()
    sc = next(s for s in d["scenes"] if s["id"] == sid)
    assert sc["issues"] and not any(i["new"] for i in sc["issues"]) and d["new"] == d["new_warnings"] == 0 and d["new_hours"] == 24

    files = files_at(p)
    files["scenes/sc01_sh020/sc01_sh020.blend"] = store.put_bytes(b"sh020 v2")
    commit(p, files, "a local Viktor in sh020", "t", expected_parent=p.head_revision, store=store)
    p.refresh_from_db()
    sheets(files_at(p), {"sc01_sh020": ([LOCAL], lounge)})
    d = c.get("/api/projects/poc/continuity/").json()
    sc = next(s for s in d["scenes"] if s["id"] == sid)
    new = {(i["kind"], tuple(i["shots"])) for i in sc["issues"] if i["new"]}
    assert new == {("wardrobe", ("sc01_sh010", "sc01_sh020")), ("wardrobe", ("sc01_sh020", "sc01_sh030"))}
    assert [i["new"] for i in sc["issues"] if i["kind"] == "time_of_day"] == [False]           # there for three days
    assert d["new"] == 2 and d["new_warnings"] == sum(1 for i in sc["issues"] if i["new"] and i["severity"] == "warning")
    one = c.get(f"/api/projects/poc/continuity/?scene={sid}").json()                          # one scene: tagged the same
    assert sum(i["new"] for i in one["scenes"][0]["issues"]) == 2
