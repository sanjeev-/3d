# Overnight backlog

The nightly cloud routine ("Dolly overnight", 1:00 AM New York) reads this file, starts with the top three tasks it
can finish and verify on its own, then keeps working down the list all night: until the list runs out, it hits a
usage limit, or 7:30 AM, when it writes the morning report as a Claude Doc. Edit this list freely: reorder it, add
tasks, or move something to **Not overnight** to keep the routine off it. Keep the Ready list stocked: an empty list
ends the night early.

Read `VISION.md` first: it says where Dolly is going and what matters most. Order this list by it, and when you add
tasks, add ones that close its gaps (top of its gap list first).

A task is eligible only if it can be done and tested in a cloud sandbox with just this repository: no Blender, no
Modal, no AWS, no local Postgres data, no staged project files, and no creative decisions (see DOLLY.md section 3 and
VISION.md: Dolly proposes, the filmmaker approves; nothing is created automatically).

## Ready (top first)

1. **Body mocap onto the rig, part 1 (the maths, no Blender).** VISION.md: "body mocap must become keyframes on the
   rig, not just reference". Body capture (`perf.capture`) already gives `capture.json`
   (marionette/src/marionette/mocap.py: per frame, MediaPipe's 33 `world_pose` landmarks in hip-relative metres, x
   right / y down / z depth, with visibility). Write `core/src/dolly_core/retarget.py`: capture frames + the rig
   skeleton in `core/src/dolly_core/rigs/zen_base.json` (read its README) -> per-frame values for the controls the
   base walk keys (`keyed_by_walk`): hips location and rotation, spine 2/3, neck and head rotations, and world
   positions for the four IK targets and poles, in the rig's armature space and scaled to the rig's proportions (not
   the performer's). Include: low-visibility landmarks filled from neighbours, smoothing that keeps contacts sharp,
   foot planting (a foot that is near the ground and still is locked in place until it lifts, so nothing slides),
   root motion from the planted feet, and a report (frames, dropped landmarks, contacts found). Test with synthetic
   captures built by forward kinematics from known poses on this skeleton (a T-pose, a walk you synthesise): the
   retarget must recover them within tolerances, planted feet must not move, and noisy input must come out smooth.
   Also a `perf.retarget` job type and a "Make keyframes" button on a body take that produces the plan JSON (stored
   as a blob), with the Blender side (`apply_body.py`: keying those controls, as a proposal) left as a clearly marked
   daytime TODO. Core + backend + frontend + tests.
2. **Overnight fix rounds (runs on Modal with the Mac closed).** On a base model's or character's Review page: "Run
   fix rounds" with a focus (e.g. the walk), a number of rounds (default 3) and a cap (rounds and plan usage / GPU
   minutes). One new Modal function (`character_rounds` in workers/app.py) does the whole loop itself, so it needs
   nothing from the Mac: fix agent (`run_agent_job`, kind `character_fix`, instructions from the latest review's
   issues in the focus) -> review renders (`run_review_renders`) -> AI review (`run_ai_review`) -> next round from
   that review, stopping early when the verdict is "approved", when scores stop improving for the focus aspects, or
   at the cap. Every round's file is a *proposal* (nothing is applied): the job emits one proposal per round with its
   review attached (reuse "Proposals get a review"'s card), so in the morning the filmmaker compares the rounds and
   approves at most one (approving one makes the others conflict, as today). Events queue in SQS until the Mac's
   consumer reads them, so check the FIFO queue's retention covers a night (document it). Django: a
   `character.rounds` job type, builder, done handler that creates the Review rows; frontend: the form, progress
   ("round 2 of 3: rendering"), and the results. Tests with the agent, renders and review faked (no Modal); a
   workers-side unit test of the loop's stopping rules with fakes. Backend + workers + frontend + tests.
3. **Realism issues across versions.** On a base model's or character's Review page, match the AI reviewer's issues
   between consecutive reviewed versions (same aspect and where, similar wording) and show each as *fixed*,
   *still there* or *new*, so an agent's "fixed" claim is checked against the next review, not its own report. Also
   on the change card's "Review of this version" (from 2026-12-20). From existing Review rows; no model calls.
   Backend + frontend + tests.
4. **Dialogue by character, with its voice.** A Dialogue page (or a tab on each character): every line the script
   gives the character, in script order, with the shot it falls in, the voice it would use (`character.json` voice
   and its readiness) and any recorded take already uploaded for that shot (performance.json audio items). Nothing
   is generated: it shows what is ready and what is missing. Backend endpoint + page + tests.
5. **Shot notes and approvals.** VISION.md's "shot-level notes and approvals, so nothing slips": notes on a shot
   (who, when, open or resolved), shown in the shot workspace and counted on the Board, and an explicit "approve this
   shot" that records who approved which version (cleared when the shot file changes). Backend + frontend + tests.

## Not overnight (needs the Mac, Modal, Blender or a decision)

- Realism work that needs Blender or renders (VISION.md gap 1): body mocap retargeting onto the rig, AI motion
  tools, agent animation and cleanup passes, character turnarounds and motion tests, the AI realism reviewer on
  real renders. These need a content routine on Modal (within the $100/month budget), not the code routine.
- The Blender side of animate on twos and variable line thickness (needs Blender to verify).
- Scrivener snapshot before Save to Scrivener (needs a real snapshot's on-disk format from your Scrivener).
- Anything that renders, runs Modal jobs, or edits .blend files.
- Fixing the OpenAI key (`dolly-openai` Modal secret) and setting your Scrivener path: only you can.

## Done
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
