"""Scene-workspace edits on the real sh010 (staged import), with local Blender."""
import json
from pathlib import Path

import pytest

from dolly_worker.scene import apply_edits, run_apply_job, run_look

from .test_agent import REPO, LocalStore, Recorder

ROOT = REPO / "scratch/dolly_import/poc_mystery_remake"
TARGET = "scenes/sh010/sh010.blend"
pytestmark = pytest.mark.skipif(not (ROOT / TARGET).exists(), reason="needs the staged POC import")


@pytest.fixture
def scene(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    inputs = {p: store.put_file(ROOT / p)[0] for p in (TARGET, "settings/lounge/lounge.blend")}
    root = tmp_path / "project"; store.materialize(inputs, root)
    from dolly_worker.blender import SCRIPTS, run
    run(root / TARGET, SCRIPTS / "scene_sheet.py", str(tmp_path / "sheet.json"))
    sheet = json.loads((tmp_path / "sheet.json").read_text())
    return store, inputs, root, sheet


def test_camera_edit_applies_and_stale_edit_is_rejected(scene, tmp_path):
    store, inputs, root, sheet = scene
    cam = sheet["cameras"][0]
    moved = [cam["location"][0] - 1.0, cam["location"][1] - 0.5, cam["location"][2]]
    edits = [{"op": "set_camera", "camera": cam["name"], "frame": None, "location": moved, "lens": 50}]
    blend = root / TARGET
    before = blend.read_bytes()
    assert apply_edits(blend, edits, sheet, tmp_path) == {"ok": True, "applied": ["set_camera"]}
    assert blend.read_bytes() != before
    again = apply_edits(blend, edits, sheet, tmp_path)                     # same edits against the old sheet
    assert not again["ok"] and "changed since" in again["error"]


def test_mark_and_unknown_camera(scene, tmp_path):
    store, inputs, root, sheet = scene
    ch = sheet["characters"][0]
    r = apply_edits(root / TARGET, [{"op": "move_mark", "character": ch["collection"],
                                     "location": [ch["mark"][0] + 0.3, ch["mark"][1], ch["mark"][2]]}], sheet, tmp_path)
    assert r["ok"] or "animated" in r["error"] or "linked" in r["error"]   # depends on how the rig is built
    bad = apply_edits(root / TARGET, [{"op": "set_camera", "camera": "Nope", "frame": None, "lens": 35}], sheet, tmp_path)
    assert not bad["ok"] and "isn't in this scene" in bad["error"]


def test_apply_job_commits_new_file_and_reprepares(scene, tmp_path):
    store, inputs, root, sheet = scene
    cam = sheet["cameras"][0]
    base = store.put_bytes(json.dumps(sheet).encode())
    out = run_apply_job(reporter=Recorder(), store=store, target=TARGET, inputs=inputs, base_sheet=base,
                        edits=[{"op": "set_camera", "camera": cam["name"], "frame": None, "lens": 35}])
    assert out["applied"] and out["old"] == inputs[TARGET] and out["new"] != out["old"]
    new_sheet = json.loads((store.root / out["sheet"]).read_bytes())
    assert new_sheet["cameras"][0]["lens"] == 35.0 and out["glb"] and out["thumb"]


def test_look_with_pending_edits(scene, tmp_path):
    store, inputs, root, sheet = scene
    cam = sheet["cameras"][0]
    base = store.put_bytes(json.dumps(sheet).encode())
    out = run_look(store=store, target=TARGET, inputs=inputs, base_sheet=base, camera=cam["name"], frame=120,
                   edits=[{"op": "set_camera", "camera": cam["name"], "frame": None, "lens": 35}], width=320, height=180)
    assert out["ok"] and (store.root / out["png"]).read_bytes()[:4] == b"\x89PNG"
    assert (store.root / inputs[TARGET]).read_bytes() == (ROOT / TARGET).read_bytes()   # the original is untouched


def test_turning_a_character(scene, tmp_path):
    store, inputs, root, sheet = scene
    ch = sheet["characters"][0]
    r = apply_edits(root / TARGET, [{"op": "move_mark", "character": ch["collection"], "turn": 0.5}], sheet, tmp_path)
    assert r == {"ok": True, "applied": ["move_mark"]}
    from dolly_worker.blender import SCRIPTS, run
    run(root / TARGET, SCRIPTS / "scene_sheet.py", str(tmp_path / "after.json"))
    after = json.loads((tmp_path / "after.json").read_text())["characters"][0]
    assert after["mark"] == ch["mark"]                       # turned in place


def test_timeline_range_shift_and_add_clip(scene, tmp_path):
    store, inputs, root, sheet = scene
    ch = sheet["characters"][0]
    clip = ch["clips"][0]
    assert sheet["actions"], "the sheet lists clips in the file"
    act = next(a for a in sheet["actions"] if a["name"] == clip["name"]) if clip["kind"] == "action" else sheet["actions"][0]
    edits = [{"op": "set_range", "start": 10, "end": 200},
             {"op": "shift_clip", "character": ch["collection"], "clip": {k: clip[k] for k in ("kind", "name", "track") if k in clip}, "offset": 12},
             {"op": "add_clip", "character": ch["collection"], "action": act["name"], "frame": 150}]
    r = apply_edits(root / TARGET, edits, sheet, tmp_path)
    assert r["ok"], r
    from dolly_worker.blender import SCRIPTS, run
    run(root / TARGET, SCRIPTS / "scene_sheet.py", str(tmp_path / "after.json"))
    after = json.loads((tmp_path / "after.json").read_text())
    assert after["frame_range"] == [10, 200]
    moved = next(c for c in after["characters"][0]["clips"] if c["name"] == clip["name"] and c["kind"] == clip["kind"])
    assert moved["range"][0] == clip["range"][0] + 12
    assert any(c["kind"] == "nla" and c["range"][0] == 150 and c.get("track", "").startswith("Dolly") for c in after["characters"][0]["clips"])
    bad = apply_edits(root / TARGET, [{"op": "set_range", "start": 50, "end": 20}], after, tmp_path)
    assert not bad["ok"] and "after the in frame" in bad["error"]
