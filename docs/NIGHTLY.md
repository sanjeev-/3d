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

1. **Proposals from the script (characters and sets).** Characters and Sets list what the script needs as
   *proposals* (name, scenes, the script's own description lines quoted, e.g. "Viktor (50s) sprawls on a leather
   chair"), each with Approve (creates the spec only) and Dismiss. Nothing is created without approval. Backend +
   frontend + tests.
2. **Proposals get a review.** When an agent proposes a fix to a base model or character that came from a review (an
   `agent.character` job with `params.review`, i.e. kind `character_fix`), Dolly automatically reviews the *proposed*
   version before the filmmaker looks: start `review.render` on the item's `new_hash` (see
   `changes.services.start_motion` for the pattern: hooked in `from_proposal`), link the new Review row to the
   ChangesetItem (new FK + migration), and when `review.ai` finishes show on the change card the verdict and each
   aspect score against the review that asked for the fix (e.g. "motion 3 → 4, feet 4 → 3"), with a link to the full
   review. A project setting (Meta) turns it off; default on. Why: twice on 2026-12-19 the walk-fix agents reported
   success from bone numbers while the renders still showed the crouch. Backend + frontend + tests with the spawn
   faked (no Modal).
3. **Review history.** On a base model's or character's Review page, a small chart of the aspect scores across its
   reviewed versions (oldest to newest), so iteration shows progress; and on Style, each base model's latest verdict
   and whether its current version is approved. From existing Review rows. Backend + frontend + tests.
4. **Scope by default.** New shot files use the vision's delivery format: 1920×804 (2.39:1), 24 fps, instead of
   1920×1080. Make it a project setting (Style or Meta) with that default, used by the shot builder
   (`production/builders.py shot_file` plan) and shown in the shot workspace. Backend tests.
5. **Style settings: animate on twos and variable line thickness.** Add both to the Style data (`style/style.json`)
   with defaults off, editable in the Style view; "animate on twos" is also a checkbox on Render (default from
   Style) passed through `render.shot` params to the worker as `on_twos`. Plumbing, UI and tests only: the Blender
   side (holding every other frame; line thickness in the cel shader) is a daytime task, so leave a clear TODO and
   make the worker ignore the flag safely until then.
6. **Character voices (data and UI).** Each character gets a voice in `character.json`: `{"kind": "synthetic" |
   "recorded" | "converted", "provider", "voice_id", "recordings": [project paths], "notes"}`, edited on the character
   page, with recordings uploadable there. Add a provider interface (synthesize a line, convert a recording) with a
   fake provider for tests; no real provider calls yet. Backend + frontend + tests.
7. **Review board.** A project page listing every shot of every scene with its latest render (poster, quality, out
   of date or not), its status (no file / needs review / ready / rendered) and pending approvals, filterable by
   scene and status. Backend endpoint + page + tests.
8. **Versions and "what changed".** Per shot: its render history to compare two side by side (synced players). Per
   project: a "since yesterday" view of revisions, approvals, renders, overnight commits and script imports, from
   existing data. Backend + frontend + tests.
9. **Budget meter.** Show what jobs cost this month against a $100 budget (Project Meta), from `Job.cost_usd` (note:
   Claude use now bills to the Claude subscription, so show it as plan usage, not dollars; real spend is Modal GPU
   time) plus
   an estimate for GPU renders (container seconds × a configurable rate); warn before starting a job when the month
   is over budget. Backend + frontend + tests.
10. **Continuity checks (data level).** From the shots' Scene sheets: a character's wardrobe (character file version)
   changing between consecutive shots of a scene, a character appearing or vanishing mid-scene against the script's
   shot list, time of day differing from the scene heading. Report only. Backend + tests.
11. **Script doctor: "Approve all like this".** Script → Check lists the same fix many times (8 camera directions
   formatted as action in scene 1). Add one button per group (same kind and same before → after type) that approves
   them all, with an undo. Backend endpoint + test, frontend button.
12. **Face takes on the timeline.** Show each applied Live Link Face take as a clip on its character's lane (start
   frame and length from performance.json and the take's frame count), like the Dialogue track. Backend: store the
   applied range when a perf.apply job finishes; frontend: a track; tests.
13. **Phase 10, part 1: production config.** A production Dockerfile for the backend (gunicorn, collectstatic), a
   frontend build stage served as static files, `docker-compose.prod.yml`, and a production settings check
   (`manage.py check --deploy` clean with env vars documented in docs/DEPLOY.md). No cloud resources are created.
14. **Phase 10, part 2: Terraform (written, not applied).** `infra/terraform/` for ECS Fargate (backend + consumer),
   RDS Postgres, an ALB, S3 bucket policy and the SQS queues, with variables and outputs. Must pass `terraform fmt
   -check` and `terraform validate` (install Terraform in the sandbox). Never run `apply` or `plan` against AWS.
15. **Phase 10, part 3: GitHub Actions CI.** Run core, backend (Postgres service container) and frontend
   (tsc + vite build) on every push; build the backend image on main. No deploy step yet.
16. **Scenes list: tidy the status column.** Long "what's missing" messages wrap into tall rows; show a short label
   ("needs Mira's .blend") with the full text in a tooltip. Frontend only.
17. **Golden-image style check, part 1 (no rendering).** The comparison itself: given two PNGs, a perceptual
   difference score and a heat-map PNG (numpy only), plus the data model and API for "approved reference stills"
   per character/set view. Rendering the comparisons is a later daytime task. Core + backend tests with synthetic
   images.
18. **Test gaps.** Add tests where the suites are thin: the Mac helper's checkout/save rules against a fake API
   (core), Timeline edit conversion (`toEdits`), and the Resolve FCPXML for 23.976 fps.

## Not overnight (needs the Mac, Modal, Blender or a decision)

- Realism work that needs Blender or renders (VISION.md gap 1): body mocap retargeting onto the rig, AI motion
  tools, agent animation and cleanup passes, character turnarounds and motion tests, the AI realism reviewer on
  real renders. These need a content routine on Modal (within the $100/month budget), not the code routine.
- The Blender side of animate on twos and variable line thickness (needs Blender to verify).
- Scrivener snapshot before Save to Scrivener (needs a real snapshot's on-disk format from your Scrivener).
- Anything that renders, runs Modal jobs, or edits .blend files.
- Fixing the OpenAI key (`dolly-openai` Modal secret) and setting your Scrivener path: only you can.

## Done
