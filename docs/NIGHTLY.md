# Overnight backlog

The nightly cloud routine ("Dolly overnight", 1:00 AM New York) reads this file, starts with the top three tasks it
can finish and verify on its own, then keeps working down the list all night: until the list runs out, it hits a
usage limit, or 7:30 AM, when it writes the morning report as a Claude Doc. Edit this list freely: reorder it, add
tasks, or move something to **Not overnight** to keep the routine off it. Keep the Ready list stocked: an empty list
ends the night early.

Read `VISION.md` first: it says where Dolly is going and what matters most. Order this list by it, and when you add
tasks, add ones that close its gaps (top of its gap list first).

A task is eligible only if it can be done and verified from the cloud sandbox: this repository plus, when the
routine's environment has a Modal token (MODAL_TOKEN_ID / MODAL_TOKEN_SECRET), real Blender 5.1.1 with a GPU and the
real project files through `workers/nightly.py` (read its docstring): `workers/nightly.py::tests_start` / `::tests_result` run the
worker tests, `::render` renders a project file at its current revision, `::script` runs a bpy script on one and
returns what it wrote. Those are read-only: nothing at night commits a revision, writes project files, deploys
(`modal deploy`), calls the live `dolly-workers` app or touches Modal secrets. Without the token, Blender work is not
eligible. No creative decisions (DOLLY.md section 3, VISION.md: Dolly proposes, the filmmaker approves; nothing is
created automatically).

## Ready (top first)

1. **Body capture on a rig whose object travels: the feet skate.** Found by the motion check (2026-12-22): the base
   models' walk action keys the rig *object's* location (about 2 m over the walk) as well as the bones, and
   `apply_body.py` keys the capture's own travel on the bones (hips_from "capture"), so in world space the two add up
   and every planted foot slides by the object's speed (351 mm per plant on `style/base/male.blend`). Fix in
   `apply_body.py`, without touching the object's keys (anything outside the plan stays as it was): when the capture
   drives the hips, cancel the object's travel since the start frame by offsetting the hips and IK targets/poles in
   armature space frame by frame (as the hips_from "file" shift does), so the world feet land where the capture put
   them. Verify on Modal: `workers/tests/test_motion_check.py::test_the_check_catches_capture_travel_on_top_of_the_base_walks_object_travel`
   flips to "no slide" (rename it), and test_body's existing assertions still hold.
2. **Body keyframes: tune before Apply.** Body mocap (2026-12-21) applies a fixed retarget. In the Performance panel,
   before Apply: trim (first/last captured frame), smoothing strength, foot locking on/off, and a stick-figure
   preview of the plan (an SVG of the targets from the side and front, scrubbable), so the transfer is checked and
   tuned before anything is keyed. `perf.retarget` takes the options and records them with keys.json. Technical
   settings only (no look or performance choices). Core + backend + frontend + tests with synthetic captures; verify
   one tuned plan on `style/base/male.blend` with `::script`.
3. **A camera set-up from the script's own shot marks.** VISION.md's "propose → approve everywhere: … a camera
   set-up". When a shot's lines carry a size or angle (`MEDIUM WIDE, LOW:`, `CLOSE ON VIKTOR`), propose a camera that
   frames the shot's characters that way (lens and distance from the size, height from the angle, aimed at who the
   mark names; neutral eye-level medium when the script is silent, marked as a guess), as a reviewable change to the
   shot file, never applied without approval. Deterministic (`dolly_core`), a bpy script that places the camera on a
   copy, and a "Propose camera from the script" button in the shot editor. Verify on Modal: render sh010 through the
   proposed camera with `::render`/`::script` and look; tests for the size/angle parsing and placement maths.

## Not overnight (needs the Mac or a decision)

- Content work that should land in the project as proposals (agent fix passes, realism reviews of real renders,
  turnarounds): Dolly runs those itself on Modal (overnight fix rounds, once built), not the code routine, which is
  read-only on project files.
- Look decisions (how thick the lines are by default, a material's shadow push): the owner's.
- **Variable line thickness (the Blender side).** Needs a decision first: how much a line thickens and thins (by
  distance, by its angle to the camera). Findings (2026-12-21): character outlines are *ASW Outline OffsetOnly*
  geometry-nodes shells ("… out" objects) whose Thickness input can read a per-vertex attribute, and the group has
  its own Camera / Enable Distance Scaling inputs (Camera is empty in today's files); sets use inverted-hull Solidify
  (and Displace) modifiers. With the amounts chosen, the routine can build it (a weight attribute before each outline,
  only when the setting is on) and verify it on sh010 and a base model.
- Scrivener snapshot before Save to Scrivener (needs a real snapshot's on-disk format from your Scrivener).
- Fixing the OpenAI key (`dolly-openai` Modal secret): only you can.

## Done
- 2026-12-22 · `4a56e3d` · **Motion check: foot slide and knee pops, measured.** Review renders measure the walk and body changes measure the keyed rig: plants, slide (mm), knee/elbow pops, flipped knees, hips travel; on the Review page and the change card. Needs `modal deploy`. Found: capture travel stacks on the base walk's object travel (now task 1).
- 2026-12-21 · `8d0678d` · **Style settings: animate on twos (the Blender side).** Shot renders on twos render every other frame and hold each for two; sound untouched. Needs `modal deploy`. (Variable line thickness parked: a look decision.)
- 2026-12-21 · `f2dc188` · **Shot notes and approvals.** Notes (open/resolved) and Approve this shot (cleared when the file changes) in the shot workspace; counted on the Board; listed in What changed.
- 2026-12-21 · `a65db20` · **Dialogue by character.** Character page → Dialogue: every line in script order with its shot, the voice and its readiness, and recorded takes (heard or not).
- 2026-12-21 · `f76da37` · **Realism issues across versions.** Review page tags each issue still there / new against the previous review and lists what was fixed; the change card shows the same.
- 2026-12-21 · `0217a49` · **Overnight fix rounds.** Review page → Run fix rounds (focus, rounds, caps): agent → review renders → AI review per round in one Modal call; each round a reviewed change, approve one. Needs `modal deploy` (`character_rounds`, `rounds_renders`).
- 2026-12-21 · `48d25ea` · **Body mocap onto the rig.** Make keyframes on a body reference (planted feet, root travel, rig proportions; unseen limbs left alone), Apply as a reviewed change. Needs `modal deploy` (new `perf_retarget`, rig JSON in the image).
- 2026-12-20 · `627e39c` · **Proposals from the script (characters and sets).** Characters and Sets list what the script needs, quoting its lines, with Approve (spec only) and Dismiss/Restore.
- 2026-12-20 · `1a309cb` · **Proposals get a review.** An agent's fix from a review is rendered and AI-reviewed before you look; the change card shows verdict and scores before → after. Setting in Meta (default on).
- 2026-12-20 · `c8059f1` · **Review history.** Score chart across reviewed versions on the Review page; latest verdict and approval on Style's base models.
- 2026-12-20 · `18e0810` · **Scope by default.** Project delivery format in Meta (default 1920×804 at 24 fps) used by new shot files; shown in the shot workspace.
- 2026-12-20 · `686587e` · **Style settings: animate on twos and variable line thickness.** Plumbing, UI and tests; the worker ignores on_twos safely until the Blender side lands (daytime).
- 2026-12-20 · `7e70b0c` · **Character voices (data and UI).** Voice panel on the character page, recordings upload, provider interface with a fake provider; no real provider calls.
- 2026-12-20 · `d579091` · **Review board.** Board page: every shot's latest render, status and pending approvals, filterable by scene and status.
- 2026-12-20 · `2bd6d24` · **Versions and "what changed".** Side-by-side synced compare of a shot's renders; What changed page (1/3/7 days) of revisions, decisions, agent work, renders and script imports.
- 2026-12-20 · `6569bed` · **Budget meter.** Estimated Modal spend this month vs the budget in Meta (rates configurable), Claude as plan usage, top-bar chip past 80%, confirm before starting jobs when over.
- 2026-12-20 · `0e841f9` · **Continuity checks (data level).** Wardrobe, presence and time-of-day checks across a scene's shots; report only, shown on the Board.
- 2026-12-20 · `3e25849` · **Script doctor: "Approve all like this".** One button per group of the same fix, approved as a batch with Undo all.
- 2026-12-20 · `9e116ef` · **Face takes on the timeline.** Applied ranges recorded when perf.apply finishes; a face lane under each character, marked until approved.
- 2026-12-20 · `e5476bc` · **Phase 10, part 1: production config.** Frontend (nginx) and backend images, docker-compose.prod.yml, deploy settings, docs/DEPLOY.md; check --deploy clean; stack built and run locally.
- 2026-12-20 · `b196d57` · **Phase 10, part 2: Terraform (written, not applied).** infra/terraform passes fmt -check and validate; ~$75/month if applied (owner's decision).
- 2026-12-20 · `2767ce1` · **Phase 10, part 3: GitHub Actions CI.** Core, backend (Postgres service), frontend, Terraform checks on every push; images built on main, not pushed.
- 2026-12-20 · `7e1d86b` · **Scenes list: tidy the status column.** Short one-line labels (needs Mira's .blend +1), full text in the tooltip.
- 2026-12-20 · `056d625` · **Golden-image style check, part 1.** Comparison (SSIM + Lab ΔE, score and heat map, numpy only), reference-still model and API; rendering is daytime.
- 2026-12-20 · `f9e1e22` · **Test gaps.** Helper checkout/save rules (fake API), toEdits (Node test runner, npm test), Resolve FCPXML/EDL at 23.976.
