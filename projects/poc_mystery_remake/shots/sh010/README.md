# SH010 — Viktor waits

> MEDIUM WIDE, LOW. Viktor sprawls on a leather chair, arms spread across both rests. He stares at the empty chair opposite.

(`script/exports/POC_Mystery_Reshoot.fdx`, first lounge scene.)

`sh010.blend` is the shot. Edit it directly in Blender.

- **Set:** the whole lounge, linked from `../../assets/sets/lounge.blend` (`Lounge` and `Furniture` collections,
  `Lamp light`, `World`). Edit the set there; the shot picks it up on reload.
- **Viktor:** appended from `../../assets/characters/viktor.blend` (collection `CHAR • Viktor`, rig `Viktor_Rig`),
  seated in Armchair 1. Body controls are in the Arm, Spine/Spline, Leg and Fingers bone collections. The Face
  collection is hidden because the face is driven by ARKit shape keys. The shot keeps its own Viktor materials
  (scene-light wiring). Both hand controls have `follow_chest` at 0, so the hands stay planted on the armrests
  when the spine moves.
- **Face:** keyed from the Live Link Face take in `mocap/sh01_arkit_mocap/` (calibrated to neutral, jaw ×2.5, lip
  channels ×0.6), with the take's audio on the sequencer. No head rotation was recorded.
- **Camera:** focus follows Viktor's left eye (`Viktor_Rig` bone `L EyeA 1`) at f/1.4.
- **Render:** `sh010_take4.mp4` (rig v2, focus on Viktor). Earlier renders: `sh010_take3_v2.mp4` (focus on the
  glass), `sh010_take3.mp4`, `sh010_face_mocap.mp4`.

Missing screenplay prop: a black envelope.

Rig note: on the v2 rig, the elbows and knees point at their pole targets. The take's elbow poles are keyed per frame
and the knee poles are posed, so the poses match the original v1 take. The pre-v2 shot is
`scratch/backups/sh010_pre_viktor_v2.blend`.
