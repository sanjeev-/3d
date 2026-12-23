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

1. **Turn and talk motion tests on the base models.** VISION.md, Characters: "short motion tests (walk, turn, talk)";
   today only the walk exists. Add a turn-in-place (a 180° turn over about 2 s, weight shifting foot to foot) and a
   talk test (standing, a few seconds of the head, brows, jaw and hands moving as if speaking, no audio needed) as
   proposals on `style/base/male.blend` and `female.blend`, the same way the walk was built: the rig's own controls
   (`core/src/dolly_core/rigs/zen_base.json`), as actions next to the walk, never replacing it. Show them in the
   motion video (`motion_preview.py`) with a choice of test. They must pass the motion check (`motioncheck.py`: no
   slide on planted feet, no pops). Verify on Modal: `::script` to build and render each test from the real bases
   and look at the frames; worker tests. Lands as code; the owner approves the actions in Dolly.
2. **Eyes that look alive: blinks and eye movement, and a stare check.** VISION.md's realism bar ("no dead eyes").
   (a) A proposed change on a character that adds natural blinks (irregular, every 2–6 s, faster close than open,
   lids following the gaze) and small eye movements (saccades and holds) to a shot or motion test, using the face
   rig's own eye and lid controls; layered on top of existing face takes, never overwriting keys the filmmaker set.
   (b) The motion check flags a dead stare: no blink for more than ~8 s, or eyes fixed while the head turns.
   Verify on Modal: `::script` on a base model and on Viktor in sh010, render frames across a blink and check the
   lids close fully and the eyes track; core tests for the timing, worker tests.
3. **Body capture: no pops at lift-off.** VISION.md's realism bar ("no popping"). The motion check (2026-12-22) finds,
   on every keyed body capture (the synthetic walk on `style/base/male.blend`, default and tuned), a knee that snaps
   18–24° in one frame and a foot that jumps 30–38 mm off its path as each foot lifts off: the foot lock's release
   in `dolly_core.retarget` (the eased blend back to the free foot) and the 30→24 fps resample of a fast swing.
   Fix it in `retarget` (release over the blend window towards where the free foot is going, not where it was;
   resample a fast swing without aliasing), keeping planted feet at 0 mm. Verify with the motion check: core tests on
   the synthetic walk at 24, 30 and 60 fps, and on Modal `workers/tests/test_motion_check.py` asserting no
   `joint_pop` / `position_pop` on the keyed walk (worker tests with real Blender).
4. **More natural lip sync.** VISION.md gap 3 ("natural lip sync"). Today's lip sync places mouth shapes per sound;
   make it read as speech: shapes that blend into their neighbours (co-articulation, no snapping between visemes),
   the jaw leading the lips, closures (M/B/P) that fully close, and holds that relax during pauses. Work in the
   existing lip sync code (`dolly_core.performance`, `apply_performance.py`). Verify against the recorded takes in
   the project: on Modal `::script`, render a line of dialogue and check closures land on their sounds (within a
   frame) and no shape changes by more than a set amount in one frame; core and worker tests.
5. **Motion check for every character in a shot, on the timeline.** VISION.md milestone 2 ("review tools that prove
   it shot by shot"). Run the motion check (`dolly_worker.motion.motion_check`, per CHAR collection, over the shot's
   frame range) when a shot's Scene sheet is derived (`derive.scene`, CPU) and show each issue as a mark at its frame
   on that character's lane in the scene workspace timeline ("left foot slides 14 mm", "right knee pops"), with a
   count per shot on the Board. Report only. Verify on Modal with sh010 (seated Viktor: no slide expected) via
   `::script`, and a worker test.
6. **Camera proposals: say when something blocks the face.** VISION.md's propose → approve. A proposed set-up can put
   furniture between the lens and the subject (sh010's low angle has the table edge across the frame, 2026-12-22).
   In `shot_camera.py`, after placing, cast rays from the camera to each subject's eyes and head top (and a few points
   down the body for wider sizes) and list what's in the way on the change card ("the table covers Viktor's chest").
   Report only: never move the camera to avoid it. Verify on Modal by rendering sh010 through the low-angle proposal
   (`::script`) and checking the named blocker is the one in the frame; core/worker tests.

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
