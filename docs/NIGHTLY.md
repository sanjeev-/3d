# Overnight backlog

The nightly cloud routine ("Dolly overnight", 1:00 AM New York) reads this file, starts with the top three tasks it
can finish and verify on its own, then keeps working down the list all night: until the list runs out, it hits a
usage limit, or 7:30 AM, when it writes the morning report as a Claude Doc. Edit this list freely: reorder it, add
tasks, or move something to **Not overnight** to keep the routine off it. Keep the Ready list stocked: an empty list
ends the night early.

A task is eligible only if it can be done and tested in a cloud sandbox with just this repository: no Blender, no
Modal, no AWS, no local Postgres data, no staged project files, and no creative decisions (see DOLLY.md section 3).

## Ready (top first)

1. **Script doctor: "Approve all like this".** Script → Check lists the same fix many times (8 camera directions
   formatted as action in scene 1). Add one button per group (same kind and same before → after type) that approves
   them all, with an undo. Backend endpoint + test, frontend button.
2. **Face takes on the timeline.** Show each applied Live Link Face take as a clip on its character's lane (start
   frame and length from performance.json and the take's frame count), like the Dialogue track. Backend: store the
   applied range when a perf.apply job finishes; frontend: a track; tests.
3. **Phase 10, part 1: production config.** A production Dockerfile for the backend (gunicorn, collectstatic), a
   frontend build stage served as static files, `docker-compose.prod.yml`, and a production settings check
   (`manage.py check --deploy` clean with env vars documented in docs/DEPLOY.md). No cloud resources are created.
4. **Phase 10, part 2: Terraform (written, not applied).** `infra/terraform/` for ECS Fargate (backend + consumer),
   RDS Postgres, an ALB, S3 bucket policy and the SQS queues, with variables and outputs. Must pass `terraform fmt
   -check` and `terraform validate` (install Terraform in the sandbox). Never run `apply` or `plan` against AWS.
5. **Phase 10, part 3: GitHub Actions CI.** Run core, backend (Postgres service container) and frontend
   (tsc + vite build) on every push; build the backend image on main. No deploy step yet.
6. **Scenes list: tidy the status column.** Long "what's missing" messages wrap into tall rows; show a short label
   ("needs Mira's .blend") with the full text in a tooltip. Frontend only.
7. **Golden-image style check, part 1 (no rendering).** The comparison itself: given two PNGs, a perceptual
   difference score and a heat-map PNG (numpy only), plus the data model and API for "approved reference stills"
   per character/set view. Rendering the comparisons is a later daytime task. Core + backend tests with synthetic
   images.
8. **Test gaps.** Add tests where the suites are thin: the Mac helper's checkout/save rules against a fake API
   (core), Timeline edit conversion (`toEdits`), and the Resolve FCPXML for 23.976 fps.

## Not overnight (needs the Mac, Modal, Blender or a decision)

- Body mocap retargeting onto the rig (needs Blender to verify).
- Scrivener snapshot before Save to Scrivener (needs a real snapshot's on-disk format from your Scrivener).
- Anything that renders, runs Modal jobs, or edits .blend files.
- Fixing the OpenAI key (`dolly-openai` Modal secret) and setting your Scrivener path: only you can.

## Done
