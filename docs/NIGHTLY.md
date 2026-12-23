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

1. **Every night's work arrives as a new version to review: Approved vs Latest.** Owner's request (2026-12-23),
   VISION.md's propose → approve. Today overnight work lands as code only, so the base models in Dolly never change
   and the owner can't tell what's new. Make each base model (and later each character) show two versions:
   **Approved** (the file in the project's current revision: what the owner approved) and **Latest** (the newest
   pending proposal for that file, with its review), side by side on the review page with Approve / Reject, and a
   "Latest: <date> · <what's new>" line on the Style card. Keep older pending proposals reachable, not hidden.
   Producer: a **refresh** job in `workers/app.py` (`refresh_bases`) that reads the current files from the S3
   manifest (`manifests/<project>.json`), applies every *upgrade* the worker code now has that the file doesn't
   (a small registry, each with an id and version, recorded in the .blend's custom properties: e.g. turn and talk
   motion tests, the eyes layer on the motion tests), and, if anything changed, sends one proposal through the
   existing events queue (`from_proposal`, the summary listing each upgrade in plain words) and then starts the
   review renders + AI review on it, so the Latest version always comes with its review. Nothing changes if no
   upgrade applies (no empty versions). It runs after each deploy: add `tools/deploy-workers` (runs `modal deploy
   app.py`, then spawns `refresh_bases` for each project) and a Modal cron fallback at 7:45 AM America/New_York.
   Never applies anything: the owner approves. Budget: counts against the budget meter; skip if over it. Verify:
   backend tests for Approved/Latest and from_proposal, worker tests with moto S3 and a fake queue, the upgrade
   registry on the real base models on Modal via `::script` (applied once, idempotent), and the review page in the
   browser (screenshot). Document the new deploy command in docs/DEPLOY.md and the report.
2. **Body capture: land on the heel, no knee pop at landing.** VISION.md's realism bar ("no popping"). Lift-off is
   fixed (2026-12-23), but a foot that lands flat on a straight leg still pops the knee at 24 fps (the motion check on
   the keyed synthetic walk: one 14–16° knee pop at a landing). In `dolly_core.retarget`, mirror tonight's ball-of-foot
   roll at landing: while the heel is down and the toes still up, hold the heel and roll the ankle over it into the
   flat plant; give `synthetic_capture`'s walk a heel strike (toes up 10–15°, flat after ~12% of the stance) so the
   test motion itself doesn't pop. Keep planted feet at ≤ 0.5 mm and the lift-off tests passing. Verify: core tests at
   24/30/60 fps, and on Modal `workers/tests/test_motion_check.py` asserting no `joint_pop` anywhere on the keyed walk.
3. **Motion check: hands that pass through the body.** VISION.md's realism bar and milestone 2 (review tools that
   prove it). A hand inside the torso or a thigh reads as amateur. In `blender/motion_check.py` sample a few body
   capsules from the rig's bones (spine, thighs) and in `dolly_core.motioncheck` flag a wrist or fingertip inside one
   for more than a frame ("left hand inside the torso, frames 40–52"), report only, shown wherever the check is
   (review renders, body changes, motion tests, the timeline). Verify on Modal: the base walk and the talk test
   (none expected), and a deliberately crossed arm keyed by a `::script` (flagged); core tests.
4. **Review renders include the turn and talk tests.** VISION.md, Characters ("short motion tests ... for review").
   When a base model or character has motion tests (`Zen • turn in place — motion test`, `Zen • talk — motion test`),
   `review_renders.py` renders them too (full body for the turn, waist up for the talk, as `motion_preview.py` frames
   them), the Review page shows them next to the walk, each with its motion check, and their stills go to the AI
   reviewer with the others. Verify on Modal: review renders of the base male with tests added (`::script`), frames
   looked at; worker tests (`test_review.py`). No AI call is needed to verify the renders.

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
- 2026-12-23 · `4d5ed64` · **Camera proposals say what's in the way.** After placing, rays from the lens to each subject's eyes, head and body; the change card names what they meet ("the table covers Viktor's chest"). sh010's low angle: nothing in front of Viktor (checked on renders); a crate in front of his face is named. Needs `modal deploy` (`shot_camera`).
- 2026-12-23 · `65b087f` · **Motion check for every character, on the timeline.** Measured with each Scene sheet; rings on each character's lane at the issue's frame (click to go there), a count per shot on the Board. Needs `modal deploy` (`derive_scene`, `apply_scene`).
- 2026-12-23 · `1db40e7` · **More natural lip sync.** Coarticulation (a dominance model), the jaw leading by 40 ms, every M/B/P closed on its frame, pauses easing to rest, no step over 0.35 a frame. sh010's recorded line on Viktor: 8/8 closures on their frame. Needs `modal deploy` (`perf_apply`).
- 2026-12-23 · `885ed79` (+ `f0a152d`, `7428f13`) · **Eyes that look alive.** Shot Performance → Eyes → Propose blinks and eye movement: an additive NLA layer over the face (take untouched): blinks that close fully and come every 2–6 s, saccades when the take's eyes are still, eyes leading head turns, lids following the gaze. The motion check flags a dead stare and fixed eyes. Motion tests now carry the eye layer too. Needs `modal deploy` (new `perf_eyes`).
- 2026-12-23 · `efc50e8` · **Turn and talk motion tests.** Review page → Propose turn and talk tests: a 180° turn in place and a talk (face too) as new actions next to the walk, each motion-checked and filmed; Walk / Turn / Talk tabs on the change card. Needs `modal deploy` (new `motion_tests`, `change_motion` takes tests) and `migrate` (changes 0004).
- 2026-12-23 · `3712264` · **Body capture: no pops at lift-off.** Curved resample, plants that end when the foot moves against the body, a quintic ease out of the lock, the ball held while the heel rolls, a soft reach. Keyed synthetic walk at 24 fps: no lift-off pops, planted feet ≤ 0.5 mm. Still: a flat-footed landing on a straight leg can pop the knee. Needs `modal deploy` (perf_retarget).
- 2026-12-22 · `38b43a2` · **A camera set-up from the script's own shot marks.** Shot editor: what the cut line says (size, angle, who; guesses listed) and Propose camera from the script, a reviewed change with before/after frames. Needs `modal deploy` (new `shot_camera`).
- 2026-12-22 · `097b735` · **Body keyframes: tune before Apply.** Trim, smoothing strength and foot locking under a body reference, and the plan's stick figure (side and front, scrubbable) before Apply. Needs `modal deploy` (`perf_retarget` takes options).
- 2026-12-22 · `b3fb2dc` · **Body capture on a travelling rig: the feet skated.** The base walk's object travel is cancelled when the capture drives the hips, so planted feet stay planted in the world (0 mm on the base male, was 351 mm). Needs `modal deploy`.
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
