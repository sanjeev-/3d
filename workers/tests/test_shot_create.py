"""Creating a shot file: Dolly links the set and characters, the (scripted) agent places them, and the result is a
proposal for a new file. Uses the real lounge set and Viktor from the staged POC import."""
import json

import pytest

from dolly_worker.agent import run_agent_job
from dolly_worker.blender import SCRIPTS, run

from .test_agent import REPO, LocalStore, Recorder

ROOT = REPO / "scratch/dolly_import/poc_mystery_remake"
pytestmark = pytest.mark.skipif(not (ROOT / "settings/lounge/lounge.blend").exists(), reason="needs the staged POC import")


def test_new_shot_links_set_and_character_and_agent_places_them(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    inputs = {p: store.put_file(ROOT / p)[0] for p in ("settings/lounge/lounge.blend", "characters/viktor/viktor.blend")}
    target = "scenes/sc01_sh020/sc01_sh020.blend"
    plan = {"shot": "sc01_sh020", "title": "Viktor waits", "size": "wide", "description": "", "scene_heading": "INT. LOUNGE",
            "frames": 96, "fps": 24, "resolution": [1920, 1080], "lines": [{"type": "action", "text": "Viktor sits."}],
            "set": {"name": "lounge", "file": "settings/lounge/lounge.blend"},
            "characters": [{"name": "Viktor", "file": "characters/viktor/viktor.blend", "collection": None}]}
    move = ("import bpy\nroot = [o for o in bpy.data.collections['CHAR • Viktor'].all_objects if o.parent is None][0]\n"
            "root.location.x += 0.25\nprint('moved', root.name)")
    rec = Recorder()
    out = run_agent_job(reporter=rec, store=store, kind="shot", target=target, inputs=inputs, spec=plan, instructions="",
                        provider={"kind": "scripted", "steps": [("inspect_file", {}), ("run_bpy", {"code": move, "why": "seat Viktor"}),
                                                                ("render_preview", {})], "summary": "Viktor is by the table."})
    item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
    assert item["path"] == target and item["old"] == "" and item["new"]
    shot = tmp_path / "check" / target
    shot.parent.mkdir(parents=True)
    shot.write_bytes((store.root / item["new"]).read_bytes())
    for p in inputs:                                      # the libraries next to it, as in the project
        (tmp_path / "check" / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "check" / p).write_bytes((ROOT / p).read_bytes())
    run(shot, SCRIPTS / "scene_sheet.py", str(tmp_path / "sheet.json"))
    sheet = json.loads((tmp_path / "sheet.json").read_text())
    assert [c["name"] for c in sheet["cameras"]] == ["SC01_SH020 Camera"]
    assert [c["name"] for c in sheet["characters"]] == ["Viktor"]
    assert sheet["frame_range"] == [1, 96]
    assert sorted(sheet["libraries"]) == ["//../../characters/viktor/viktor.blend", "//../../settings/lounge/lounge.blend"]
    assert out["summary"] == "Viktor is by the table."


BASE = REPO / "projects/common/assets/characters/base/base_male.blend"


@pytest.mark.skipif(not BASE.exists(), reason="needs the common base models")
def test_create_from_base_makes_one_character_collection(tmp_path):
    from dolly_worker.character import run_from_base
    from dolly_worker.shot import offers
    store = LocalStore(tmp_path / "blobs")
    inputs = {"style/base/adult.blend": store.put_file(BASE)[0]}
    out = run_from_base(reporter=Recorder(), store=store, base="style/base/adult.blend", inputs=inputs,
                        target="characters/mira/mira.blend", name="Mira")
    assert out["new"] != inputs["style/base/adult.blend"] and "forward walk" in out["kept_actions"]
    f = tmp_path / "mira.blend"
    f.write_bytes((store.root / out["new"]).read_bytes())
    cols = offers(f)["collections"]
    assert [(c["name"], c["is_scene_collection"]) for c in cols] == [("Scene", True), ("Mira", False)]
    assert next(c for c in cols if c["name"] == "Mira")["armature"]
