"""Eyes that look alive, on real files: Viktor in sh010 (a Live Link take whose blinks stop short of closed) and the base
male (no face keys at all). The layer goes on its own NLA track; the face's keys are never touched."""
import json

import pytest

from dolly_worker.blender import run
from dolly_worker.motion import run_eyes, sample_motion

from .test_agent import LocalStore, Recorder
from .test_body import BASE, ROOT, SHOT, staged

VIKTOR = "CHAR • Viktor"
TRACKS = """
import bpy, json, sys
coll = sys.argv[sys.argv.index("--") + 1]
objs = bpy.data.collections[coll].all_objects if coll else bpy.context.scene.objects
out = {}
for o in objs:
    if o.type == "MESH" and o.data.shape_keys and "eyeBlinkLeft" in o.data.shape_keys.key_blocks:
        ad = o.data.shape_keys.animation_data
        out[o.name] = {"action": ad.action.name if ad and ad.action else None,
                       "tracks": [[t.name, [[s.action.name, s.blend_type, s.mute] for s in t.strips]] for t in ad.nla_tracks] if ad else []}
fcs = lambda a: [fc for l in a.layers for st in l.strips for b in st.channelbags for fc in b.fcurves]
takes = {a.name: sorted((fc.data_path, len(fc.keyframe_points), round(sum(k.co[1] for k in fc.keyframe_points), 3)) for fc in fcs(a))
         for a in bpy.data.actions if "ARKit take" in a.name}
print("TRACKS " + json.dumps({"meshes": out, "takes": takes}))
"""


def tracks(blend, tmp_path, coll):
    (tmp_path / "tracks.py").write_text(TRACKS)
    log = run(blend, tmp_path / "tracks.py", coll)
    return json.loads(next(l for l in log.splitlines() if l.startswith("TRACKS ")).split(" ", 1)[1])


@staged
def test_viktor_blinks_close_fully_over_his_take_untouched(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    shot = tmp_path / "p" / SHOT
    inputs = {}
    for p in (SHOT, "characters/viktor/viktor.blend"):
        if (ROOT / p).exists():
            inputs[p] = store.put_file(ROOT / p)[0]
    before = tracks(ROOT / SHOT, tmp_path, VIKTOR)
    rec = Recorder()
    out = run_eyes(reporter=rec, store=store, target=SHOT, inputs=inputs, character=VIKTOR, character_name="Viktor")
    item = next(d for e, d in rec.events if e == "proposal")["items"][0]
    rep = item["checks"]["eyes"]["report"]
    assert rep["take_blinks"] >= 1 and len(rep["completed"]) == rep["take_blinks"]      # the take's blinks never shut
    assert item["checks"]["eyes"]["before"]["closes_fully"] is False and item["checks"]["eyes"]["after"]["closes_fully"] is True
    assert "already move" in rep["eyes"] and rep["saccades"] == 0                       # his take's eyes are performed
    assert not [i for i in item["checks"]["motion"]["issues"] if i["kind"] in ("dead_stare", "fixed_eyes")]
    shot.parent.mkdir(parents=True)
    shot.write_bytes(store.get_bytes(item["new"]))
    after = tracks(shot, tmp_path, VIKTOR)
    assert after["takes"] == before["takes"]                                            # not a key of the take changed
    for name, m in after["meshes"].items():
        assert m["action"] is None and [t[0] for t in m["tracks"]] == ["Face", "Eyes • Dolly"], (name, m)
        assert m["tracks"][0][1][0][0] == before["meshes"][name]["action"] and m["tracks"][1][1][0][1] == "ADD"
    # proposing again replaces the layer
    rec2 = Recorder()
    run_eyes(reporter=rec2, store=store, target=SHOT, inputs=dict(inputs, **{SHOT: item["new"]}), character=VIKTOR, character_name="Viktor")
    shot.write_bytes(store.get_bytes(next(d for e, d in rec2.events if e == "proposal")["items"][0]["new"]))
    assert all([t[0] for t in m["tracks"]] == ["Face", "Eyes • Dolly"] for m in tracks(shot, tmp_path, VIKTOR)["meshes"].values())
    assert out["frame"] >= 1


@staged
def test_a_base_model_with_still_eyes_gets_blinks_and_saccades(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    h = store.put_file(ROOT / BASE)[0]
    rec = Recorder()
    run_eyes(reporter=rec, store=store, target=BASE, inputs={BASE: h})
    item = next(d for e, d in rec.events if e == "proposal")["items"][0]
    rep = item["checks"]["eyes"]["report"]
    assert rep["saccades"] >= 3 and rep["added"] and not rep["completed"]
    new = tmp_path / "male.blend"
    new.write_bytes(store.get_bytes(item["new"]))
    _, samples = sample_motion(new, tmp_path / "m")
    lids = samples["face"]["eyeBlinkLeft"]
    assert max(lids) >= 0.98 and max(samples["face"]["eyeLookOutLeft"] + samples["face"]["eyeLookInLeft"]) > 0.05
    assert all(m["tracks"][-1][0] == "Eyes • Dolly" for m in tracks(new, tmp_path, "")["meshes"].values())
