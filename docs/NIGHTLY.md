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

**Reaching the files.** When a task improves what a base model (or character) file could contain (new motion tests,
an eyes layer, a fix to how motion is keyed), register it in `core/src/dolly_core/upgrades.py` (`UPGRADES`: the job
that builds it and the source files whose code makes it). After the owner deploys with `tools/deploy-workers`, Dolly
proposes it as a **Latest** version with its review, next to the **Approved** one. Work that never reaches a file
this way is invisible to the owner.

## Ready (top first)

1. **Motion check: stiff joints.** *(2026-12-27 to 2026-12-30: Modal still over its spend limit.)* *Built 2026-12-25 on branch `nightly/2026-12-25-stiff-joints` (core and frontend
   tests pass); Modal was over its spend limit, so it still needs the Modal checks below, then merge (tune
   `stiff_deg` if the real base walk's spine or elbows flag).* VISION.md's realism bar ("no stiff joints") and milestone 2. A limb that stays
   frozen while the body moves (an arm that doesn't swing in a walk, a spine or neck locked through a turn) reads as a
   default rig. In `dolly_core.motioncheck`, from the samples it already has, measure each knee, elbow, the spine
   (hips → chest → neck) and the head's turn against the hips' travel and turn; flag a joint that barely moves for
   more than ~1 s while the body does ("left arm doesn't swing, frames 20–68"), report only, shown wherever the check
   is. Verify: core tests; on Modal the base walk and the turn and talk tests (none expected) and the walk with one
   arm's keys removed by a `::script` (flagged).
2. **Body capture: keep the hands out of the body.** *Built 2026-12-25 on branch `nightly/2026-12-25-hands-off-body`
   (core, backend and frontend tests pass; Tune before Apply has the option); still needs the Modal check below,
   then merge.* VISION.md's realism bar and "body mocap must become keyframes on
   the rig". A performer whose proportions differ from the rig's puts a hand on their belly and the rig's hand goes
   inside it (the motion check now names this). In `dolly_core.retarget`, when the capture's wrist would end up inside
   the rig's torso or a thigh (capsules from the skeleton, sized like `motion_check.py`'s), push the hand target out to
   just above the surface along the capsule's normal, eased in and out like the foot lock; a tuning option ("keep the
   hands off the body", default on) recorded in the plan. Verify: core tests on a synthetic capture with hands on the
   belly and a deeper torso than the rig's; on Modal, keyed onto the base male: the motion check shows no
   `hand_in_body`.

3. **Body capture: the rig's own body from its mesh.** VISION.md's realism bar. After task 2: `perf_retarget` samples
   the rig file's torso and thigh capsules (`motion_check.py`'s `body_parts`, at the rest pose) and passes them as
   `retarget(body=...)`, so the hands are kept off the real body, not the skeleton's estimate (`body_capsules`);
   recorded in the plan's report. Verify: worker test on Modal that the capsules come back for the base male and a
   keyed hand-on-belly capture shows no `hand_in_body` and no wrist more than 4 cm off the surface.
4. **Head turn sampled on every rig.** VISION.md's "no stiff joints" and "no dead eyes". After task 1:
   `motion_check.py` samples the head's yaw even when the character has no ARKit eye keys, so the locked-head check
   (and the stare check's head turn) runs on every rig. Verify on Modal: the base male's turn test gives a yaw track
   of about 180°, the stiff check is clean on it, and a `::script` that keys the head locked to the hips is flagged.
5. **Review page: an AI issue takes you to what it names.** *(Suggested 2026-12-30; no Modal needed.)* VISION.md's
   realism review tools ("an AI reviewer that names what's off (and where, and when)"). Each issue's `where`
   ("turntable 90°", "walk frame 40", "talk 1.2 s", "expression: smile") becomes a link that shows that still, angle or
   expression, or seeks the walk or test video there and pauses (as motion issues do, `motion.ts` `frameTime`), from
   the review's own `renders.still_frames`; an unparseable `where` stays text. Verify: Node test for the parser on real
   `where` strings from the reviewer prompt's examples, `tsc`, `vite build`, checked in the browser.
6. **Characters list: each character's review at a glance.** *(Suggested 2026-12-30; no Modal needed.)* VISION.md's
   realism gap and feature scale. On Characters, each card with a .blend shows its latest review's verdict, whether the
   current version is reviewed and its look approved, and its walk's motion issues (Style's base-model cards already
   do this: `review.status_of`, `motion_changes.current_walk`), linking to its Review page; one query for the list.
   Verify: backend test (a reviewed and approved character, an unreviewed one, a new version since), `tsc`,
   `vite build`, checked in the browser.
7. **What changed: dialogue recorded.** *(Suggested 2026-12-30; no Modal needed.)* VISION.md's voices and "what
   changed since yesterday". Takes added to shots in the window (from the revisions' `performance.json` before and
   after), by character: "Viktor: 3 takes in sh010, sc01_sh020 · 5 more lines recorded (12 of 30)", linking to the
   character's Dialogue panel. Verify: backend test (two revisions in the window, one before it), `tsc`, `vite build`,
   checked in the browser.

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

- 2026-12-30 · `a6d5dd8` · **Board: one character's shots** (added and built the same night). A character filter (`?character=viktor`): only the shots they're in or speak in, each card with their own lines recorded and only the continuity issues that name them, with a line totalling their shots and lines. Backend and Node tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-30 · `b56e362` · **Recording sheet for a scene** (added and built the same night). The scene's shot editor counts its lines, speakers and recorded ones, and downloads the lines without a take as one sheet for a session with several actors (by shot, each with its speaker and the line it answers), every speaker included, even a cue with no character yet. Backend and Node tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-30 · `09a4f5d` · **Waiting for you: a finished fix-round run** (added and built the same night). One row per run with rounds to decide (not one per round): why it stopped, its best round's focus score against the start, and Approve round N on the row (saying the file becomes that round's version and the others conflict); left out when the file changed since. Backend tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-30 · `f9e28d6` · **Budget: where the month is heading** (added and built the same night). On Meta, next to the month's estimate, its pace to the month's end ("At this pace about $84 by Dec 31"; too early to say on the first day), flagged when it would pass the budget; the top-bar chip then shows too ("heading over"), the pace in its tooltip. Backend and Node tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-30 · `42d98b8` · **Board: each shot's dialogue** (added and built the same night). Each shot card says how many of its lines have a recorded take ("2 of 3 lines recorded"), the header totals them, and Needs you counts lines still to record once the shot has a file; from the Dialogue panel's own pass (every character at once, no sheets read). Backend and Node tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-30 · `d90220a` · **Fix rounds: the reviewer's issues round by round** (added and built the same night: the Ready list's other tasks need Modal). Each fix round's row says what the AI reviewer fixed, still finds and finds new against the round before (round 1 against the start), the texts in the tooltip. Node test; checked in the browser. No deploy needed (frontend only).
- 2026-12-30 · `2cc0159` · **Characters list: each character's dialogue at a glance.** Each card shows the voice (kind, ready or what's missing) and its lines recorded and takes that don't fit ("12 of 30 lines recorded · 2 takes don't fit"), linking to the Dialogue panel; every character counted in one pass over the script (each shot's sheet read once). Backend and Node tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-30 · `c07f816` · **What changed: overnight fix rounds in brief.** Under *Agent and review work*, a fix-round run says why it stopped (or failed after how many rounds), its best round's focus score against where it started, its motion ("Motion better: walk 3 → 1 issue") and how many rounds wait for you, linking to the best round's review. Backend and Node tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-30 · `70cfc9d` · **Review page: decide on a fix round from its row.** Each pending fix round has Approve / Reject on its row, saying what Approve writes; approving one marks the run's other rounds as conflicts at once (the run closes), and a round made from a file that changed since can't be approved and says why. Backend tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-29 · `bb765c3` · **Shot lists: who approved them, and when** (added and built the same night; VISION.md: "approvals that record who approved"). Recorded on each shot a list approval approves; shown in the shot editor and as one decision in What changed. Backend tests; checked in the browser.
- 2026-12-29 · `e25e431` · **Dialogue panel: a recording sheet** (added and built the same night). The character's lines without a recorded take as plain text to print or send: by scene and shot, each with its parenthetical, the line it answers and the shot's length. Backend and Node tests; checked in the browser.
- 2026-12-29 · `841cd79` · **Waiting for you: approve what the script needs** (added and built the same night: the Ready list's other tasks need Modal). Each character or set the script needs gets the Characters or Sets page's Approve (spec only) on its row, saying the file it writes. Backend test; checked in the browser.
- 2026-12-29 · `7f7cca7` · **Dialogue panel: each take against its shot, with its proposed start.** On the character page, each recorded take once, its speech as the Performance panel's bar between its shot's cuts, and the proposed start frame with Approve (then where its lip sync still sits). Backend test; checked in the browser.
- 2026-12-29 · `87ddd86` · **Waiting for you: decide from the list.** A proposed dialogue start frame and a scene's proposed shots get Approve right on the row, each saying what it writes; the same endpoints as the Performance panel and the shot editor, refused when the proposal changed (the shot list by a fingerprint, `as_proposed`). Backend tests; checked in the browser.
- 2026-12-29 · `601b3eb` · **Fix rounds: the motion check round by round.** On the Review page's fix-round runs, each round's walk and tests against the round before it (round 1 against the review the run started from): fixed / still there / new; under the rounds, whether motion got better ("Motion better: walk 3 → 1 issue"). Backend and Node tests; checked in the browser.
- 2026-12-28 · `d886161` · **What changed: a script import names the scenes and shots it touched** (added and built the same night). Each import lists the scenes it added, changed or removed, each changed scene with the shots whose lines changed ("lines changed in sh010, sc01_sh020"), and the shots a removed scene leaves behind. Backend test; checked in the browser. No deploy needed (restart the backend).
- 2026-12-28 · `5a50770` · **What changed: everything waiting for you** (added and built the same night). At the top of What changed, whatever the window: changes to review by target, proposed dialogue start frames, proposed shots by scene, characters and sets the script needs (not dismissed), open notes, each linking to where it's decided (`GET /waiting/`). Backend tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-28 · `22f2a39` · **Continuity: eyelines across a cut** (added and built the same night). The line between two characters crossed while one of them is off screen: a close-up of Mira looking screen right toward Viktor, then one looking screen left, or a reverse where both look the same way, is a note ("…looking at each other across a cut, they should look opposite ways"); on the Board and in `GET /continuity/`. From where they stand, not where their heads turn. Backend tests on synthetic sheets. No deploy needed (restart the backend).
- 2026-12-28 · `b3a9a70` · **Review page: the motion check in the review history** (added and built the same night: the Ready list's other tasks need Modal). Under the score chart, one line per measured motion across the reviewed versions: the walk's issues and its worst planted slide, each test's issues (lower is better). Backend and Node tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-28 · `437bbc0` · **Board: continuity on each shot, and "needs you".** Each shot card counts its continuity warnings and notes (messages in the tooltip) next to its motion issues and open notes; the **Needs you** tab shows only shots waiting on you and says why (changes to review, open notes, continuity warnings, a proposed shot, a rendered shot not signed off). Node tests (`src/board.ts`); checked in the browser. No deploy needed (frontend only).
- 2026-12-28 · `3838978` · **Dialogue: propose a start frame that fits.** For a take that starts before its shot, runs past its end or sits within 0.2 s of a cut (not one longer than the shot), the Performance panel proposes the smallest shift that clears both cuts by 0.25 s ("Start at frame 1031 instead of 1049"); Approve writes the take's `start_frame` as a revision, and a take with lip sync applied says to lip sync again. Backend tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-28 · `571f4ce` · **The motion check in What changed and on Style's base models.** What changed lists each finished review that measured motion, its walk's and tests' check against the previous version's review (fixed / still there / new, a Python twin of `motion.ts` `motionChanges`), and each base model's card on Style shows the current version's walk ("Walk · 2 motion issues · 1 fixed, 1 new since the last version"). Backend and Node tests; checked in the browser. No deploy needed (restart the backend).
- 2026-12-27 · `1cfd663` · **Performance panel: a take against the shot's cuts** (added and built the same night, after "dialogue that doesn't fit its shot"). Each dialogue take shows its speech as a bar between the shot's two cuts, and names what doesn't fit. Backend test; checked in the browser. No deploy needed (restart the backend).
- 2026-12-27 · `4a12f64` · **Jobs: what each job cost** (added and built the same night; VISION.md's budget: "Dolly should show what each job cost"). A Cost column on the Jobs list and, in a job's detail, "Modal ~$0.08 · 6.0 min on 1 GPU (estimate)", from the budget meter's estimate. Backend and Node tests. No deploy needed (restart the backend).
- 2026-12-27 · `299b70e` · **Review page: the motion check across versions** (added and built the same night). Against the previous version's review (or the one you compare with), each motion issue is tagged still there / new, fixed ones listed, and each foot's worst slide and joint's biggest jump show what they were ("14 mm (was 31 mm)"). Node tests. No deploy needed (frontend only).
- 2026-12-27 · `070f393` · **Review page: references side by side** (added and built the same night: the Ready list's other tasks needed Modal). Under the media, one reference image large (the character's own `refs/`, then the style's) beside the turntable at a chosen angle; the references the review's AI pass was given are marked. Backend and frontend tests. No deploy needed (restart the backend).
- 2026-12-27 · `f295c3c` · **Continuity: props across a cut.** On the same set, a shot's own object (not linked, not a floor) whose footprint centre moves more than 0.3 m between consecutive shots, or that is in the shots either side of one but not in it, is noted ("“Cup” moves 0.6 m between sh010 and sh020"); on the Board and in `GET /continuity/`. Backend tests on synthetic sheets. No deploy needed (restart the backend).
- 2026-12-27 · `c70b51d` · **Dialogue that doesn't fit its shot.** A recorded take with a transcript, where it sits in its shot (last applied frame, else upload frame), against the sheet's frames: speech longer than the shot, starting before it or running past its end is a warning; within 0.2 s of a cut a note ("Mira's take runs 4.2 s; sc01_sh020 is 3.0 s"). On the Board (and `GET /continuity/`) and the character's Dialogue panel. Backend tests on synthetic takes and sheets. No deploy needed (restart the backend).
- 2026-12-27 · `59c947b` · **Review page: a motion issue takes you to its frame.** On the Review page (walk and tests) and a change's test videos, each issue's frame, each foot's worst slide and each joint's biggest jump is a link that seeks the video there and pauses; a strip under the video marks each issue (marigold dot when high) with the playhead. Exact frame → seconds (every motion video is 24 fps from the checked range's first frame); Node tests. The change card's walk video gets no links (its first frame isn't recorded). No deploy needed (frontend only).
- 2026-12-26 · `e84bf6c` · **Continuity: positions across a cut.** Within a scene, a character whose mark moves more than 0.5 m across the floor between consecutive shot files on the same set, while neither shot keys anything that could walk them there, is noted ("Viktor's mark moves 1.2 m between sh010 and sh020"); on the Board and in `GET /continuity/`. Sheets don't yet say whether a clip moves the rig, so any unmuted clip spanning frames counts as a possible walk (a `moves` flag in `scene_sheet.py`, verified on Modal, would make it exact). Backend tests on synthetic sheets. No deploy needed (backend only; restart the backend).
- 2026-12-25 · `faa0b03` · **Continuity: screen direction across a cut.** Across every cut (a shot file's camera set-ups, and shot to shot), two characters in frame in both who swap sides are named ("Mira is screen right of Viktor in sh010 (CAM_B) and screen left in sh020: the camera crosses the line between them"), from the sheets' cameras and marks; on the Board and in `GET /continuity/`. Backend tests on synthetic sheets. No deploy needed (backend only; restart the backend).
- 2026-12-25 · `45bd6e9` · **The AI reviewer reads the motion check.** The walk's and each test's check go into the reviewer's prompt as measured text (issues with frames, plants, joint ranges, hips, eyes), each still labelled by its frame, so issues name the frame and the motion and feet scores agree with the numbers; fix rounds pass it too. Verified with the prompt built for a review with issues (worker tests, no AI call) and the backend handing the reviewer the checks. Needs `modal deploy` (`review_ai`, `review_render`, `character_rounds`).
- **Overnight work arrives as a Latest version (Approved vs Latest).** 2026-12-23, done in the day. `dolly_core.upgrades`
  (each upgrade versioned by its code), `production.latest` (refresh, Approved/Latest, approve), `tools/deploy-workers`
  (deploy, then refresh). When a task adds an improvement a base model should get, add it to `UPGRADES`.
- 2026-12-24 · `e4e0e90` · **Review renders include the turn and talk tests.** When the file has them, the turn (full body) and the talk (waist up, with its face) are filmed and motion-checked in the review, and their stills go to the AI reviewer; Review page → Walk / Turn in place test / Talk test tabs, the motion check following the tab. Base male with tests: both filmed and clean. Needs `modal deploy` (`review_render`, `character_rounds`).
- 2026-12-24 · `b04e393` · **Motion check: hands that pass through the body.** The torso and thighs as capsules sized from the mesh; a wrist 2 cm or a fingertip 3.5 cm inside for more than a frame is named ("left hand inside the torso, frames 40–52"), wherever the check shows. Base walk, turn and talk: clear; a hand keyed into the belly: named; sh010: Viktor's resting right hand clear, his left hand in his lap (frames 216–247) named. Needs `modal deploy` (every job that runs the motion check).
- 2026-12-24 · `d3dafb8` · **Body capture: land on the heel, no knee pop at landing.** While the heel is down and the toes up, the heel is held and the ankle rolls over it into a flat plant; the synthetic walk lands on its heel. Keyed walk on the base male: no pop anywhere (was 14–16° knee pops at landings); heel and ball ≤ 1.1 mm. Needs `modal deploy` (`perf_retarget`, `motion_tests`).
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
