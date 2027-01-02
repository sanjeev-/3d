"""Runs inside Blender. Samples a rig's animation for the motion check (dolly_core.motioncheck): the world positions of
the hips, hip joints, knees, ankles, toe joints, shoulders, elbows and wrists, frame by frame, and the two points of
each sole that touch the ground: the heel (under the ankle, carried by the foot bone) and the ball (under the toe
joint, carried by the toe bone), found from the floor in the rest pose (the lowest point of the character's meshes).
A foot rolling heel to toe moves its ankle a lot while those points stay put, so slide is measured on them. The
fingertips (thumb, index, pinky), the chest and the neck too, and the body as capsules for the hands-inside-the-body
check: the torso (hips to chest across the hips, chest to neck across the shoulders) and each thigh, sized from the
mesh at the first sampled frame (the vertices each part's bones deform most). Reads only; nothing is changed or saved.

    blender -b file.blend --python motion_check.py -- out.json [character] [first] [last] [max_frames] [action] [mode]

character: the CHAR collection in a shot (e.g. "CHAR • Viktor"); empty in a character or base-model file.
first/last: the frames to sample (0 = the rig's action's range, else the scene's); max_frames caps the count (0 = no
cap). With no action on the rig, the file's first body action is used, as the review renders do for the walk.
action: one of the file's actions to measure instead (a motion test), played on the rig over its own range, with its
" (face)" action on the face's shape keys if it has one.
The head's yaw in degrees on every rig (for the stiff-joint check's locked head, and the stare check), and the face
too, when the character has ARKit eye shape keys: the eye channels as they evaluate (the take and any layer on top),
and the jaw (jawOpen) as it evaluates when the face has it (for the lip sync check against the voice).
Writes {"fps", "first", "joints": {name: [[x, y, z], ...]}, "body": [{part, from, to, across, span, center,
half_width, half_depth}], "face": {channel: [...]}, "mouth": {"jawOpen": [...]}, "head_yaw": [...], "rig",
"action"} to out.json and prints
DOLLY_MOTION_CHECK {rig, action, frames} (or {skipped: reason}).
mode "body": only the body parts, at the rest pose and in the rig's armature space (the retarget's space, so a body
capture keeps the hands off the real body): writes {"body", "rig", "space": "armature"} and prints
DOLLY_MOTION_CHECK {rig, body: count}.
"""
import json
import math
import sys

import bpy
from mathutils import Vector

EYES = ("eyeBlinkLeft", "eyeBlinkRight", "eyeLookUpLeft", "eyeLookDownLeft", "eyeLookInLeft", "eyeLookOutLeft",
        "eyeLookUpRight", "eyeLookDownRight", "eyeLookInRight", "eyeLookOutRight")

args = sys.argv[sys.argv.index("--") + 1:]
out = args[0]
character = args[1] if len(args) > 1 else ""
first = int(args[2]) if len(args) > 2 and args[2] else 0
last = int(args[3]) if len(args) > 3 and args[3] else 0
cap = int(args[4]) if len(args) > 4 and args[4] else 0
pick = args[5] if len(args) > 5 else ""
mode = args[6] if len(args) > 6 else ""
s = bpy.context.scene

BONES = {"hips": "C Hips 1", "chest": "C Spine 3", "neck": "C Neck 1"}
for side in ("L", "R"):
    BONES.update({f"{side} hip": f"{side} Thigh 1", f"{side} knee": f"{side} Calf 1", f"{side} ankle": f"{side} Foot 1",
                  f"{side} toe": f"{side} Toe 1", f"{side} shoulder": f"{side} UpperArm 1",
                  f"{side} elbow": f"{side} Forearm 1", f"{side} wrist": f"{side} Hand 1",
                  f"{side} thumb": f"{side} FingerA End", f"{side} index": f"{side} FingerB End",
                  f"{side} pinky": f"{side} FingerE End"})
# body parts for the hands-inside-the-body check: (part, from, to, across, the deform groups that are that part)
PARTS = [("torso", "hips", "chest", ("R hip", "L hip"), ("C Hips", "C Spine", "C Belt")),
         ("torso", "chest", "neck", ("R shoulder", "L shoulder"), ("C Spine", "L Shoulder", "R Shoulder"))]
PARTS += [(f"{side} thigh", f"{side} hip", f"{side} knee", ("R hip", "L hip"), (f"{side} Thigh",)) for side in ("L", "R")]


def _meshes(rig, objs):
    return [o for o in objs if o.type == "MESH" and not o.hide_render and "outline" not in o.name.lower()
            and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)]


def body_parts(rig, objs, have, space=None):
    """The torso and thighs as capsules between sampled joints, sized from the mesh as it is posed now (the first
    sampled frame: the mesh and the bones agree there, even on a rig whose object travels): for each part, the
    vertices whose strongest bone is one of its bones and that lie between its joints; its cross-section (across
    ``across``, and front to back) from their spread between the 10th and 90th percentiles, centred there (a bone
    isn't in the middle of its flesh, and a stray vertex shouldn't make the body fat). ``space``: a matrix from the world
    to measure in instead (the rig's armature space: its inverted world matrix)."""
    import numpy as np
    meshes = _meshes(rig, objs)
    if not meshes:
        return []
    dg = bpy.context.evaluated_depsgraph_get()
    pts, groups = [], []
    bones = set(rig.data.bones.keys())
    for o in meshes:
        names = {g.index: g.name for g in o.vertex_groups if g.name in bones}     # bones only (not helper groups)
        e = o.evaluated_get(dg)
        m = e.to_mesh()
        mw = space @ e.matrix_world if space is not None else e.matrix_world
        for v_eval, v in zip(m.vertices, o.data.vertices):                 # (an armature keeps the vertex count)
            gs = [g for g in v.groups if g.group in names]
            if not gs:
                continue
            g = max(gs, key=lambda x: x.weight)
            pts.append(tuple(mw @ v_eval.co))
            groups.append(names.get(g.group, ""))
        e.to_mesh_clear()
    to = space @ rig.matrix_world if space is not None else rig.matrix_world
    at = {k: np.array(to @ rig.pose.bones[b].head) for k, b in have.items()}
    if not pts:
        return []
    P, G = np.array(pts), np.array(groups)
    out = []
    for part, a, b, across, prefixes in PARTS:
        if a not in at or b not in at or (across and not all(j in at for j in across)):
            continue
        mine = np.array([any(g.startswith(p) for p in prefixes) for g in G])
        u = at[b] - at[a]
        length = float(np.linalg.norm(u))
        u /= length
        rel = P[mine] - at[a]
        t = rel @ u / length
        band = rel[(t > 0.1) & (t < 0.9)]
        if len(band) < 20:
            continue
        d = band - np.outer(band @ u, u)
        x = at[across[1]] - at[across[0]]
        x -= u * (x @ u)
        x /= np.linalg.norm(x)
        y = np.cross(u, x)
        (x0, x1), (y0, y1) = np.percentile(d @ x, [10, 90]), np.percentile(d @ y, [10, 90])
        out.append({"part": part, "from": a, "to": b, "across": list(across), "span": [0.15, 0.9] if "thigh" in part else [0.0, 1.0],
                    "center": [round(float(x0 + x1) / 2, 4), round(float(y0 + y1) / 2, 4)],
                    "half_width": round(float(x1 - x0) / 2, 4), "half_depth": round(float(y1 - y0) / 2, 4)})
    return out


def sole_points(rig, objs, have):
    """{"L heel": (bone, point in that bone's space), "L ball": ...}: the floor under the ankle and the toe joint in the
    rest pose, carried by the foot and toe bones. Empty when the character has no meshes to find the floor from."""
    meshes = _meshes(rig, objs)
    if not meshes:
        return {}
    keep = rig.data.pose_position
    rig.data.pose_position = "REST"
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    floor = 1e9
    for o in meshes:
        e = o.evaluated_get(dg)
        m = e.to_mesh()
        floor = min([floor] + [(e.matrix_world @ v.co).z for v in m.vertices])
        e.to_mesh_clear()
    out = {}
    inv = rig.matrix_world.inverted()
    for side in ("L", "R"):
        for name, joint, bone in (("heel", "ankle", f"{side} Foot 1"), ("ball", "toe", f"{side} Toe 1")):
            if f"{side} {joint}" not in have or bone not in rig.pose.bones:
                continue
            rest = rig.data.bones[bone].matrix_local                   # armature space, rest pose
            head = rig.matrix_world @ rest.translation
            ground = inv @ Vector((head.x, head.y, floor))            # armature space, under the joint
            out[f"{side} {name}"] = (bone, rest.inverted() @ ground)
    rig.data.pose_position = keep
    bpy.context.view_layer.update()
    return out


def rest_body(rig, objs, have):
    """The body parts at the rest pose, in armature space (mode "body")."""
    keep = rig.data.pose_position
    rig.data.pose_position = "REST"
    bpy.context.view_layer.update()
    try:
        body = body_parts(rig, objs, have, space=rig.matrix_world.inverted())
    finally:
        rig.data.pose_position = keep
        bpy.context.view_layer.update()
    if not body:
        return {"skipped": "no meshes deformed by the rig to measure the body from"}
    json.dump({"body": body, "rig": rig.name, "space": "armature"}, open(out, "w"))
    return {"rig": rig.name, "body": len(body)}


def main():
    if character:
        coll = bpy.data.collections.get(character)
        if coll is None:
            return {"skipped": f"no character collection {character!r}"}
        objs = list(coll.all_objects)
    else:
        objs = list(s.objects)
    rig = next((o for o in objs if o.type == "ARMATURE" and "C Hips 1" in o.data.bones), None)
    if rig is None:
        return {"skipped": "no rig with the base models' bones (C Hips 1) to measure"}
    have = {k: b for k, b in BONES.items() if b in rig.pose.bones}
    if mode == "body":
        return rest_body(rig, objs, have)
    soles = sole_points(rig, objs, have)

    if pick:
        if bpy.data.actions.get(pick) is None:
            return {"skipped": f"no action {pick!r} in this file"}
        rig.animation_data_create().action = bpy.data.actions[pick]
        face = bpy.data.actions.get(pick + " (face)")          # a motion test's face plays with it
        for o in objs if face else ():
            if o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks:
                o.data.shape_keys.animation_data_create().action = face
    ad = rig.animation_data
    action = ad.action if ad and ad.action else None
    if action is None:
        action = next((a for a in bpy.data.actions if not a.name.endswith("motion test") and any(fc.data_path.startswith("pose.bones")
                       for fc in getattr(a, "fcurves", []) or [])), None)
        if action is not None and not character:
            rig.animation_data_create().action = action
    if action is None and not (first and last):
        return {"skipped": "nothing animates this rig"}
    a = first or (int(action.frame_range[0]) if action else s.frame_start)
    b = last or (int(action.frame_range[1]) if action else s.frame_end)
    if cap:
        b = min(b, a + cap - 1)
    if b - a + 1 < 3:
        return {"skipped": f"only {b - a + 1} frame(s) of animation"}

    s.frame_set(a)
    body = body_parts(rig, objs, have)
    joints = {k: [] for k in [*have, *soles]}
    face_mesh = next((o for o in objs if o.type == "MESH" and o.data.shape_keys and "eyeBlinkLeft" in o.data.shape_keys.key_blocks), None)
    kb = face_mesh.data.shape_keys.key_blocks if face_mesh else None
    face = {k: [] for k in EYES if kb is not None and k in kb}
    mouth_mesh = next((o for o in ([face_mesh] if face_mesh else []) + objs if o.type == "MESH" and o.data.shape_keys
                       and "jawOpen" in o.data.shape_keys.key_blocks), None)
    jaw_key = mouth_mesh.data.shape_keys.key_blocks["jawOpen"] if mouth_mesh else None
    jaw = []
    head = rig.pose.bones.get("C Head 1")
    head_yaw, prev = [], None
    rest_inv = (rig.matrix_world @ head.bone.matrix_local).to_3x3().inverted() if head else None
    for f in range(a, b + 1):
        s.frame_set(f)
        for k, bone in have.items():
            joints[k].append([round(c, 5) for c in rig.matrix_world @ rig.pose.bones[bone].head])
        for k, (bone, local) in soles.items():
            joints[k].append([round(c, 5) for c in rig.matrix_world @ rig.pose.bones[bone].matrix @ local])
        for k in face:
            face[k].append(round(kb[k].value, 4))
        if jaw_key is not None:
            jaw.append(round(jaw_key.value, 4))
        if head:
            turn = (rig.matrix_world @ head.matrix).to_3x3() @ rest_inv      # the head's turn from rest, in the world
            fwd = turn @ Vector((0, -1, 0))                                  # the character faces -Y at rest
            y = math.degrees(math.atan2(fwd.x, -fwd.y))
            if prev is not None:                                             # unwrapped, so a full turn reads as 360°
                y = prev + ((y - prev + 180) % 360 - 180)
            head_yaw.append(round(y, 2))
            prev = y
    fps = s.render.fps / (s.render.fps_base or 1.0)
    data = {"fps": fps, "first": a, "joints": joints, "body": body, "rig": rig.name, "action": action.name if action else "",
            "head_yaw": head_yaw or None}
    if face:
        data.update(face=face, face_mesh=face_mesh.name)
    if jaw:
        data["mouth"] = {"jawOpen": jaw}
    json.dump(data, open(out, "w"))
    return {"rig": rig.name, "action": action.name if action else "", "frames": [a, b], "joints": sorted(joints)}


print("DOLLY_MOTION_CHECK " + json.dumps(main()))
