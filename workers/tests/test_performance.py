"""Lip sync and a face take on the real sh010 (Viktor), with local Blender."""
import json
import shutil
import subprocess

import pytest

from dolly_worker.blender import SCRIPTS, run
from dolly_worker.performance import run_apply

from .test_agent import REPO, LocalStore, Recorder

ROOT = REPO / "scratch/dolly_import/poc_mystery_remake"
TARGET = "scenes/sh010/sh010.blend"
CSV = "scenes/sh010/mocap/take_3/MySlate_6_iPhone.csv"
WAV = "scenes/sh010/dialogue/viktor_dialogue.wav"
pytestmark = pytest.mark.skipif(not (ROOT / TARGET).exists(), reason="needs the staged POC import")

PROBE = """
import bpy, json, sys
coll = bpy.data.collections["CHAR • Viktor"]
out = {}
for o in coll.all_objects:
    k = o.data.shape_keys if o.type == "MESH" else None
    if k and "jawOpen" in k.key_blocks and k.animation_data and k.animation_data.action:
        a = k.animation_data.action
        fcs = list(getattr(a, "fcurves", []) or []) + [f for l in getattr(a, "layers", []) for st in l.strips for b in st.channelbags for f in b.fcurves]
        jaw = [f for f in fcs if f.data_path == 'key_blocks["jawOpen"].value']
        out[o.name] = max(kp.co.y for kp in jaw[0].keyframe_points) if jaw else None
ed = bpy.context.scene.sequence_editor
strips = list(getattr(ed, "strips", None) or ed.sequences) if ed else []
print("PROBE " + json.dumps({"jaw": out, "sounds": [s.name for s in strips if s.type == "SOUND"]}))
"""


@pytest.fixture
def shot(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    inputs = {p: store.put_file(ROOT / p)[0] for p in (TARGET, "settings/lounge/lounge.blend", CSV, WAV)}
    return store, inputs


def probe(store, inputs, new, tmp_path):
    root = tmp_path / "check"
    store.materialize(dict(inputs, **{TARGET: new}), root)
    (tmp_path / "probe.py").write_text(PROBE)
    out = run(root / TARGET, tmp_path / "probe.py")
    return json.loads(next(l for l in out.splitlines() if l.startswith("PROBE ")).split(" ", 1)[1])


def test_lipsync_keys_the_mouth_and_adds_the_audio(shot, tmp_path):
    store, inputs = shot
    words = [{"text": w, "start": 0.4 + i * 0.35, "end": 0.7 + i * 0.35} for i, w in enumerate("leave it on the table".split())]
    rec = Recorder()
    out = run_apply(reporter=rec, store=store, target=TARGET, inputs=inputs, kind="lipsync", character="CHAR • Viktor",
                    character_name="Viktor", start_frame=40, fps=24, words=words, audio=WAV, label="viktor_dialogue.wav")
    item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
    assert item["old"] == inputs[TARGET] and item["new"] != item["old"] and out["meshes"]
    got = probe(store, inputs, item["new"], tmp_path)
    assert any(v and v > 0.3 for v in got["jaw"].values()) and "Dialogue • viktor_dialogue.wav" in got["sounds"]


def test_face_take_keys_all_channels_and_the_head(shot, tmp_path):
    store, inputs = shot
    rec = Recorder()
    out = run_apply(reporter=rec, store=store, target=TARGET, inputs=inputs, kind="face", character="CHAR • Viktor",
                    character_name="Viktor", start_frame=1, fps=24, csv=CSV, label="take 3")
    assert out["head"] and out["frames"] > 24 * 20 and out["meshes"]
    item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
    got = probe(store, inputs, item["new"], tmp_path)
    assert any(v and v > 0.2 for v in got["jaw"].values())
