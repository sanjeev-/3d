# Motion capture and default character rig

## Source videos

Each project has `reference/mocap/` (singular `reference`, consistent with the
existing layout). `tools/studio new NAME` creates it. Python:
`project("poc_mystery_remake").mocap`. Store source videos here and generated
captures under `shots/<shot>/mocap/`. Reference videos use the existing DVC
reference-folder tracking; no upload or sync is performed by capture.

## Capture primitive

Install `pip install -e 'marionette[mocap]'`. MediaPipe is pinned to 0.10.32:
1.0.1 crashed in its Metal graph initialization on the test Mac. On this Mac,
MediaPipe and Blender need access to native graphics services outside the sandbox.
Download the pose-full and face `.task` models from Google's model pages:

- https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker
- https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker

From the studio root (replace the input filename with your uploaded take):

```sh
PYTHONPATH=marionette/src .venv313/bin/python -m marionette.mocap \
  projects/poc_mystery_remake/reference/mocap/sh010_take01.mp4 \
  projects/poc_mystery_remake/shots/sh010/mocap/take01.json \
  --pose-model scratch/mocap/models/pose.task \
  --face-model scratch/mocap/models/face.task \
  --overlay projects/poc_mystery_remake/shots/sh010/mocap/take01_overlay.mp4
```

The installed entry point is `marionette-mocap`. Python API:

```python
from marionette import capture_video, MotionCaptureClip, viktor_base_profile
clip = capture_video("take.mp4", pose_model="pose.task", face_model="face.task")
clip.save("take.json")
print(clip.report())
```

Versioned JSON carries seconds, source/sample FPS, model hashes, 33 image and
hip-relative world landmarks with confidence, and optional named facial scores.
No detection is represented by empty channels. The overlay is silent. Face
scores are raw detector outputs, not rig-calibrated expressions. Single-person,
constant-frame-rate input only; no identity association between separate pose
and face trackers. No hand-landmarker/finger capture yet. Source world positions
are inferred hip-relative metres, not global translation, foot contacts or
reliable depth. Detection coverage does not measure anatomical accuracy.

## Default rig contract

Recommendation: a Marionette semantic control layer with backend adapters.
For newly authored Blender characters, use Rigify as the open default, with an
Auto-Rig Pro adapter as an optional backend. Neither bone naming convention is a
universal interchange standard. `RigProfile` currently provides semantic bone
bindings, speech-property bindings, versioning and validation. Only Viktor's
native adapter is implemented; it is not an auto-rig generator.

Target contract for future adapters:

- Body: root, hips, spine/chest, neck/head, shoulder, hand/foot IK, poles,
  IK/FK switching and snapping, foot roll, twist and stretch settings.
- Hands: per-joint FK plus curl/spread controls; fingers need their own capture.
- Face: ARKit-style named expression coefficients, artist controls, eye aim,
  blink, brows, jaw, lips, cheeks and tongue. Calibrate each expression to the
  character's neutral pose, ranges and correctives. Keep speech/visemes separate.
- Animation: capture data -> confidence filtering/smoothing -> calibration ->
  rig-specific solve -> editable action -> artist cleanup and contact correction.

Auto-Rig Pro provides body/facial rigging, IK/FK tools and animation remapping:
https://www.lucky3d.fr/auto-rig-pro/doc/auto_rig.html
https://www.lucky3d.fr/auto-rig-pro/doc/remap_doc.html
Rigify provides a modular rig generation system, including a modular face:
https://docs.blender.org/manual/en/latest/addons/rigging/rigify/basics.html
ARKit facial coefficients provide useful channel semantics, not a complete rig:
https://developer.apple.com/documentation/arkit/arfaceanchor/blendshapelocation

## Viktor audit and experiment

The inspected asset has 959 bones, 498 marked deform, 72 drivers and 22 speech
properties. Native controls cover body IK, fingers, eyes/lids/brows, lips, jaw and
tongue. Preserve its corrective facial pose, weights and driver relationships.
The left middle finger lacks the generated FK helper used by the other fingers;
the profile explicitly maps its native bone. A bone mapping alone does not prove
that every facial/finger control is calibrated or ready for production.

`viktor_base_profile()` exposes 36 semantic controls plus 22 speech bindings.
`bake_hand_motion()` is an experimental seated hand-translation adapter, aligned
to the shot camera and calibrated to the first confident wrist/shoulder sample.
It copies the action, retains dialogue, limits displacement and holds missing
samples. It does not solve the whole body, wrist rotation, fingers or facial
expressions. Use a separate scene copy. Existing sources are unchanged.

The two existing dialogue renders were used only as smoke tests, sampled every
other frame: 157/157 pose detections on each, 0/157 face detections on each.
Mean landmarks above 0.5 confidence: base model 24.14/33; original Viktor 22.73/33.
These stylized seated renders cannot validate live-action retarget quality.
The intended performance test awaits a video in `reference/mocap/`.

The smoke-test sources are in `projects/poc_mystery_remake/reference/mocap/`
(`viktor_from_base_dialogue.mp4`, `viktor_tripo_dialogue.mp4`); their captures and
overlays are in `projects/poc_mystery_remake/shots/sh010/mocap/` (`base_*`, `original_*`).

The `viktor_from_base` asset, the `sh010_from_base` shot and its retarget test scene
have been retired. `viktor_base_profile()` still describes that rig's 22 `speech_*`
properties; the current Viktor (`assets/characters/viktor.blend`) uses ARKit face
shape keys instead, so the profile's speech bindings need retargeting before use.
