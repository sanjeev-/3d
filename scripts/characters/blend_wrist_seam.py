"""Blend the forearm join between the generic body and the anime hand mesh.

The base characters' body arm stops mid-forearm and the hand mesh supplies the
rest of the forearm. The two pieces differ in cross-section and in skin weights
(body: "Forearm 1"; hand: the forearm twist bones), so posed wrists pull apart,
showing a step, a shading break and the hand outline drawn across the arm. This tapers the last stretch of the body
arm, per angle around the forearm axis, onto the hand mesh's forearm profile: just
outside it at the join (hiding the hand's open end), then tucked inside it to the
arm's capped tip (hiding the body outline there). Across the same ramp the body's
weights blend into the hand's so both sides move together. The rig and the hand
mesh are untouched.

Usage (project venv), edits the file in place:
    python scripts/characters/blend_wrist_seam.py CHARACTER.blend
Run after bake_arkit_face.py (which rebuilds from the un-baked backup).
"""
import argparse
from pathlib import Path

import numpy as np

BODY_MESHES = ("Male base • body", "Male base • outline")
HAND_MESH = "5_hands_0.1_16_16"


def blend_wrist_seam(rig_name="zen", body_meshes=BODY_MESHES, hand_mesh=HAND_MESH,
                     blend_length=.09, overlap=1.015, tip_inset=.9, bins=36, weight_ring=.045):
    import bpy
    from mathutils import Vector

    rig = bpy.data.objects[rig_name]
    to_rig = rig.matrix_world.inverted()
    body = bpy.data.objects[body_meshes[0]]
    hands = bpy.data.objects[hand_mesh]
    b_to_rig = to_rig @ body.matrix_world
    b_from_rig = b_to_rig.inverted()
    bco = np.array([(b_to_rig @ v.co)[:] for v in body.data.vertices])
    hco = np.array([(to_rig @ hands.matrix_world @ v.co)[:] for v in hands.data.vertices])
    new = bco.copy()
    report = {}
    weight_plan = []  # (body vertex, blend, hand vertex)
    for side, sign in (("L", 1), ("R", -1)):
        bone = rig.data.bones[f"{side} Forearm 1"]
        head, tail = np.array(bone.head_local[:]), np.array(bone.tail_local[:])
        axis = (tail - head) / np.linalg.norm(tail - head)
        u = np.cross(axis, [0, 1, 0]); u /= np.linalg.norm(u); v = np.cross(axis, u)

        def cyl(p):
            d = p - head
            t = d @ axis
            radial = d - np.outer(t, axis)
            return t, np.linalg.norm(radial, axis=1), np.arctan2(radial @ v, radial @ u)

        def profile(t, r, ang, sel):
            idx = ((ang[sel] + np.pi) / (2 * np.pi) * bins).astype(int) % bins
            prof = np.full(bins, np.nan)
            for b in range(bins):
                if (idx == b).any():
                    prof[b] = np.median(r[sel][idx == b])
            ok = ~np.isnan(prof)  # fill empty angle bins circularly
            xs = np.arange(bins)
            return np.interp(xs, np.r_[xs[ok] - bins, xs[ok], xs[ok] + bins], np.tile(prof[ok], 3))

        hside = hco[:, 0] * sign > .3
        ht, hr, ha = cyl(hco[hside])
        hand_start = ht.min()
        hand_prof = profile(ht, hr, ha, ht < hand_start + .015)

        arm = bco[:, 0] * sign > .3
        bt, br, ba = cyl(bco[arm])
        body_end = bt.max()
        # Measure the body arm where the hand mesh begins, not at its closed tip.
        body_prof = profile(bt, br, ba, (bt > hand_start - .010) & (bt < hand_start + .001))

        ratio = hand_prof * overlap / body_prof
        # Ramp up to the hand's profile at the join; the capped tip beyond it scales
        # fully and stays hidden inside the hand mesh.
        w = np.clip((bt - (hand_start - blend_length)) / blend_length, 0, 1)
        w = w * w * (3 - 2 * w)
        k = np.interp((ba + np.pi) / (2 * np.pi) * bins, np.arange(bins + 1), np.r_[ratio, ratio[0]])
        scale = 1 + w * (k - 1)
        # Past the join, tuck the arm's capped tip inside the hand mesh so the body
        # outline drawn around that tip is hidden too.
        tuck = np.clip((bt - hand_start) / max(body_end - hand_start, 1e-6), 0, 1)
        scale *= 1 - tuck * (1 - tip_inset / overlap)
        d = bco[arm] - head
        t = d @ axis
        radial = d - np.outer(t, axis)
        new[arm] = head + np.outer(t, axis) + radial * scale[:, None]
        report[side] = dict(moved=int((w > 0).sum()), join_gap_cm=round(float(hand_start - body_end) * 100, 2),
                            mean_ratio=round(float(ratio.mean()), 3))

        # Skin weights: the body arm follows "Forearm 1", the hand mesh's forearm the
        # twist bones, so any wrist pose opens the join. Blend the body's weights
        # toward the nearest hand vertex across the same ramp.
        hidx = np.where(hside)[0]
        ring = hidx[ht < hand_start + weight_ring]
        aidx = np.where(arm)[0]
        for i in np.where(w > 0)[0]:
            nearest = ring[np.argmin(((hco[ring] - new[aidx[i]]) ** 2).sum(1))]
            weight_plan.append((int(aidx[i]), float(w[i]), int(nearest)))
    local = np.array([(b_from_rig @ Vector(p))[:] for p in new])
    for name in body_meshes:
        obj = bpy.data.objects[name]
        assert len(obj.data.vertices) == len(local), name
        obj.data.vertices.foreach_set("co", local.ravel())
        obj.data.update()
        _blend_weights(obj, hands, weight_plan)
    return report


def _blend_weights(obj, hands, plan):
    hand_names = {g.index: g.name for g in hands.vertex_groups}
    names = {g.index: g.name for g in obj.vertex_groups}
    for vi, w, hi in plan:
        mixed = {}
        for g in obj.data.vertices[vi].groups:
            mixed[names[g.group]] = mixed.get(names[g.group], 0) + (1 - w) * g.weight
        for g in hands.data.vertices[hi].groups:
            mixed[hand_names[g.group]] = mixed.get(hand_names[g.group], 0) + w * g.weight
        total = sum(mixed.values()) or 1.0
        for g in list(obj.data.vertices[vi].groups):
            obj.vertex_groups[g.group].remove([vi])
        for name, value in mixed.items():
            if value > 1e-4:
                group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                group.add([vi], value / total, "REPLACE")


def main():
    import bpy

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("blend", type=Path)
    parser.add_argument("--rig", default="zen")
    args = parser.parse_args()
    bpy.ops.wm.open_mainfile(filepath=str(args.blend))
    print("WRIST", blend_wrist_seam(args.rig))
    bpy.ops.wm.save_mainfile()


if __name__ == "__main__":
    main()
