"""Runs inside Blender on a shot or a character file. Put an eye layer (dolly_core.eyes: blinks, eye movement) on a
character's face as its own NLA track, on top of the face's keys, and save.

    blender -b file.blend --python apply_eyes.py -- plan.json [character]

plan: {"start_frame": 1, "channels": {arkit_name: [additive value per frame]}}
character: the CHAR collection in a shot (e.g. "CHAR • Viktor"); empty in a character or base-model file.

On every face mesh (ARKit shape keys with eyeBlinkLeft): the face's own action (a take, lip sync) is moved, unchanged,
onto an NLA track named "Face" at the bottom, and the layer goes on a track named "Eyes • Dolly" above it, as an
additive strip of its own action ("<mesh> • eyes (Dolly)"), so the face's keys are never touched and muting the track
gives them back. Proposing again replaces the layer. Prints DOLLY_EYES {json}.
"""
import json
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
plan = json.load(open(args[0]))
character = args[1] if len(args) > 1 else ""
s = bpy.context.scene
start = int(plan.get("start_frame", 1))
channels = plan["channels"]
TRACK, FACE_TRACK = "Eyes • Dolly", "Face"

if character:
    coll = bpy.data.collections.get(character)
    if coll is None:
        raise SystemExit(f"no character collection {character!r}")
    objs = list(coll.all_objects)
else:
    objs = list(s.objects)
meshes = [o for o in objs if o.type == "MESH" and o.data.shape_keys and "eyeBlinkLeft" in o.data.shape_keys.key_blocks]
if not meshes:
    raise SystemExit(f"{character or 'this file'} has no ARKit eye shape keys (eyeBlinkLeft): its eyes can't be driven yet")
report = {"meshes": [], "frames": len(next(iter(channels.values()), [])), "pushed_down": [], "replaced": False}

for o in meshes:
    sk = o.data.shape_keys
    if sk.library is not None and sk.override_library is None:
        raise SystemExit(f"{o.name}'s face is linked without an override; it can't be layered")
    ad = sk.animation_data or sk.animation_data_create()
    take, take_slot = ad.action, getattr(ad, "action_slot", None)
    old = ad.nla_tracks.get(TRACK)
    if old is not None:                                   # proposing again: the previous layer goes
        ad.nla_tracks.remove(old)
        report["replaced"] = True
    name = f"{o.name} • eyes (Dolly)"
    prev = bpy.data.actions.get(name)
    if prev is not None and prev.library is None and prev.users == 0:
        bpy.data.actions.remove(prev)
    act = bpy.data.actions.new(name)
    ad.action = act                                       # keyed while assigned (Blender 5 gives it this mesh's slot)
    for ch, vals in channels.items():
        if ch not in sk.key_blocks:
            continue
        fc = act.fcurve_ensure_for_datablock(sk, f'key_blocks["{ch}"].value')
        for k, v in enumerate(vals):
            kp = fc.keyframe_points.insert(start + k, float(v), options={"FAST"})
            kp.interpolation = "LINEAR"
        fc.update()
    ad.action = None
    if take is not None:                                  # the face's own keys, moved down unchanged (tracks evaluate
                                                          # bottom to top; a second proposal finds the take already there)
        tr = ad.nla_tracks.new()
        tr.name = FACE_TRACK if FACE_TRACK not in ad.nla_tracks else f"{FACE_TRACK} • {take.name}"[:63]
        st = tr.strips.new(take.name, int(take.frame_range[0]), take)
        st.blend_type = "REPLACE"
        st.extrapolation = "HOLD"
        if take_slot is not None and hasattr(st, "action_slot"):
            st.action_slot = take_slot
        report["pushed_down"].append(take.name)
    tr = ad.nla_tracks.new()
    tr.name = TRACK
    st = tr.strips.new(act.name, start, act)
    st.blend_type = "ADD"
    st.extrapolation = "NOTHING"
    if hasattr(st, "action_slot") and st.action_slot is None and len(act.slots):
        st.action_slot = act.slots[0]
    report["meshes"].append(o.name)

bpy.ops.wm.save_mainfile(compress=True)
print("DOLLY_EYES " + json.dumps(report))
