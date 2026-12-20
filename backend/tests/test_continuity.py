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
