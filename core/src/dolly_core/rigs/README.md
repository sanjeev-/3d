# Rig skeletons

`zen_base.json`: the body skeleton of the base models' rig (base_male and base_female use the identical rig),
exported from Blender on 2026-12-20, so code that maps motion onto the rig can be built and tested without Blender.

- `bones`: name, parent, `deform`, rest `head`/`tail` and `matrix_local` (armature space, Blender axes: Y along the
  bone), `rotation_mode` and constraints (the four limbs have 2-bone IK, `ik_fk_* 1.002`, targeting
  `cont_ik_fk_* 1.003` with pole `cont_ik_fk_* 1.004`). Face and hair bones are left out.
- `matrix_world`: the rig object's transform (it is scaled), so world = matrix_world × armature space.
- `keyed_by_walk`: the controls the base walk animates, and which channels. Motion written for this rig should drive
  the same controls (hips, spine 2–3, neck, head, the IK targets and poles), so it can be hand-tuned the same way.

Re-export after changing the rig (a Blender script that writes this format lives in the git history of this file).
