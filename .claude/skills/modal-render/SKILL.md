---
name: modal-render
description: Render EEVEE frames or still batches on Modal GPUs instead of locally. Use when a render job is large (more than ~20 frames or stills, e.g. a shot's animation, a pose/turntable test sheet, golden images) or the local Blender is slow or busy.
---

# EEVEE renders on Modal

Local EEVEE takes about 30 s per 1080p frame, and running several Blender processes at once slows each
one down. On Modal (L4 GPU, Blender 5.1.1) the first frame in a container takes about 2 minutes because
shaders compile; after that each frame takes about 3 s. Measured on 2026-10-07: 240 frames in
30-frame chunks across 8 containers took 7.7 minutes wall time. A 50-still pose sheet in script mode
(7 groups, 58 MB .blend upload) took 3:49 wall time, against about 13 minutes locally.

**Rule of thumb:** use Modal when a job has more than ~20 images. Keep jobs under that local, because
the 2-minute shader compile makes a small Modal job slower than a local render.

Use `modal_eevee.py` in this directory. `marionette.modal_render` uses the same image (its
`BLENDER_VERSION` pin matches the local Blender), but it is built for Cycles and renders one frame per
container. It also uploads only the main .blend, so linked libraries are missing. Use it only for
library callers that already depend on it.

**Blender version:** both files pin Blender 5.1.1, the same as `/Applications/Blender.app`. When the
local Blender is upgraded, update the version in the wget URL in `modal_eevee.py` and `BLENDER_VERSION`
in `modal_render.py`. A container running an older Blender can't open files saved by a newer one.

## Run it

From the repo root (the CLI is in the project venv, and Modal auth is already set up):

```sh
# Animation: one container per contiguous chunk of frames
.venv313/bin/modal run .claude/skills/modal-render/modal_eevee.py::frames \
    --blend projects/<project>/shots/<shot>/<shot>.blend \
    --deps projects/<project>/assets/sets/<set>.blend,projects/<project>/assets/characters/<char>.blend \
    --first 1 --last 240 --chunk 30 --out scratch/<shot>_frames

# Stills from your own bpy script (pose tests, turntables, contact sheets):
# one container per ';'-separated group
.venv313/bin/modal run .claude/skills/modal-render/modal_eevee.py::script \
    --blend projects/poc_mystery_remake/assets/characters/viktor.blend \
    --script <scratchpad>/harness.py --groups "rest,arms_up,arms_forward;squat,sit;head_turn,head_down" \
    --out <scratchpad>/out
```

- **Script mode:** the script runs as `blender -b <blend> --python <script> -- <outdir> <group>`. Read
  `sys.argv` after `--`, write image files into `<outdir>`, and treat `<group>` as your own selector
  (for example, which poses to render). The function prepends a GPU probe line to the script.
- Run long jobs with Bash `run_in_background`. Each chunk prints
  `[label] N files rc=0 GL_RENDERER NVIDIA L4/PCIe/SSE2 OPENGL` as it lands.

## Gotchas

- **Dependencies.** Pass every linked library in `--deps` (comma-separated). Files keep their
  repo-relative paths on the volume, so relative links such as `//../../assets/sets/x.blend` still
  resolve. External textures outside the repo won't be found: pack them into a copy of the file first
  (`bpy.ops.file.pack_all()`, then save to scratch) and upload that copy. Before a run, list
  `bpy.data.libraries` and images whose `packed_file` is None to see what's needed.
- **Chunk size.** Use large contiguous chunks (`--chunk 20`–`40`) so each container pays the shader
  compile once. Don't use one container per frame. In script mode, put several stills in each group.
- **10-GPU account limit.** The Modal account allows 10 GPUs at a time, shared by every running app,
  including jobs from other Claude sessions. Both scripts set `max_containers=10`, so plan for at most
  10 chunks running at once (e.g. 240 frames → `--chunk 24`). If a run prints nothing for a long time,
  run `.venv313/bin/modal app list`: another app with 10 tasks means your calls are queued, not broken.
  Don't stop another session's app to make room; ask the user first.
- **No L4 capacity.** Modal sometimes has no free L4s; `modal app logs <app id>` then shows "waiting to be
  scheduled on a GPU_L4 worker" and nothing renders. `modal_eevee.py` asks for `GPUS = ["L4", "A10G", "L40S"]`
  in that order, so Modal falls back to another type. Check the GPU line to see which one a chunk got.
- **Stay online.** The local `modal run` must stay connected for the whole job. If the Mac loses its network
  connection (or sleeps), Modal stops the app within seconds, the containers are cancelled, and the local
  process then hangs, retrying with `ConflictError: App state is APP_STATE_STOPPED` without exiting. If a run
  has been quiet for much longer than expected, grep its log for `APP_STATE_STOPPED`, kill it and rerun.
- **Check the GPU line.** If a chunk reports `llvmpipe` or `GL_RENDERER unknown`, EEVEE fell back to
  software rendering or failed. The usual cause is a missing EGL vendor file or GL library in the image.
- **Engine.** Frames mode forces `BLENDER_EEVEE`. Never switch to Cycles to make a render faster.
- **Volume.** Uploads go to the `marionette-assets` volume under `repo/` and are overwritten on each run.
  Don't use it as storage; outputs come back to `--out`.
- **Outputs.** Write outputs to `scratch/` or the session scratchpad, never into git (see the
  no-large-files rule).
- **Smoke test.** For a new kind of job, first run a single short range (e.g. `--first 1 --last 2`) to
  catch missing dependencies before starting the whole batch.
