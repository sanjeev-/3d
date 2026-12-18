"""Semantic rig profiles. Distinct from rigs.py, which contains light rigs.

A profile describes a rig's control surface, not its mesh topology. Facial
expression channels require per-character calibration; speech visemes remain a
separate layer. Native bone names are never treated as an interchange standard.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RigProfile:
    name: str
    controls: dict[str, str]
    speech: dict[str, str] = field(default_factory=dict)
    version: int = 1

    def validate(self, bone_names, property_names=()):
        bones, props = set(bone_names), set(property_names)
        return {"missing_controls": {k: v for k, v in self.controls.items() if v not in bones},
                "missing_speech": {k: v for k, v in self.speech.items() if v not in props}}

    def inspect(self, rig):
        if rig.type != "ARMATURE":
            raise ValueError("Expected a Blender armature")
        return {"profile": self.name, "version": self.version, "rig": rig.name,
                "bones": len(rig.pose.bones),
                "deform_bones": sum(b.use_deform for b in rig.data.bones),
                **self.validate(rig.pose.bones.keys(), rig.keys())}


def viktor_base_profile():
    controls = {"root": "Root", "hips": "C Hips 1", "spine": "C Spine 1",
                "chest": "C Spine 3", "neck": "C Neck 1", "head": "C Head 1",
                "jaw": "C Jaw", "tongue": "C TongueA 1"}
    for side in ("L", "R"):
        for semantic, native in (("hand_ik", "UpperArm 1.003"),
                                 ("elbow_pole", "UpperArm 1.004"),
                                 ("foot_ik", "Thigh 1.003"),
                                 ("knee_pole", "Thigh 1.004")):
            controls[f"{semantic}.{side}"] = f"cont_ik_fk_{side} {native}"
        for semantic, native in (("eye", "EyeA 1"), ("brow", "BrowC 1"),
                                 ("upper_lid", "UpperEyelids"),
                                 ("lower_lid", "LowerEyelids"), ("mouth_corner", "LipCorner")):
            controls[f"{semantic}.{side}"] = f"{side} {native}"
        for finger, native in zip(("thumb", "index", "middle", "ring", "pinky"), "ABCDE"):
            controls[f"{finger}_fk.{side}"] = f"fk_{side} Finger{native} 1.001"
    visemes = "AA AE AH EH EE IH OH OO UH ER W Y MBP FV TH TDN L SZ SHCHJ KGNG H R".split()
    # This base has no generated FK helper on the left middle finger.
    controls["middle_fk.L"] = "L FingerC 1"
    return RigProfile("viktor_native_v1", controls, {v: f"speech_{v}" for v in visemes})


def bake_hand_motion(clip, rig, profile, *, scene, start_frame=1, gain=1.0,
                     confidence=.7, max_displacement=.15):
    """Experimental seated hand translation pass; preserves the current pose.

    Calibrates each wrist against its first confident shoulder-relative sample.
    Uses camera axes and original IK offsets. No wrist orientation, finger solve,
    root tracking or contact solve. Unreliable samples hold the last pose. Call
    in a COPY of the shot; keys are added to a copied action, retaining dialogue.
    """
    import bpy
    from mathutils import Vector
    if not scene.camera:
        raise ValueError("A scene camera is required to align capture axes")
    if not 0 <= confidence <= 1 or gain < 0 or max_displacement <= 0:
        raise ValueError("Invalid retarget settings")
    missing = profile.inspect(rig)["missing_controls"]
    if missing:
        raise ValueError(f"Rig profile does not match: {missing}")
    if rig.animation_data and rig.animation_data.action:
        rig.animation_data.action = rig.animation_data.action.copy()
    camera = scene.camera.matrix_world.to_quaternion()
    to_rig = rig.matrix_world.inverted().to_3x3()
    base = {side: rig.pose.bones[profile.controls[f"hand_ik.{side}"]].matrix.copy()
            for side in ("L", "R")}
    calibration, held, counts = {}, {}, {"L": 0, "R": 0}
    for sample in clip.frames:
        frame = start_frame + sample.time * scene.render.fps / scene.render.fps_base
        scene.frame_set(int(frame), subframe=frame % 1)
        for side, shoulder, wrist in (("L", 11, 15), ("R", 12, 16)):
            valid = sample.world_pose and all(min(sample.pose[i].visibility,
                sample.pose[i].presence) >= confidence for i in (shoulder, wrist))
            if valid:
                a, b = sample.world_pose[shoulder], sample.world_pose[wrist]
                relative = Vector((b.x-a.x, -(b.y-a.y), -(b.z-a.z)))
                calibration.setdefault(side, relative.copy())
                delta = (relative - calibration[side]) * gain
                if delta.length > max_displacement:
                    delta *= max_displacement / delta.length
                held[side] = to_rig @ (camera @ delta)
                counts[side] += 1
            bone = rig.pose.bones[profile.controls[f"hand_ik.{side}"]]
            matrix = base[side].copy()
            matrix.translation += held.get(side, Vector((0, 0, 0)))
            bone.matrix = matrix
            bpy.context.view_layer.update()
            bone.keyframe_insert("location", frame=frame, group="Mocap hands")
    return {"confident_hand_samples": counts, "mode": "seated hand translation only"}
