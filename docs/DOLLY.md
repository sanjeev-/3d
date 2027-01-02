# Dolly — design document

> Where Dolly is going, and what to build next, is in [VISION.md](VISION.md). This document is how it's built.

*Status: draft, agreed in planning 2026-12-17. No code written yet.*
*Visual design: see [DOLLY_DESIGN_SYSTEM.md](DOLLY_DESIGN_SYSTEM.md). Mascot: a pixel-art sheep in sunglasses; hovering the logo rolls a horizontal dolly shot.*

## 1. Summary

Dolly is a web app for making audio-visual films with Blender as the backbone. It is four things:

- a **browser** over a film project: scenes, script, characters, settings, style, jobs;
- an **agent** that works asynchronously in the cloud (Modal), so you can close the laptop and come back to finished
  work;
- a **review** surface where you approve or reject what the agent did, item by item;
- a **director's scene workspace**: script, timeline, top-down plan and a three-level preview, where you place
  cameras, retime cuts and adjust blocking. Fine work (posing, animation cleanup) hands off to desktop Blender.

The script is written in Scrivener. Dolly imports it on demand and can save your approved edits back. All project
content and its version history live in AWS, and users never see git. Dolly is built for one user first but designed
so other users can bring their own projects and styles. It is marionette repurposed: the existing library becomes the
engine behind the app.

## 2. Motivation

Today a project is a folder in this repo. Large files go to S3 through DVC and `tools/studio.py`, scripts are `.scriv`
packages in git, and the work happens in Claude Code sessions in a terminal. That works for one person at a desk, but:

- work stops when the laptop closes;
- git and DVC are visible plumbing the user has to manage;
- the script's content (scenes, characters, dialogue) isn't something the tools can query;
- nothing about it carries over to another user.

## 3. Priorities, goals and non-goals

### Priorities (in order)

1. A clean, effective UI that works seamlessly behind the scenes.
2. Built for one user working locally, but easy to deploy to production as a web app.
3. Built on Blender, with the script coming from Scrivener.

**Dolly never makes or suggests a creative decision.** The script is the writer's and the shots are the director's.
Dolly derives things from the script (a shot list from the cuts the writer marked, a first placement of characters
from the action lines) and checks consistency (formatting, characters or sets the script needs that don't exist
yet), but it never invents cuts, suggests story, dialogue, framing or performance changes, or gives creative advice.
Agents report what they did and which script line it came from.

### Goals

- **Clean UI:** project view → scene-centred workspace, following the design system.
- **Agent jobs** (character updates, set changes, script doctoring, renders) run on Modal, report live status, and
  survive the laptop closing.
- **The script drives the work.** Each script scene is split into shots (ranges of its lines, taken from the cuts the
  writer marked); each shot is one `.blend` file (`scenes/<shot>/<shot>.blend`) that links its set and characters and
  holds its animation. Changes are reviewed and applied shot by shot.
- **Direct scenes like a director.** See a scene's dialogue, characters, actions and cameras on one timeline, with an
  instant draft preview, a fast true-look frame, and full renders.
- **Internal screenplay:** a structured, queryable script imported from Scrivener on demand. The screenplay is the only
  source of story structure; there is no separate beat sheet.
  Approved edits are saved back by button.
- **Invisible versioning.** All project content is versioned inside Dolly; users never see git, GitHub or DVC.
- **Standard storage.** Postgres holds all metadata (projects, revisions, jobs, accounts) and is backed up. S3
  holds file contents by hash. Local downloads are optional. See section 6.3.
- **Pluggable agents.** Claude Agent SDK by default, with Claude Code (headless) and OpenAI models as alternatives,
  chosen per job.
- **Local development that deploys to AWS ECS (or EKS) without rework.**

### Non-goals

- **The agent does not direct.** Camera placement, composition, animation timing, pacing, sound and editing are
  yours. The agent's tools don't include those operations at all.
- No general 3D editing in the browser. The web UI edits only director-level things (cameras, cuts, marks, clip
  timing, dialogue timing); modelling, posing and animation stay in desktop Blender.
- No replacement for Scrivener as the writing tool.
- No real-time sync of the script, and no collaborative real-time `.blend` editing.
- No public sign-up or billing in the MVP. Auth is a plain login/logout.

## 4. Concepts

| Concept | What it is | Canonical file |
|---|---|---|
| **Project** | One film. Has a meta record, a style, scenes, characters, settings. | `project.json` |
| **Scene** | The unit of work. One scene `.blend`, linked to one or more screenplay scenes. Contains your cameras (shots), staging and animation, and links in a setting and characters. | `scenes/<scene>/<scene>.blend` + `scene.json` |
| **Scene sheet** | A director-level summary read out of a scene `.blend`: timed dialogue, characters and their clips, cameras and their moves. A view of the `.blend`, never a second truth. | derived: `scene_sheet.json` |
| **Character** | A person in the film, derived from a style's base model. | `characters/<slug>/<slug>.blend` + `character.json` |
| **Setting** | A location or environment (the film sense of "setting"), such as the lounge. | `settings/<slug>/<slug>.blend` + `setting.json` |
| **Style** | How characters and environments look: base models, materials, look parameters, lighting rules, palette, guide. | `style/style.json` + `style/base/*.blend` + `style/materials.blend` |
| **Screenplay** | Dolly's structured script: scenes → elements, plus doctor notes. | `screenplay/screenplay.json` (+ `source.scriv/`) |
| **Job** | Any async work: agent task, render, import, thumbnail, Scrivener save. | Postgres (live); events archived to S3 |

## 5. UI

### 5.1 Navigation

```
┌───────────────────────────────────────────────────────────────────────────┐
│ The Stranger ▾                                             ● 2 jobs   ◯ me│
├──────────────┬────────────────────────────────────────────────────────────┤
│  Scenes      │                                                            │
│  Script      │                       workspace                            │
│              │                                                            │
│  Characters  │         (the selected view; the agent panel slides         │
│  Settings    │          in from the right, scoped to this view)           │
│              │                                                            │
│  Style       │                                                            │
│              │                                                            │
│  Jobs        │                                                            │
└──────────────┴────────────────────────────────────────────────────────────┘
```

- **Login → Projects.** A simple login and logout (Django sessions). After login you land on the **Projects** view:
  a grid of project cards (title, log-line, latest scene thumbnail) and **New project**. A new project can clone the
  style from an existing project.
- **Inside a project:**
  - The project name sits top left. Clicking it opens **Meta**; its menu switches projects.
  - The left rail lists, in order: **Script** (default), **Scenes**, **Characters** and **Sets** (grouped),
    **Style**, **Jobs**. The script is the source of truth: Scenes lists the screenplay's scenes in order, each with
    the scene files linked to it (unlinked files are listed separately), and Characters and Sets are checked against
    its cues and headings.
  - The workspace fills the right side.
  - The top bar shows a running-jobs chip, using the design system's mini loop row while anything is running.
- **Agent panel.** Each view has its own agent, which slides in from the right of the workspace:
  - the scene agent in Scenes
  - the script doctor in Script
  - the character agent in Characters
  - the setting agent in Settings
  - the style agent in Style

  Starting a task creates a Job, so you can close the panel, or the laptop, and follow it in Jobs.
- **Design system mapping:**
  - The selected rail item is hand-circled and bold ink. The design system's "one doodle" law counts per panel, so
    the rail's circle doesn't use up the workspace's.
  - The design system's mode switcher pattern (Object, Edit, Pose, Draw) is reused for sub-tabs inside a view, such
    as Script: *Screenplay · Notes*.
  - Each view has one primary button, with the marigold dot.

### 5.2 Views

**Meta**
- Title, log-line, synopsis, genre, format, runtime target.
- The project's technical defaults: fps, resolution, render engine (EEVEE), colour management.
- The project's colour scheme (see Style).

**Scenes** *(main view)*
- **The list.** Scenes in script order, each showing:
  - a thumbnail from its first camera
  - the screenplay scenes it covers
  - its setting
  - the characters present
  - its status: *not staged · staged · cameras placed · previewed · rendered*
  - its latest render
- **Opening a scene opens the Scene workspace** (section 5.3). Its secondary tabs list:
  - which characters and setting it links in, and at which version
  - the scene's history (revisions) with restore
  - pending changes waiting for your approval
- **Open in Blender** hands off to the local helper (section 7.7) for anything the workspace doesn't edit.
- **Create scene from script.** From an unstaged screenplay scene, a job builds a scene `.blend`. It links in the
  setting (per the `AGENTS.md` rules) and the characters present (as collections, with library overrides for
  posing). It adds no cameras; you place those.
- **Scene agent:** for look-only tasks on this scene, and for preview renders from your cameras.

**Script**
- Sub-tabs: *Screenplay · Notes*.
- **Screenplay:** read-only formatted reader. It has Import from Scrivener (with a per-scene diff of what changed),
  and Save to Scrivener (enabled when approved edits are waiting).
- **Notes:** your own notes per scene (Dolly writes none).
- **Script doctor** (Script → Check script): formatting and consistency only, never content. It lists, per scene:
  - elements that look mislabelled (an all-caps camera direction formatted as action, a scene heading formatted as a
    shot, a character cue spelled two ways such as VIKTOR / VICTOR);
  - heading problems (missing INT./EXT. or time of day);
  - characters who speak or are named but have no character in Dolly yet, and locations with no set.
  Each formatting fix is shown as before → after and applied only if you approve it; story, dialogue, structure and
  pacing are never commented on or changed.

**Characters**
- **Base models.** At the top, the base models of the project's style (for example *adult, child*), with
  turnarounds.
- **Project characters.** A grid with a turnaround thumbnail, a 3D preview (GLB viewer), and the scenes each one
  appears in.
- **Cross-reference with the script:**
  - *In script, no character yet:* names from screenplay character cues that have no character. Shows the scene
    count and first appearance, with **Create from base**.
  - *Character not in script:* characters with no cues.
  - Cue extensions are normalised (`(V.O.)`, `(O.S.)`, `(CONT'D)`), and each character has an alias list, for
    example *YOUNG BRIDGET → Bridget*.
- **Character editor.** An appearance form (hair, build, skin, costume, props, palette slots from the style),
  reference images, and free-text notes.
  - **Primary action: Update character**, which starts an agent job on Modal. You pick the provider: Claude Agent
    SDK (default), Claude Code, or an OpenAI model.
  - The result is a set of pending changes with before/after turnarounds, plus the list of scenes that will pick up
    the change (characters are linked into every scene they appear in).

**Settings** (environments)
- **Cross-reference with the script.** The same as Characters, but using locations parsed from scene headings
  (`INT. LOUNGE – NIGHT` → *Lounge*, with time-of-day variants).
- **A setting's detail page:**
  - a 3D preview
  - its top-level collections (what scenes link in)
  - world
  - set-wide lights
  - materials
  - the settings of its `.blend`: render, colour management, world, units
- **Setting agent:** set dressing, materials and lighting mood. Pending changes show a preview from each affected
  scene's cameras.

**Style**
- **What a style covers:**
  - base models
  - a shared material library
  - the marionette look and its parameters (e.g. cel)
  - environment rules (lighting mood, material vocabulary, level of clutter)
  - a palette
  - reference images
  - a written style guide that every agent job reads
- **Project colour scheme.** The project can keep its own colour scheme on top of the style's palette.
- **Clone from another project.** This makes a deep copy, recording where it came from (*cloned from Served @ rev
  41*). Later edits to either style don't affect the other.
- **Style check.** Previews are compared against approved reference stills, the golden-image approach from
  `marionette/tests/golden`.

**Jobs**
- **Every job, of every type:** agent tasks, renders, imports, thumbnails, GLB exports, Scrivener saves.
- **For each job:** type, target (scene, character, …), provider, status, started, **last update** (time and
  message), duration, cost, and a log stream.
- **Statuses:** queued · running · **stuck** · waiting for approval · done · failed · cancelled.
- **Stuck detection.** Running jobs send a heartbeat every 30 s. A job with no heartbeat for 3 minutes (configurable)
  is marked *stuck*, after Django checks the Modal call's own status.
- **Actions:** cancel, retry, open result, open pending changes.

### 5.3 The Scene workspace

The main screen of Dolly: one scene, seen the way a director thinks about it.

```
┌ sc03 · Lounge, night ─────────────────────────────── ● Apply 4 edits ─┐
│ SCRIPT                 │ VIEWER                      │ PLAN (top-down) │
│ INT. LOUNGE – NIGHT    │ ┌─────────────────────────┐ │   ┌──────────┐  │
│ Bridget waits by the   │ │                         │ │   │  ▲cam2   │  │
│ window.                │ │   through camera 2      │ │   │   ⟋      │  │
│ BRIDGET                │ │   at frame 112          │ │   │ ●B   ●T  │  │
│  He's late. ◀ now      │ │                         │ │   │  ◠◠◠ path│  │
│ THOMAS                 │ └─────────────────────────┘ │   └──────────┘  │
│  Traffic.              │ Draft · Look · Rendered     │                 │
├────────────────────────┴─────────────────────────────┴─────────────────┤
│ TIMELINE  0      24      48      72      96     120    144    168      │
│ Dialogue  [He's late.]       [Traffic.]          [You said eight.]    │
│ Bridget   [waits at window……][turns]  [crosses to door……………]          │
│ Thomas            [enters……][stops]                                    │
│ Camera    [cam1 static······]|[cam2 dolly in ●───●───●]|[cam1……]       │
│                                   ▲ playhead                           │
└────────────────────────────────────────────────────────────────────────┘
```

Everything is tied to the playhead. Scrubbing the timeline highlights the current script line, moves the characters
and the camera frustum on the plan, and updates the viewer.

**Script column**
- The screenplay text for this scene, aligned to time.
- Dialogue lines are timed from the dialogue audio, using marionette's `transcribe.py` and `phonemes.py`. Untimed
  lines show as *not yet placed*.
- Action lines are tied to the matching character clips.
- Clicking a line jumps the playhead to it.

**Timeline**
- **Dialogue track:** lines as clips.
- **One track per character:** their action clips (NLA strips and mocap takes in the `.blend`).
- **Camera track:** shots as segments, with cuts between them, keyframes as dots on moves, and the move type (static,
  dolly, pan, …) read from the keys.
- **Styling:** follows the design system's timeline: dot keyframes, a marigold dot for the selected key, and the
  loop-playback arc.

**Plan view**
- A top-down floor plan of the setting: the set's floor outline, character marks, each camera's frustum, and camera
  paths.
- The camera paths are the view's one doodle: solid ink for the part of the path already played, dashed for the rest.
- You can:
  - drag a camera's position or aim
  - change a camera's focal length (the frustum updates)
  - drag a character's mark

**Viewer, with three levels of preview**

| Level | What it is | Speed | How |
|---|---|---|---|
| **Draft** | Live 3D through any camera (or a free orbit), scrubbable | Instant | three.js view of a GLB exported from the scene `.blend`: simplified geometry, baked animation, an approximation of the look. Your pending edits show here straight away, before they're applied. |
| **Look** | One EEVEE frame at the playhead in the real style | A few seconds | A warm Modal Blender worker with the scene already loaded |
| **Rendered** | A low-res playblast of the scene, then final renders | Minutes | Render jobs, shown here and in Jobs |

**Editing**
- **Edits are recorded as a list of operations** while you work:
  - *set camera key*
  - *move cut*
  - *reorder shots*
  - *move mark*
  - *move or retime clip*
  - *choose take*
  - *set dialogue timing*

  They show at once in Draft and on the timeline, and the top bar counts them.
- **Apply N edits** (the view's primary button) sends them to a Blender worker. It applies them to the `.blend`,
  re-extracts the Scene sheet and commits a new scene revision. These are your own edits, so there's no approval
  step.
- **Discard** throws the pending list away. Undo and redo work on the pending list; after applying, scene history
  restores earlier revisions.
- **Look requests use the pending edits.** A Look frame requested while edits are pending is rendered with them
  applied to a temporary copy, so what you see matches what you'd get.

**Split between the web UI and Blender**

| In the web UI (quick, director-level) | In Blender (Open in Blender) |
|---|---|
| Camera position, aim, focal length, keyframes | Complex camera rigs and constraints |
| Cut points and shot order | Character posing, facial animation, cleanup |
| Character marks; moving or retiming action clips | New animation and mocap fixes |
| Dialogue timing | Set dressing details beyond what agents do |
| Choosing which mocap take or action plays | Anything else |

The agent never touches cameras or timing. This workspace is where you do that, without leaving Dolly.

## 6. Storage: formats and layout

### 6.1 Format rules

1. **Anything Blender-made stays `.blend`.** That covers scenes, characters, settings, base models and the material
   library. glTF/USD/FBX can't round-trip rigs, drivers, shape keys, geometry nodes or EEVEE materials, so they're
   never canonical.
2. **What the UI edits is a JSON spec next to the `.blend`.** Examples are `character.json` (appearance form,
   aliases, references) and `setting.json`.
   - The spec records which `.blend` version it was last applied to. If you edit the spec without running a job, the
     UI shows *spec changed, not yet applied*.
   - Agents turn spec changes into `.blend` changes.
3. **Derived files are cached, not versioned as source.** These are thumbnails, turnarounds, Scene sheets, GLB files
   for the browser's 3D previews, plan-view floor outlines, preview renders and MP4s. Each one is keyed by the hash of what it came from and
   regenerated on demand. Final renders are kept as outputs.
4. **Linking follows `AGENTS.md`:**
   - A scene links its setting's top-level collections (never the setting's `Scene` collection) and the setting's
     World.
   - Characters are linked as collections, with library overrides in the scene for posing.
   - Characters and settings link the style's material library.
   - All paths are relative.

   So a change to a character, setting or material propagates to every scene. That's why the review screen shows
   every affected scene.
5. **Characters copy their base; they don't link it.** A character is created by appending the base model and
   recording its base version. If the base changes later, existing characters don't silently change; a **Rebase**
   job is offered instead.

### 6.2 Project layout (as materialised for Blender)

```
project.json
style/style.json   style/materials.blend   style/base/<type>.blend   style/refs/…
characters/<slug>/<slug>.blend   characters/<slug>/character.json   characters/<slug>/refs/…
settings/<slug>/<slug>.blend     settings/<slug>/setting.json
scenes/<scene>/<scene>.blend     scenes/<scene>/scene.json
screenplay/source/<name>.scriv/…   (parsed scenes and notes live in Postgres)
```

### 6.3 Versioning: Postgres for metadata, S3 for file contents

A standard split:

| Data | Lives in | Notes |
|---|---|---|
| **File contents** | **S3**, `blobs/sha256/<aa>/<hash>` | Immutable and deduplicated by content hash. Holds nothing else. |
| **Everything else:** projects, orgs, revisions (which blob each path points to), changesets, approvals, pending edits, jobs and their events, accounts | **Postgres** | The source of truth. Backed up. |

- **Revisions.** A revision is a row plus one `RevisionFile` row per path (path, hash). The project row holds the
  head revision. A commit locks the project row (`select_for_update`), so concurrent commits serialize, and one
  based on a stale head is rejected. Before recording, a commit checks that every new blob is already in S3.
- **Workers are stateless.** A job is given its inputs as a `{path: hash}` list. It downloads only those blobs, uploads
  any outputs as blobs, and reports `{path: hash}` results through the events queue (section 7.1). Django then
  records the changeset or revision in Postgres. Workers never need database access.
- **Changesets** are the unit you review. Each one targets **one thing**: a scene, character, setting, style or the
  screenplay, against a base revision.
  - Approving items applies them onto the current head. If the paths it touches haven't changed since its base, it
    just applies. Otherwise it's a conflict and you choose.
  - Jobs on different scenes therefore never block each other.
- **Your own edits.** Saving from desktop Blender (via the helper) commits directly as a revision attributed to you.
  You don't approve your own work.
- **Backups:**
  - **Locally:** `tools/dolly-backup-db` writes a `pg_dump` to `dolly-dev/backups/` in S3. A launchd agent runs it
    nightly at 03:30, or at the next wake. `tools/install-dolly-backup` installs it; the script header shows how to
    restore.
  - **In production:** RDS automated backups with point-in-time recovery.
- **Cost.** A lifecycle rule moves blobs that no revision references to Infrequent Access after 30 days. Meta shows
  the storage used.

## 7. Architecture

```
React + TS (Vite) ──HTTP / SSE── Django (DRF) ── Postgres (source of truth)
                                    │   ▲
                             spawn  │   │ events (SQS → Django consumer)
                                    ▼   │
             Modal: job runner (CPU) ── MCP tool server ── agent provider (Claude Agent SDK │ Claude Code │ OpenAI)
                                    │ spawns
                                    ▼
             Modal: Blender workers (headless Blender 5.1.1, CPU/GPU)
                                    │
                                   S3  (file contents only, by hash)

Mac: Dolly helper (localhost) ── Blender add-on, Scrivener import/save
```

### 7.1 Jobs and status reporting

- Django **starts** jobs (Modal `spawn`), passing their inputs. Workers don't call Django: in local development
  Django runs on your Mac, where Modal can't reach it.
- Workers read and write blobs in S3 and push events (progress, heartbeats, results) to **SQS**. Django's consumer
  records them in Postgres. If the app isn't running, events wait in the queue and are picked up when it starts.
  Local and prod behave the same.
- **The events queue is FIFO** (`dolly-<env>-events.fifo`):
  - `MessageGroupId` is the job ID, so each job's events arrive in order while different jobs interleave freely.
  - `MessageDeduplicationId` is `<job>-<seq>`, so a retried send is dropped.
  - The consumer writes events idempotently, keyed by job and sequence number, and only then deletes the message.
  - Messages are retained for 14 days. A dead-letter queue catches poison messages after 5 receives.
    Overnight work (fix rounds, long renders) relies on this: its events wait in the queue until the Mac's consumer
    runs in the morning, so 14 days covers a night or a long weekend. `infra/terraform/storage.tf` sets it for prod;
    the dev queue was made by hand, so check it once (`aws sqs get-queue-attributes --queue-url <dolly-dev-events.fifo>
    --attribute-names MessageRetentionPeriod` should say 1209600). An SQS message is at most 256 KB, so events carry
    blob hashes, never images.
- **Messages to a running agent** go into a per-job inbox in S3 (`<prefix>jobs/<id>/inbox/`), which the job checks
  between turns.
  - A shared commands queue can't target one job: whichever job polls first would receive the message.
  - Writing to the inbox needs only S3 access, so the web app can send while a job runs.
- **Browser updates** use server-sent events from Django, fed by Postgres. There's no Redis or Channels.
- **Credentials.** Workers get an IAM user scoped to the environment's S3 prefix and queues (`dolly-dev`), stored as
  a Modal secret (`dolly-dev-aws`); never account root keys. The local consumer uses the same user via an AWS
  profile, and must **unset `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`** from the environment, or those take
  precedence over the profile.
- **Cost.** With long polling and 30 s heartbeats, a solo user stays within SQS's free tier.

### 7.2 Jobs

- One `Job` shape for everything: type, target, provider, base revision, status, heartbeat, cost, log, and the
  resulting changeset.
- **Job types:**
  - agents: `agent.scene`, `agent.character`, `agent.setting`, `agent.style`, `agent.script_doctor`
  - scenes: `scene.create_from_script`, `scene.extract_sheet`, `scene.apply_edits`, `scene.align_dialogue`
  - renders: `render.look_frame`, `render.playblast`, `render.final`
  - derived files: `derive.thumbnail`, `derive.glb`, `derive.plan`
  - screenplay: `screenplay.import`, `screenplay.save_scrivener`
  - characters: `character.rebase`
- **Guardrails:** a cost cap per job set in the UI (model tokens plus Modal time), and a confirmation step before GPU
  renders over 100 frames.

### 7.3 Agents and providers

*As built in phase 5, revised 2026-12-18: Blender agents run only through agent harnesses.*

- **Harnesses only, chosen per job.** Anything that touches Blender files, scenes or characters runs through an
  agent harness, so Dolly isn't tied to one vendor:
  - **Claude Code** (`claude -p`, default)
  - **Codex** (`codex exec`, OpenAI; model default `gpt-6.3-astra`)

  The raw model APIs are used only for non-Blender features (for example the script doctor).
- **One tool surface: the Dolly MCP server** (`workers/dolly_worker/mcp_server.py`). Both harnesses launch it over
  stdio and get exactly four tools on the job's working copy:
  - `inspect_file`
  - `set_material_input` (any unlinked colour or number on a material node)
  - `run_bpy` (a Blender script; reports exactly which datablocks changed)
  - `render_preview` (returns the image, so the agent checks its own work)

  The tools are plain Python functions (`agent.make_tools`); the server builds their schemas from the signatures.
- **No other tools, no secrets.**
  - Claude Code runs with `--tools ""` (built-ins off), `--allowedTools mcp__dolly__*`, `--strict-mcp-config` and
    `--max-budget-usd`.
  - Codex runs with `--disable shell_tool --disable unified_exec`, `-s read-only`, `--ephemeral`, a private
    `CODEX_HOME`, and its key passed on stdin via `codex login --with-api-key`.
  - Blender itself runs with a stripped environment, so agent-written scripts can't read the worker's AWS or API
    keys (tested).
- **Cost.** Claude Code reports dollars; Codex reports tokens only, and the job shows those rather than an invented
  price.
- **Computer use: optional, per job** (*Scripts + computer use*; built 2026-12-18).
  - **The setup.** The Dolly MCP server (`--computer-use`) opens a **live GUI Blender** on a virtual X screen
    (Xvfb, 1600×1000, software OpenGL), with a small add-on (`dolly_core/blender/live_session.py`) that runs scripts
    inside that same session.
  - **Scripts and on-screen actions act on one Blender.** Nothing is overwritten by a second process; the file is
    saved after each change and when the harness exits.
  - **Extra tools:** `screenshot`, `click`, `drag`, `scroll`, `type_text`, `key`, `save_file` (xdotool +
    ImageMagick). Each action returns a fresh screenshot and records which datablocks it changed, so GUI edits show up
    in the review like script edits.
  - **Two quirks found on Modal:**
    - Blender doesn't repaint by itself on a virtual screen, so every screenshot forces a redraw first.
    - EEVEE Material Preview can't draw with software OpenGL, so the GUI viewport opens in Solid shading; look checks
      still go through `render_preview` on the GPU.

    The first-run splash is suppressed with a private, pre-saved preferences folder.
  - **The default stays scripts only.** Computer use is slower and suits GUI-only work (node wiring, panels, popups).
- **GPU only for rendering.**
  - Agent jobs run on a 2-CPU container.
  - Every EEVEE render goes to `render_png`, a GPU (L4) function kept warm for 10 minutes between calls.
  - Preview jobs are renders, so they run on the GPU directly.
- **Real character files need scripts.** Viktor's colours mostly come from texture maps (Strive-style cel shaders
  driven by ILM textures), so few changes are a plain colour value; `run_bpy` covers the rest.
- **Older design notes**, kept for reference:
- **Read tools:** screenplay and notes queries; list scenes, characters and settings; inspect a `.blend`.
- **Write tools.** These add to the job's changeset, scoped to its target:
  - **Fixed marionette operations:** apply look, set material, recolour from palette, set-light mood, swap a costume
    piece, edit scene text.
  - **Sandboxed `bpy`**, for anything the fixed operations don't cover ("make the lounge feel like late-night
    rain"). The script runs in a Blender worker against the materialised target, and every result is checked by
    preview before it's proposed.
- **No tools** for creating or moving cameras, animation, composition, sound or editing.
- **Cost display.** Per-provider costs are recorded on the job, so Jobs can show the spend.

### 7.4 Blender workers

- A worker materialises the needed part of a revision (the target plus whatever it links) into the layout in
  section 6.2, then runs a marionette operation, a sandboxed script or a render. It uploads its outputs as blobs and
  writes the changeset.
- **Speed:**
  - A Modal volume caches blobs by hash, so unchanged sets and characters aren't downloaded again.
  - Preview containers are kept warm while a job is active.
  - Previews come in two steps: a low-resolution EEVEE frame first (about 3 s), then full quality.
- EEVEE is the default. The render path generalises the existing `modal_render.py`.

### 7.5 Scene sheet, edits and previews

- **Extract** (`scene.extract_sheet`). Runs after every new scene revision. With `bpy`, it reads:
  - the frame range and fps
  - cameras: transforms, focal length and keyframes per camera
  - cuts, from camera-bound timeline markers
  - each character's object, mark positions and NLA strips (action clips)
  - sound strips and dialogue timing
  - the setting's floor outline for the plan view

  The result is written as `scene_sheet.json`.
- **The edit operations are a small, typed set**: `set_camera_key`, `delete_camera_key`, `set_focal_length`,
  `move_cut`, `reorder_shots`, `move_mark`, `move_clip`, `retime_clip`, `choose_take`, `set_dialogue_timing`.
  - Each one maps to a few `bpy` calls on camera objects, markers and NLA strips.
  - **The pending list merges edits.** Consecutive edits with the same operation, target and frame merge field by
    field into one; for example, a move followed by a re-aim becomes one camera key.
  - Each is validated against the sheet it was made on. If the scene changed underneath it, for example because you
    saved from Blender in the meantime, the edit is rejected with a clear message rather than misapplied.
- **Apply** (`scene.apply_edits`): materialise the scene, apply the operations in order, save, re-extract the sheet,
  re-export the GLB and commit.
- **Draft preview** (`derive.glb`). A background job, never part of an edit: on `sh010` it took about 50 s and
  produced 15.7 MB.
  - Exported with Blender's glTF exporter, **with modifiers applied**. Without that, displaced or solidified set
    pieces end up in the wrong place; on `sh010` the carpet came out at camera height. It also includes baked
    skeletal animation and shape keys, sampled every second frame, and Draco compression.
  - **Cameras come from the Scene sheet, not the GLB.** The browser builds the camera from the sheet's transform,
    focal length and sensor, so camera edits show instantly with no re-export. The spike confirmed that framing then
    matches EEVEE exactly.
  - **Split per asset.** Each setting gets a static GLB, cached by its hash. Each scene gets its characters'
    animation GLB. A scene change re-exports only its own part.
  - **The exporter prepares the Draft look.** Cel shader node trees don't survive glTF; they arrive as white or black
    surfaces. So the exporter:
    - bakes a representative **draft colour** per material (from the marionette look parameters, or the shader's
      base colour input) into the glTF base colour;
    - tags **inverted-hull outline shells**, which the browser draws as black front faces;
    - tags **particle emitters**, which are hidden.

    The browser applies a simple toon shader on top. It doesn't need to be exact, because Look exists.
  - The GLB is re-exported when the scene or anything it links changes.
- **Look frame** (`render.look_frame`): a Modal Blender worker kept warm while the workspace is open, with the scene
  and its links already loaded. It renders one EEVEE frame through the chosen camera at the playhead.
- **Dialogue alignment** (`scene.align_dialogue`): matches the scene's dialogue audio against the screenplay lines
  (transcription plus fuzzy matching) to place each line on the timeline. You can adjust the result by hand.

### 7.6 Screenplay and Scrivener

- **Internal `Screenplay` type.** Scenes made of elements (scene heading, action, character, dialogue,
  parenthetical, transition), each scene with a stable Dolly ID. Stored as JSON and convertible to and from Fountain.
  Characters and locations for the cross-references come from character cues and scene headings.
- **Import from Scrivener** (read, on demand). The `.scriv` comes from the project's own files, or you upload the
  `.scriv` folder from the browser (the upload is also saved as a new project revision); later the Mac helper can do
  this for you. Django parses the binder (the one
  `*.scrivx` file; Scrivener renames it to match the package, so never look it up by name) and the `content.rtf` of
  each script-mode document in the Draft folder.
  - **Element types come from paragraph geometry, not named styles.** Scrivener's built-in Screenplay format uses no
    styles; each element is identified by its indents, spacing before, and the `<$ScrKeepWithNext>` tag:

    | Element | Left / right indent (twips) | Space before | Keep-with-next tag |
    |---|---|---|---|
    | Scene heading | 720 / −720 | 480 | yes |
    | Shot | 720 / −720 | 480 | no |
    | Action | 720 / −720 | 240 | no |
    | Character | 3600 / −360 | 240 | yes |
    | Parenthetical | 2880 / 2160 | — | yes |
    | Dialogue | 2160 / 1440 | — | no |

    The table is versioned per Scrivener script format, and an FDX export can serve as its answer key (section 13).
  - **Scenes are found by scene headings inside a document.** A whole screenplay often lives in one binder document
    (as in `POC_Mystery_Reshoot`), so binder UUIDs can't identify scenes. On each import, Dolly matches new scenes to
    existing Dolly IDs by heading text, order and content similarity, and asks you only when a match is ambiguous.
  - Dolly shows what changed in each scene.
  - **Script lint.** Formatting that looks unintended is listed for the script doctor. For example: a line that reads
    like a scene heading but is formatted as a shot, or an all-caps camera direction formatted as action.
- **Formatting fixes.** Script doctor fixes (element type, cue spelling, heading format) are changes against the
  `Screenplay`, approved one by one. Approved fixes are marked *approved, not yet in Scrivener*. Text is never
  rewritten beyond the fix itself.
- **Save to Scrivener** (write, on demand). Writes approved scenes into the documents that contain them.
  - **Splices instead of regenerating.** Each approved scene's paragraphs are replaced, from its heading's `\pard`
    to the end of its last paragraph, with self-contained paragraphs in the Screenplay geometry. Every byte outside
    those ranges stays identical.
  - **Encoding.** Non-ASCII text (curly quotes, em dashes) is written as cp1252 escapes, or `\u` escapes when cp1252
    can't represent it.
  - **Checksums.** After writing, the document's SHA-1 entry in `Files/Data/docs.checksum` is updated.
  - **Safety net:** the pre-save `.scriv` is always kept as a Dolly revision in S3. A Scrivener snapshot *"Before
    Dolly – <job>"* is added once its on-disk format has been learned from a real snapshot.
  - **Locking:** refuses while `Files/user.lock` exists, which means Scrivener has the project open.
  - **Conflicts:** a per-scene hash check stops it from overwriting anything you changed in Scrivener since; you get a
    merge view instead.
  - The helper then downloads the result into your local `.scriv`.

### 7.7 The local helper (Mac)

- A small background app (CLI first, menubar later) that the web app calls on `localhost`. It's the only part of
  Dolly that touches local files.
- **Open in Blender:**
  1. Downloads the scene and everything it links into a local cache in the same layout.
  2. Opens desktop Blender with the **Dolly add-on**.
  3. Saving in Blender commits a new scene revision.

  The add-on warns if Dolly has a newer version than the one you opened, and tells you when to use File → Revert.
- **Scrivener:** uploads for Import and downloads after Save, as in section 7.6.

## 8. Data model (Postgres)

Postgres is the source of truth for all of these. S3 holds only file contents, referenced by hash (section 6.3).

| Area | Models |
|---|---|
| Accounts | `Org`, `User`, `Membership` (one org per user for now; every query org-scoped) |
| Projects | `Project` (meta, technical defaults, colour scheme) |
| Storage | `Blob`, `Revision`, `RevisionEntry`, `Changeset`, `ChangesetItem` (approval state, affected scenes) |
| Screenplay | `ScreenplayImport`, `ScriptScene`, `ScriptElement`, `RemovedScene`, later `DoctorNote`, `ScrivenerSave` |
| Production | `Scene` (↔ `ScriptScene`s, setting, characters, status), `SceneSheet` (per scene revision), `Camera` and `Shot` (from the sheet), `DialogueTiming`, `PendingEdit` (the unapplied operation list, per user and scene), `Character` (+ aliases, base version), `Setting` |
| Style | `Style` (cloned-from), `BaseModel`, `ReferenceImage`, `Palette` |
| Jobs | `Job`, `JobEvent`, `AgentMessage` |

## 9. Repository layout (code only)

Dolly lives in this repository (restructured in place), alongside marionette:

```
core/         dolly_core: S3 storage (blobs, revisions, head), project import, Blender helper scripts; `dolly` CLI
backend/      Django project (apps: accounts, projects, storage, screenplay, production, style, jobs)
frontend/     React + TypeScript, Vite, TanStack Query, API types generated via drf-spectacular
marionette/   existing library, used by the workers
workers/      Modal apps: job_runner (agents + MCP tool server), blender_worker
helper/       Mac helper and the Blender add-on
infra/        Terraform for AWS
docker-compose.yml
```

- `core/` is shared by `backend/` and `workers/`, so storage and import logic exist once.
- Dolly's Python runs in `.venv-dolly` (Python 3.13, git-ignored).
- Project content never lives in the repo once it's imported. Until Dolly replaces it, the legacy `projects/` tree
  (with `tools/studio` and DVC) stays as the read-only source for `dolly import`.

## 10. Environments and deployment

- **Local:** docker-compose runs Postgres, Django (web plus the SQS consumer) and Vite. It uses real AWS: S3 under
  `dev/`, plus the `dolly-dev-*` queues.
- **Config:** env vars only (django-environ), so the same images run everywhere. Modal secrets hold the provider API
  keys and AWS credentials for workers; Secrets Manager holds them in prod.
- **Prod (when wanted):**
  - ECS Fargate services for Django web and the consumer
  - RDS Postgres
  - S3
  - SQS
  - ALB
  - the frontend on S3 + CloudFront

  GitHub Actions builds the images and pushes them to ECR; `modal deploy` deploys the workers. The services are
  stateless, so EKS means swapping task definitions for Helm charts.

## 11. Migrating the existing projects

`dolly import` maps today's layout onto Dolly's:

| Today | Dolly |
|---|---|
| `assets/characters/*` | `characters/` |
| `assets/sets/*` | `settings/` |
| `shots/*` | `scenes/` |
| `project.yaml` | `project.json` |
| `script/*.scriv` | Screenplay import |
| `common/` | a shared style plus the material library |

The import pulls the DVC data first and **rewrites the relative library paths inside each `.blend`** to match the new
layout. It verifies that every link resolves headlessly before committing the first revision.

The `sh010` spike showed what the import has to handle:
- **All dependencies.** It follows every library, image and sound a `.blend` uses, including files in other projects;
  the lounge uses a texture from `common/`. Each file is copied to its new place and the path rewritten relative to
  the new `.blend`.
- **Packed images count as present.** `sh010` has 14 images with dead Windows paths that are packed into the file and
  render fine.
- **Files that were already missing** (a smudge texture on the lounge's wine glass) go into an import report instead
  of failing the import.
- **Appended characters.** Characters are often appended into scenes with scene-local materials, not linked (Viktor
  in `sh010`). The import keeps them as they are, records the source character file, and the Characters view marks
  them *appended*. Converting them to linked collections is a separate, opt-in job. The old repo stays
read-only until each project is verified.

## 12. Implementation phases

| # | Phase | Contents |
|---|---|---|
| 0 | Repo and migration | **Done 2026-12-17.** `core/` (`dolly_core`: storage + importer + `dolly` CLI). `dolly import` with dependency scan, `.blend` relinking and headless verification. `served`, `the_stranger` and `poc_mystery_remake` are imported (blobs in `dolly-dev/`, revision 1 in Postgres); a partial download of `sh010` opens with every link resolved. |
| 1 | Storage and backend | **Done 2026-12-18.** `backend/` Django 5.2 + DRF, configured only by env vars, with Postgres 16 (docker compose, port 5433, container `dolly-db`). Postgres holds projects, orgs and revisions (path → hash per file). Commits lock the project row and reject stale heads and missing blobs; tested with two concurrent writers. `manage.py import_project` (stage, verify, upload blobs, record revision 1) and `adduser`. Session login/logout with CSRF, org scoping on every project query, and a read API for projects, revisions, files and a per-area summary. Nightly `pg_dump` backup to S3 via launchd; restore tested. The prod image (`backend/Dockerfile`) builds. |
| 2 | Shell and Jobs | **Done 2026-12-18.** `frontend/`: Vite + React 18 + TypeScript + TanStack Query, built to `DOLLY_DESIGN_SYSTEM.md` (tokens, hand-drawn take circle on the rail, mini loop row while jobs run, Dolly mascot). Login → Projects → project shell (name top left opens Meta; rail: Scenes, Script, Characters/Settings, Style, Jobs). Scenes/Script/Characters/Settings/Style show what the project holds until their phases land. Jobs view: status, last update and age, progress, duration, cancel and retry, and an event history panel, all live over SSE. `backend/jobs`: `Job`/`JobEvent` in Postgres, `consume_events` (SQS → Postgres, idempotent), stuck detection (3 min without a heartbeat, confirmed with Modal), cancel via the S3 inbox. `workers/`: `dolly_worker.events` reporter and a `demo.sleep` job (app `dolly-workers`). Verified live: done, failed, cancelled, and Running → Done in the browser without reloading. **Budget meter (2026-12-20):** Meta shows this month's estimated Modal spend against the budget (default $100; `jobs.budget`: each job's running time × its machine from `workers/app.py`, at GPU and CPU rates set in Meta; `render.shot` counts its GPU chunks), by job type, and Claude use separately as plan usage (it bills to the Claude subscription). The top bar shows a chip past 80%, and when the month is over budget Dolly asks before starting a render, a review or an agent job. Estimates only: Modal's bill is the real figure. **Each job's cost (2026-12-27):** the Jobs list has a Cost column and a job's detail says what it ran on ("Modal ~$0.08 · 6.0 min on 1 GPU (estimate)"), from the same estimate (`Job.compute`, `jobs.budget.job_compute`). **Where the month is heading (2026-12-30):** next to the month's estimate, its pace to the month's end (*At this pace about $84 by Dec 31*: the spend so far over the days gone, `jobs.budget.pace`; too early to say on the first day), flagged when it would pass the budget; the top-bar chip then shows too (*· heading over*), with the pace in its tooltip (`cost.ts` `paceLine`). Report only. **When Modal refuses jobs (2027-01-01):** a job that couldn't start because Modal's workspace is over its spend limit (the spawn error mentions a spend, spending, billing or budget limit) makes the top bar say *Modal is refusing jobs* and Meta say so with when it last happened and how many jobs it refused, and starting a render, review or agent job asks first (`okToSpend`); it clears as soon as a job starts again (`jobs.budget.modal_refusing`, derived from the jobs: nothing stored). `tools/dolly-dev` runs the whole stack. |
| 3 | Screenplay | **Done 2026-12-18** (beat sheet removed the same day: the screenplay is the source of truth). `dolly_core.screenplay`: reads a `.scriv` (every script-mode document in the Draft folder, in binder order) into scenes and typed elements, matching the FDX answer key 129/129; heading parsing (int/ext, location, time); cue names; lint; Fountain export; FDX reader; scene matching across imports (text, heading, position) so scene IDs stay stable; element-level diffs. `backend/screenplay`: each import is a snapshot (`ScreenplayImport` → `ScriptScene` → `ScriptElement`, plus `RemovedScene`); import from the project's own `.scriv`, or upload a `.scriv` folder from the browser (which also commits it as a new project revision); Fountain download. Script view: Screenplay (scene list with change markers, formatted reader, show-what-changed diff), Notes (characters, locations, formatting checks). |
| 4 | Blender workers + Scene sheet | **Done 2026-12-18.** `derive_scene` (CPU, 4 cores / 8 GB; about 2.5 min for sh010): Scene sheet (`scene_sheet.py`) and Draft GLB (`export_draft.py`: modifiers applied, all materials made local and given a draft colour (Principled base, toon-ramp lit tone, emission, or the most diffuse-looking texture), outline shells tagged, emitters dropped, no cameras), plus a thumbnail through the scene camera from the GPU function. The cache key is a hash over the scene **and everything it links**, so an approved character or set change makes dependent scenes stale. Opening Scenes prepares unready scenes automatically (3 at a time). The Draft GLB is streamed through the API (no S3 CORS rule needed), with immutable caching. |
| 4b | Scene workspace (read) | **Done 2026-12-18** (as phase 4a). Script column (linked screenplay scene; link picker, saved as `scene.json`), Draft viewer (three.js, camera from the sheet, toon shading, outline shells), plan (footprints, camera frustum, marks, focus info), timeline (camera shots and keys, character clips, sound) with a playhead that drives everything. Not yet: dialogue alignment and the Rendered view. Known gap: texture-driven costumes get a weak draft colour (Viktor's suit shows skin-toned), so Look is the colour check. |
| 4c | Scene workspace (edit) | **Done 2026-12-18.** On the plan: drag the camera to move it, drag its aim ring (or shift-drag) to aim it, and drag a character's mark; there is also a lens slider. Edits show in the Draft at once, collect in a pending list with undo/redo (⌘Z / ⇧⌘Z; a drag is one step) and become typed ops (`set_camera`, `move_mark`, `move_cut`; animated cameras get keys at the playhead). **Apply** (`scene.apply_edits`, CPU) checks every op against the Scene sheet the edits were made on, rejects the whole batch if the scene changed, saves, re-prepares the scene and commits a revision (yours, so no approval step). **Look** (`render.look`, warm L4) renders the EEVEE frame at the playhead through the chosen camera with the pending edits applied to a throwaway copy. Verified live on a copy of sh010: Look 66 s cold, Apply + refresh 100 s. Still to do: dragging cuts and clips on the timeline, and dialogue placement from the audio (transcription). |
| 4d | Shots from the script | **Done 2026-12-18.** Each script scene gets a shot list: ranges of its lines, cut only where the writer marked a cut (shot lines, including ones formatted as capitalised action, and camera directions written into action lines such as `MEDIUM WIDE, LOW:`). **Split by script** does it instantly; **Propose shots** has Claude (API, no Blender) read the same marks in prose, and its answer must keep every marked cut and invent none, else the rules answer is used. You cut, merge, name and approve in the shot editor. Slugs `sc01_sh020` (numbers between neighbours when you split), existing files keep theirs (sh010 became shot 1), and a re-proposal never undoes a shot that has a file. A script edit marks the shots it touches. **Create shot file** needs the scene's set and every character in the shot to exist with a `.blend` (else it says what's missing); a deterministic step links the set's top-level collections (never `Scene`) under `SET • <set>` with its World, adds a starting camera at the set's own camera, and links each character with a library override under `CHAR • <name>`; then Claude Code (`agent.shot`) places the characters as a first best guess from the action lines, never touching the camera, animation or framing. The file arrives as a reviewable new-file change. **3D view** in the workspace: orbit the set, click a character or the camera and move or turn it with handles; edits join the pending list (`move_mark` gained `turn`). Verified live on a copy: breakdowns 35 s, shot file 221 s ($0.17), prepare 77 s, 3D move + Apply 76 s. **Scope by default (2026-12-20):** new shot files use the project's delivery format from Meta → Settings (default 1920×804, 2.39:1, at 24 fps; presets Scope / Flat / HD or a custom size, whole-number frame rates); the workspace shows each shot's own format and says when it differs. **Camera from the script** (2026-12-22): each shot with a file shows what its cut line says about the framing (`dolly_core.camera.read_mark`: size, LOW/HIGH, who it's on; a medium at eye level on everyone in the shot where it's silent, each guess listed) and **Propose camera from the script** (`shot.camera`): the worker measures the shot's characters (`blender/shot_camera.py`: feet, head, eyes, facing, standing height from the rest pose), frames them (`plan_camera`: a lens and headroom per size by convention, from the side the shot's camera already looks from, LOW up 20°, HIGH down 25°, two shots widened to fit, over-the-shoulder behind the other character), moves the shot camera on a copy and proposes it with before/after frames. Inserts, POVs and moving cameras are left to Blender. **What's in the way (2026-12-23):** after placing, `shot_camera.py sightlines` casts rays from the lens to each subject's eyes and head top, and its chest, hips and knees (from the rig's bones) when in frame, and the change card names what they meet first ("the table covers Viktor's chest", another character by name; `checks.sightlines`), report only: the camera is never moved for it. sh010's low angle: nothing in front of Viktor (the table edge crosses the left of the frame); a crate put in front of his face is named. |
| 5 | Agent runtime | **Done 2026-12-18.** Agents run through harnesses only (Claude Code or Codex, chosen per job), using Dolly's Blender tools via the Dolly MCP server, with no shell and no secrets. Agent jobs run on CPU; renders go to the warm GPU function `render_png`. Proposals become changesets: per-item Approve commits only if the file is unchanged since the job started (else *conflict*); Reject discards; an approved file gets a fresh preview. Crashed jobs fail within about a minute with Modal's error; the consumer reloads on code changes. Computer use is next, as an option. |
| 6 | Characters and Settings | **Done 2026-12-18** (minus base models). Views list `characters/<slug>` and `settings/<slug>` (folders starting with `_` are shared libraries), with cached previews: framed three-quarter for characters, the set's own camera for settings. Cross-checks: cues to characters (name/aliases), scene-heading locations to settings (word match/aliases). **Proposals from the script (2026-12-20):** 'in the script, no X yet' lists every character the script needs (its cues, plus people the action introduces with a description, e.g. `YURIY (40s, male, sweater vest)`) and every set its headings need, quoting the script's own lines; **Approve** writes the spec only (name, the script's description as summary, the quotes under `script`; sets are named after the room, with the heading location as an alias), **Dismiss** hides one until restored (`DismissedProposal`). Nothing is created without approval. Saving the spec form keeps fields it doesn't edit (`base`, `approved_look`, `script`). Detail: preview, file inspection, spec form (`character.json`/`setting.json`, a revision per save), **Update** (agent job), and the review panel. *Create from base* and *Rebase* wait for base models (Style, phase 9). |
| 4e | Shot performance | **Done 2026-12-18.** Per shot and character, in the workspace's Performance panel: **dialogue audio** (Whisper word timings via the OpenAI API, lined up with the shot's script lines, shown as a Dialogue track) → **Lip sync**: words → phonemes (g2p_en) → Preston Blair visemes → ARKit mouth/jaw keys on the character's face shape keys, plus the audio on the sequencer (**natural lip sync, 2026-12-23:** a dominance model blends each shape into its neighbours, closures and lip contacts holding while tongue consonants borrow the vowels around them; the jaw leads the lips by 40 ms; every M/B/P closes the lips on its sound; pauses ease to rest; no shape moves more than 0.35 in a frame; the change card says how many closures landed, `checks.lipsync`; verified on Modal with sh010's recorded line on Viktor: 8 of 8 closures on their frame); **Live Link Face takes** (.csv, with .mov and take.json): watch the take, then **Apply**: all 52 ARKit channels (calibrated to neutral, jaw ×2.5, lips ×0.6 as in sh010), `C Head 1` rotation when the head was tracked, and the take's audio; **body reference video**: MediaPipe capture file plus a skeleton overlay to watch. Keys replace only the frames a performance covers. Lip sync and face takes arrive as reviewed changes with before/after frames (at the widest mouth). Uploads don't change a shot's cache key. Verified live on sh010: lip sync 84 s, face take 110 s (video prepared in 9 s), capture of 1,349 frames 97 s. Blocked: Whisper, until the `dolly-openai` key is replaced (it's rejected). **Face takes on the timeline (2026-12-20):** when an apply job finishes, `performance.json` records where it landed (`applied`: start frame, length, job); the timeline shows each applied face take under its character's lane, marked *to review* until its change is approved (rejected ones drop off). **Body mocap onto the rig (2026-12-21):** a body reference's capture → **Make keyframes** (`perf.retarget`, CPU, no Blender; `dolly_core.retarget`) → `keys.json`: per frame, the controls the base walk keys (`C Hips 1` location and rotation, `C Spine 2/3`, `C Neck 1`, `C Head 1`, the four IK targets and poles) in armature space and the rig's proportions (the performer's directions, the rig's lengths), with hidden landmarks filled from neighbouring frames, velocity-adaptive smoothing that never blurs a landing or a lift, feet locked while planted (found from height and stillness), root travel from the planted feet's push, hips lowered where a leg would overreach, and a report (frames, filled landmarks, contacts, travel). What the capture never sees isn't keyed: a waist-up take keys the upper body only, the hips keep the file's place and the hand targets follow them; a hand whose knuckles are mostly hidden keeps its own turn. **Apply** (`perf.apply`, `apply_body.py`) keys only those channels over the take's frames, on a copy of a linked action, as a reviewed change with before/after frames; the timeline shows it in a *body* lane. Verified on Modal: a synthetic walk keyed onto `style/base/male.blend` (IK feet within 0.05 mm of the plan, planted feet still to 0.03 mm, knees forward) and sh010's real seated capture on Viktor (hips and legs untouched, hands on target). Rig skeleton: `rigs/zen_base.json`; characters on another rig are refused. **Tune before Apply** (2026-12-22): under the reference, trim (first/last captured frame), smoothing strength (×0–3, 1 = default), foot locking on/off and **keep the hands off the body** (default on, 2026-12-25: a wrist or its knuckles the rig's proportions would put inside its torso or a thigh, capsules sized from the skeleton or given from the mesh, slows into a soft floor just above the surface, the elbow re-solved; the report counts the frames; since 2027-01-01 the body is the character's own, measured from its mesh at the rest pose in armature space by `motion_check.py`'s body mode on the shot file, `report.body_from` = mesh, falling back to the skeleton's estimate, which is about 4.5 cm deeper than the base male's belly) go with Make keyframes (`dolly_core.retarget.tuning`, checked by the API, recorded in keys.json's `options` and the item's info), and the plan's stick figure (keys.json `preview`: points per frame) plays side and front, following the hips, with planted feet filled, so the transfer is checked before anything is keyed. When the capture drives the hips and the rig object itself travels (the base walk keys its location), `apply_body.py` cancels that travel so the planted feet stay planted in the world (found by the motion check). **No pops at lift-off (2026-12-23):** the capture is resampled along a curve (not straight lines), a plant ends when the foot starts moving against the body (not only when it rises), the lock eases out with a quintic towards where the free foot is going, the ball of the foot is held while the heel rises (the ankle rolls over it), and a leg straightens softly towards its reach; verified on Modal with the synthetic walk keyed onto the base male at 24 fps (from 24 and 30 fps captures): no knee or foot pops at lift-off, planted feet within 0.5 mm. The synthetic walk now rolls off the toe. **Heel strike, no pop at landing (2026-12-24):** while the heel is down and the toes still up, the heel is held where the plant puts it and the ankle rolls over it into a flat plant (held flat, not at its first toes-up frame); the held heel pushes the body like a planted foot, rolling and striking feet carry the hips' height, and a clip that starts mid-stride is already travelling. The synthetic walk lands on its heel (toes up 12°, flat after 12% of the stance) and its legs never lock straight, so the test motion itself doesn't pop. Verified on Modal: the keyed walk on the base male (24 and 30 fps captures, still and travelling rig) has no joint or position pop anywhere (the old code: 14–16° knee pops at landings); the plan's planted feet don't move. **Lip sync against the voice** (2027-01-02, report only): `dolly_core.lipcheck` reads a take's loudness (its WAV, 10 ms windows; other formats through ffmpeg) and names a stretch longer than a quarter of a second where the voice is loud and the jaw is shut, or the mouth hangs open in silence (*mouth shut on a loud sound, frames 47–60*), loud and silent judged against the take's own range. On the lip sync change card (*LIP SYNC · VOICE*, from the keyed jaw against the take's audio, else its words) and in the motion check's face section (the jaw as it evaluates, `motion_check.py`; a motion test's talk judged against its line's words). Verified on Modal: sh010 with a synthetic take is clean in sync and named 0.6 s late; the base models' talk tests are clean. On the character's Dialogue panel each take's lip sync also says how it reads against its voice (*In sync with the voice*, or the first mismatch and how many more), from its last application's check (`production.dialogue._lip_sync`). In a shot (2027-01-02), the Scene sheet's motion check judges each character's jaw against their dialogue: `derive.scene` and `scene.apply_edits` get the shot's approved lip-synced takes (`production.builders.shot_voices`, from `performance.json`: audio items whose last lip sync was approved, at the frame it was applied) and each character's takes are combined into one voice (`lipcheck.combine`). Only the span of a take is judged: before or after it nothing is known (another line, not recorded yet). **Body capture: the swinging feet kept off the floor** (2027-01-02): where the rig's proportions would make a swinging foot's ball or heel drag (under 6 mm above its floor, moving faster than 0.4 m/s, two frames or more, away from its plants), the foot target is lifted to 12 mm, spread over a few frames and faded out before the two frames next to each plant; *Keep the swinging feet off the floor* in Tune before Apply (default on), its frames counted in the plan's report. The motion check's toe drag leaves those two frames alone too. Verified on Modal: a shuffle keyed onto the base male drags without it and is clear with it, feet ≤ 10 mm. A Live Link Face take applied with its audio is checked the same way (its keyed jaw against the take's own audio, from its start frame), on its change card. **Lip sync follows the audio** (2027-01-02): before keying, a lip sync from words is checked against the take's audio, and where the jaw stays shut through a loud stretch (a word the transcript missed, or timed off) it opens in proportion to the loudness (up to 80% of the take's widest), and where it hangs open in a silence it relaxes, eased in and out, the M/B/P closures kept (`lipcheck.follow`); the card lists what it made follow (*followed*) next to the check after. A take whose lip sync doesn't follow its voice has *Lip sync again* on the Dialogue panel (after saying what it costs, through the budget check): one `perf.apply` at its start frame, the new one made to follow the audio, a change to approve. |
| 4h | Character voices (data) | **Done 2026-12-20** (data and UI only). Each character's voice is in `character.json` → `voice`: `{kind: synthetic \| recorded \| converted, provider, voice_id, recordings, notes}`, edited in the character page's Voice panel, with recordings uploaded to `characters/<slug>/voice/` (kept out of shot and agent inputs, so a new take doesn't make shots stale). `dolly_core.voices`: the provider interface (`synthesize` a line, `convert` a recording), `clean_voice`, `readiness` (what a voice still needs), and a deterministic `fake` provider for tests. No real provider is connected yet (ElevenLabs and OpenAI are listed as not connected); generating dialogue with a voice is the next step. **Dialogue by character (2026-12-21):** the character page's *Dialogue* panel lists every line the script gives them (cues matched by name and aliases), in script order and by scene, with its parenthetical and extension (V.O., O.S.), the shot it falls in (and whether that shot has a file), the voice it would use and what that voice still needs, and the recorded takes already uploaded for that shot (performance.json audio items for the character: *heard* with the transcript's match, or *not timed yet*); a filter shows only lines without a recorded take. `GET characters/<slug>/dialogue/`, read-only: nothing is generated. **Each take against its shot (2026-12-29):** above the lines, each recorded take once, its speech as the Performance panel's bar between its shot's cuts (`TakeFit`), what doesn't fit named, and the start frame Dolly proposes with Approve (`timing.propose_start`, approved through the Performance panel's `…/performance/<take>/start/`; then, if its lip sync was applied, where it still sits), so a character's lines can be timed in one place (`takes` in the payload). **Recording sheet (2026-12-29):** *Recording sheet* downloads the lines without a recorded take as plain text to print or send, by scene and shot, each with its parenthetical, extension and the line it answers (`before`), and how long its shot is (the Scene sheet's length, else *about* the script's estimate; `shot.seconds`, `timed`; `recording.ts`). **Each character's dialogue at a glance (2026-12-30):** on Characters, each card shows the voice (kind, ready or what it still needs) and, once a script is imported, its lines recorded and its takes that don't fit (*12 of 30 lines recorded · 2 takes don't fit · 1 close to a cut*), linking to the Dialogue panel (`…/<character>#dialogue`). `production.dialogue.dialogue_counts` computes every character in one pass over the script, each shot's takes and sheet read once for the whole list (`items[].dialogue`; `recording.ts` `voiceLine`, `dialogueLine`). **A scene's recording sheet (2026-12-30):** the scene's shot editor says how many lines the scene has, from whom, and how many are recorded, and downloads the lines still without a take as one sheet for a session with several actors (by shot, each with its speaker and the line it answers, not repeated when it was just printed), every speaker included, even a cue with no character yet (`GET …/script-scenes/<id>/dialogue/`, `production.dialogue.scene_dialogue`). **Each take's lip sync** (2026-12-31): on the Dialogue panel, each take says where its lip sync stands from its last application (none yet, lip syncing, waiting for you, approved at frame N, rejected, conflict; `production.dialogue._lip_sync`), and the panel and the Characters card count the takes not lip synced. **Lip sync every take that has none** (2026-12-31): the Dialogue panel's *Lip sync N takes* starts one `perf.apply` per transcribed take with no lip sync approved or on its way (`POST characters/<item>/dialogue/lipsync/`), after saying roughly what it costs (the median of the last ten) and the budget check; each lands as its own change to approve. |
| 4i | Review board | **Done 2026-12-20.** **Board** (rail, after Scenes): every shot of every scene in script order, each with its best render's poster (Final of the current version, else the newest current render, else the newest render, marked *out of date*), its status (*no file*, *needs review* when a change to the shot is waiting, *ready*, *rendered* when the current version has a render) and pending approvals; filter by status and scene (kept in the URL). `GET /board/` is read-only: unlike Scenes it prepares nothing. **Shot notes and approvals (2026-12-21):** the shot workspace has *Notes* (who, when, open or resolved, reopenable; open first, resolved ones on request) and **Approve this shot** (`ShotApproval`: who approved which version of the shot file, and at which revision; it holds only while the file is that version, so any change to the shot clears it, and the page says it was approved earlier; *Withdraw* takes it back; approving with notes open asks first). The Board shows each shot's *approved* flag and open notes, with totals in the header; What changed lists approvals and new notes under Decisions. **Continuity and "needs you" (2026-12-28):** each shot card counts its continuity warnings and notes (from `GET /continuity/`, by the shots each issue names; the messages in its tooltip) beside its motion issues and open notes, and the **Needs you** filter shows only the shots waiting on the filmmaker, each saying why (changes to review, open notes, continuity warnings, a proposed shot not yet approved, a rendered shot not signed off; `src/board.ts`, Node tests). **Each shot's dialogue (2026-12-30):** each card says how many of the shot's lines have a recorded take (*2 of 3 lines recorded*; `shots[].dialogue`, the header totals them), from the Dialogue panel's own pass over the script for every character at once (`production.dialogue.dialogue_by_shot`, no Scene sheets read), and **Needs you** counts lines still to record once the shot has a file. **One character's shots (2026-12-30):** a character filter (`?character=viktor`) shows only the shots they're in or speak in, each card with their own lines recorded (`dialogue.by_character`) and only the continuity issues that name them, the scenes' continuity lists the same, and a line totals their shots and lines (`board.ts` `inShot`, `forCharacter`, `boardCharacters`). **Each shot's lip sync** (2026-12-31): each card says how many of its recorded lines are lip synced, the header totals them, and Needs you counts recorded lines with no lip sync approved or on its way (`dialogue_by_shot`). **Lip syncs off the voice** (2027-01-02): each card counts its recorded lines whose lip sync (approved or waiting) doesn't follow the take's voice (*1 off the voice*, from `checks.lipsync.voice`), the header totals them, and Needs you lists them. **Motion issues by kind** (2027-01-02): each card's motion tag says what they are (*2 foot slaps · 1 mouth shut on a loud sound*, three kinds at most, then *+ N more*), the header totals them by kind; from the Scene sheet job's `motion_kinds` (the motion check's `compact` now counts every issue by kind); sheets from before say the total only. |
| 4j | Versions and what changed | **Done 2026-12-20.** A shot's renders can be compared two at a time side by side (tick two in Renders; one play/pause, scrubber and frame steps drive both, older on the left), and the history shows all of them. **What changed** (rail): the last day, 3 or 7 days of revisions, decisions (changes approved or rejected, looks approved, script fixes), agent and review jobs (with cost, and which wait for approval), renders and script imports, from existing data (`GET /activity/?hours=`). **Waiting for you (2026-12-28):** at the top of What changed, whatever the window, everything Dolly proposed that has no answer yet, each linking to where it's decided (`GET /waiting/`, `production.waiting`): changes to review by target, proposed start frames for dialogue, proposed shots by scene, characters and sets the script needs (not dismissed), open notes by shot. **Decide from the list (2026-12-29):** a proposed start frame and a scene's proposed shots get Approve right there, each row saying what it writes (`approve` on the row: the Performance panel's `…/performance/<take>/start/`, refused when the proposal changed; the shot editor's `PUT …/shots/` with `as_proposed`, the shot list's `version` fingerprint, refused with 409 when the list or its script lines changed since); each character or set the script needs gets the Characters or Sets page's Approve (spec only, saying the file it writes; `proposals` on the row); everything else keeps its link. **A finished fix-round run (2026-12-30):** one row per run with rounds still to decide, not one per round under Changes: why it stopped and its best round's focus score against the start, with *Approve round N* (the change card's `changeset-items/<id>/approve/`, saying the file becomes that round's version and the other rounds conflict), left out when the file changed since the rounds were made from it (decide on the Review page); the row links to the best round's review (`waiting._rounds`, `review.rounds_brief`). **Who approved a shot list (2026-12-29):** approving a scene's shot list (in the shot editor or from the list) records who and when on each shot it approves (`Shot.approved_by`, `approved_at`; cleared when the list is saved again unapproved); the editor says *approved by w · Dec 29*, and What changed's Decisions lists each approval once (*Approved the shot list of scene 1: sh010, sc01_sh020*, `activity.shot_lists_approved`). **Script imports say what they touched (2026-12-28):** each import lists the scenes it added, changed or removed (moved ones marked), each changed scene with the shots whose lines it touched, and the shots a removed scene leaves without one (`activity.scene_changes`). **The motion check across versions (2026-12-28):** each finished review that measured motion is listed with its walk's (and tests') check against the previous version's review (fixed / still there / new; `production.motion_changes`, a Python twin of `motion.ts` `motionChanges`), and Style's base-model cards show the current version's walk ("2 motion issues · 1 fixed since the last version"). **Overnight fix rounds in brief (2026-12-30):** under *Agent and review work*, a fix-round run says why it stopped (or that it failed, after how many rounds), its best round's focus score against the review it started from, its motion from start to last round (*Motion better: walk 3 → 1 issue*) and how many rounds wait for you, linking to the best round's review (`work[].rounds`, `production.review.rounds_brief`; `motion.ts` `roundsBriefLine`). **Dialogue recorded** (2026-12-31): What changed lists the takes added to shots in the window by character (*Viktor: 3 takes in sh010, sc01_sh020 · 5 more lines recorded (12 of 30)*), from the revisions' `performance.json` before and after (`production.dialogue.dialogue_since`), linking to the Dialogue panel. **Motion issues new or gone** (2027-01-02): What changed lists, by shot, the motion check's issues new over the window and the ones gone (from the Scene sheets of the shot's file at the window's start and end, matched by kind, character and joint; a shot measured for the first time says so), linking to the shot (`production.motion_since`, cached five minutes). |
| 4k | Continuity checks (data) | **Done 2026-12-20.** `GET /continuity/` (and notes under each scene on the Board): from each shot's Scene sheet and the script, report only: *wardrobe* (a character's file, or a local copy, changes between consecutive shots), *missing* (speaks on screen in the shot's lines but isn't in its file; O.S./V.O. cues don't count), *gap* (in the shots either side but not this one: a note, they may be out of frame), *time of day* (the heading's time against a linked set file named for another time; Dolly can only tell from file names until sheets record the World). Shots without a file or a current sheet are listed as unchecked. *Screen direction* (2026-12-25): across every cut (between a shot file's camera set-ups, and from one shot to the next), two characters in frame in both who swap sides of frame are named ("Mira is screen right of Viktor in sh010 (CAM_B) and screen left in sh020: the camera crosses the line between them"), from each camera's place and each character's mark in the sheets (where they are when the sheet is made). *Positions* (2026-12-26, a note): a character whose mark moves more than 0.5 m across the floor from one shot to the next, both on the same set, while neither shot keys anything that could walk them there ("Viktor's mark moves 1.2 m between sh010 and sh020"). Sheets don't yet say whether a clip moves the rig, so any unmuted clip spanning frames counts as a possible walk (a one-frame action is a held pose); a clip's `moves` flag, once the sheet records it, is taken at its word. *Dialogue timing* (2026-12-27, `timing.py`): a recorded take with a transcript, where it sits in its shot (the frame it was last applied at, else uploaded at), against the shot's frames from its sheet: speech (first word to last) longer than the shot, starting before it or running past its end is a warning, within 0.2 s of a cut a note ("Mira's take runs 4.2 s; sc01_sh020 is 3.0 s"); also on the character's Dialogue panel (each take's `fit`, and the list of takes that don't fit) and on each take in the shot's Performance panel (its speech as a bar between the shot's two cuts, and what doesn't fit). *A start frame that fits* (2026-12-28, `timing.propose_start`): for a take that starts before its shot, runs past its end or sits within 0.2 s of a cut (not one longer than the shot: that's the filmmaker's call), the Performance panel proposes the smallest shift that clears both cuts by 0.25 s ("Start at frame 1031 instead of 1049"); **Approve** (`POST …/performance/<item>/start/` with the frame proposed, refused if the proposal changed) writes the take's `start_frame` as a revision, and a take whose lip sync was applied elsewhere says to apply it again. Nothing moves on its own. *Props* (2026-12-27): from the sheets' floor plan, on the same set, a shot's own object (not linked from the set, not a floor) whose footprint centre moves more than 0.3 m between consecutive shots, or that is in the shots either side of one but not in it, is a note ("“Cup” moves 0.6 m between sh010 and sh020"); the set's own objects are skipped. *Eyelines* (2026-12-28, a note): the same line crossed while one of the two is off screen: across a cut, two characters in both files, at least one in frame each time (and not both in frame both times: that's screen direction), whose look toward each other flips sides of frame ("Viktor looks screen right toward Mira in sh020, and Mira looks screen right toward Viktor in sh030: looking at each other across a cut, they should look opposite ways"), from each camera and each character's mark; nearly in line with the lens doesn't count. It reads where they stand, not where their heads turn. **New or gone in What changed** (2026-12-31): What changed lists, by scene, the issues new over the window and the ones gone (`production.continuity.since`, checking the files at the window's start and end with today's script and shots), linking to the scene on the Board. **New since yesterday on the Board** (2027-01-01): `/continuity/` tags each issue `new` when it came in over the last day (`continuity.mark_new`, from the cached `since`); a shot card has its own "1 new continuity warning" tag, the scene's list marks them *new*, the header counts them, and Needs you lists new warnings first (the older ones after, as "older continuity warnings"). |
| 4f | Rendering and Resolve | **Done 2026-12-19.** **Render** a shot (workspace) or a whole scene (Scenes row: shots whose current version has no render of that quality): EEVEE through the shot camera, split into chunks of 24+ frames rendered in parallel on GPUs (`render_frames`: L4, else A10G or L40S; at most 8 at once; one shader compile per chunk), then `render_shot` mixes the sound strips down and encodes an H.264 MP4 to watch in Dolly and a ProRes 422 HQ `.mov` with PCM audio for Resolve. *Preview* is half size at 16 samples; *Final* uses the shot's own settings. A `Render` row keeps the outputs (blobs, not project files) and the shot version they show, so an out-of-date render says so. **Export to Resolve** (Scenes row, through the Mac helper): each shot's best render (Final of the current version, else the newest Final, else a Preview) is downloaded to `~/Dolly/<project>/exports/scene_NN/` beside an FCPXML 1.8 timeline (absolute `file://` paths, shots in script order) and a CMX 3600 EDL; in Resolve, File → Import → Timeline. **Timeline**, the essentials only, since the master edit is Resolve's: the shot's in/out (drag the ends, or set at the playhead), drag a character's clip to retime it (`shift_clip`), and add a clip from the file at the playhead as a new NLA layer (`add_clip`); all go through the pending list and Apply. |
| 4g | Character review (base models first) | **Done 2026-12-19.** VISION.md's realism standard, as a loop: **Review this version** (Style → base model → Review, or a character's Review realism) renders, in one GPU container with the file's own look, a turntable (video + 8 angle stills), an expression sheet driven by the ARKit face keys (neutral, smile, talk, blink, surprise, frown), a walk from the file's own walk cycle with a tracking camera, and a talking close-up (lip sync of a fixed line plus a blink, body held still); then Claude (Opus 5.5 via the API: it reviews images, it doesn't touch Blender) reviews them against the reference images (the character's `refs/`, then `style/refs/`) and the bar "reads as human, with studio polish, in the cel style": a verdict, scores per aspect, issues with where and a concrete fix, and strengths, never comments on design or story. **Fix with agent** turns the issues you tick into a Claude Code job on that file (a reviewed change). **Approve this version** records it (`style.json approved_bases`, or `character.json approved_look`), refused if the file changed since the review. Reviews of earlier versions stay for comparison side by side. **Proposals get a review (2026-12-20):** an agent's fix from a review is itself reviewed before you look (`review.render` on the proposed hash, then `review.ai`, told which issues it was meant to fix); the Review row links the change item and the review it fixes, and the change card shows the verdict and each aspect score before → after (worse ones bold, with a dot) and links the full review. Meta → Settings turns it off (`Project.settings`, `projects.settings.DEFAULTS`; default on). **Review history (2026-12-20):** the Review page charts each aspect's score across the reviewed versions (one point per version, oldest to newest; proposed versions count once approved), and Style's base-model cards show the latest verdict and whether the current version is reviewed and approved. **Fix rounds overnight (2026-12-21):** on the Review page, *Run fix rounds* from a review of the current version, with a focus (the aspects whose issues to fix), a number of rounds (default 3) and caps (GPU minutes, plan usage). `character.rounds` runs the whole loop in one Modal call (`character_rounds`), so it needs nothing from the Mac: a Claude Code fix (`character_fix`, the focus issues, most severe first) → review renders on a GPU (`rounds_renders`) → the AI review → the next round from that review (`dolly_worker/rounds.py`, rules in `dolly_core.rounds`). It stops early when the verdict is *reads as human*, when the focus scores stop improving, when no focus issues are left, or at a cap. Each round is a proposal against the file as it was when the rounds started, all in one changeset, each with its review (a `Review` of the proposed version, fixing the previous round's), so the change cards show scores before → after and approving one round makes the others conflict. The page lists each run's progress (*Round 2 of 3: rendering*), why it stopped, and each round's verdict and focus score. The budget meter counts the rounds' GPU time (`result.gpu_seconds`). **Issues across versions (2026-12-21):** each review's issues are matched against the previous review (the one a proposed version was asked to fix, else the previous version's: `review.previous_review`) by aspect and wording (`dolly_core.issues`: words in common after folding plurals and endings, best pairs first; no model calls), so each issue is tagged *still there* or *new* on the Review page, the earlier ones it no longer finds are listed as *fixed*, and the change card's review shows the same counts, so an agent's "fixed" is checked against the next review, not its own report. **Motion check** (2026-12-22, report only): `dolly_core.motioncheck` measures a rig's animation from `blender/motion_check.py`'s samples (hips, hips joints, knees, ankles, toes, shoulders, elbows, wrists, and each sole's heel and ball ground points): foot contacts, how far a planted heel or ball slides (mm), knee and elbow angle pops, joint position pops, knees bending backwards, hips travel. It runs on the walk in every review render (shown under the media on the Review page) and on the keyed rig after a `perf.apply` body change (`ChangesetItem.checks.motion`, shown on the change card: "left foot slides 14 mm at frame 40"). **Every character, every shot (2026-12-23):** `derive.scene` (and every Apply) measures each CHAR collection over the shot's frame range (`sheet.motion`), each issue is a ring on that character's timeline lane at its frame (hover for "left foot slides 14 mm", click to go there), and the Board counts them per shot (from the sheet job's `motion_issues`). **Motion tests (2026-12-23):** the Review page's *Propose turn and talk tests* (`POST /motion-tests/`, `character.motion_tests`, CPU) adds a turn in place (180° over about 2 s in four steps, weight shifting foot to foot, the head leading) and a talk (the review's line: nods, breathing, hand beats, a weight shift; jaw and mouth from the lip sync, brows on the stresses, blinks) as new actions next to the walk (`Zen • turn in place — motion test`, `Zen • talk — motion test` and its `(face)` action on the shape keys; fake users, the walk stays the rig's action; proposing again replaces them). `dolly_core.motiontests` builds them by forward kinematics on the rig skeleton and transfers them with the retarget; `blender/motion_tests.py` keys them. Each is measured by the motion check and, once proposed, filmed by `change.motion` (`ChangesetItem.motion_tests`: turn full body, talk waist up, from the front three-quarters); the change card has Walk / Turn in place / Talk tabs. Verified on Modal on both base models: planted feet ≤ 0.2 mm, no pops. **Eyes that look alive (2026-12-23):** the shot's Performance panel → Eyes → *Propose blinks and eye movement* (`POST /shots/<shot>/eyes/`, `perf.eyes`, CPU) samples the character's eye channels and head yaw as they evaluate, and `dolly_core.eyes` proposes an additive layer: the take's own blinks completed to a full close (Live Link under-reads them: Viktor's sh010 take peaks at 0.86), blinks added every 2–6 s where it goes longer than 6 s without one (fast close, slower open, near head turns), saccades and holds only when the take's eyes are still, the eyes leading head turns (a jump ahead, then counter-turning), and the lids lowering with a downward look. `blender/apply_eyes.py` moves the face's action unchanged onto an NLA track "Face" and puts the layer on "Eyes • Dolly" above it (ADD; mute it to get the take back; proposing again replaces it). The motion check now samples the face and flags a **dead stare** (no full blink for more than 8 s) and **fixed eyes** while the head turns more than 25° in a second (`checks.motion.eyes`, shown on the change card and the Review page). Verified on Modal on sh010 (all 10 of Viktor's blinks now close; take keys unchanged) and the base male. **Hands inside the body (2026-12-24):** `motion_check.py` also samples the fingertips (thumb, index, pinky), the chest and the neck, and sizes the body from the mesh at the first sampled frame: the torso (hips to chest across the hips, chest to neck across the shoulders) and each thigh as capsules with an elliptical cross-section, from the vertices each part's bones deform most (10th–90th percentile, centred there). `dolly_core.motioncheck` flags a wrist 2 cm or more inside one, or a fingertip 3.5 cm (a hand resting on the body presses in a little), for more than a frame (`hand_in_body`: "left hand inside the torso, frames 40–52"), report only, wherever the check shows (review renders, body changes, motion tests, the timeline). Verified on Modal: the base walk and the turn and talk tests on both base models are clear; the left hand keyed into the belly is named; in sh010 Viktor's right hand resting on his thigh is clear and his left hand, buried in his lap around frames 216–247, is named. **Review renders include the turn and talk tests (2026-12-24):** when the file has motion tests (`Zen • turn in place — motion test`, `Zen • talk — motion test`), `review_renders.py` films each over its own range as `motion_preview.py` frames them (the turn full body, the talk waist up with its face action, from the front three-quarters) into `videos.test_turn` / `test_talk`, each is measured by the motion check (`renders.tests`), and six stills of each go to the AI reviewer with the others. The Review page's motion column has Walk / Turn in place / Talk tabs, and the motion check below follows the tab. **The AI reviewer reads the motion check** (2026-12-25): the walk's and each test's check go into its prompt as plain text (`motioncheck.as_text`: issues with their frames, plants, joint ranges, hips, eyes), marked as measured (trust the numbers for slides, pops and hands inside; the stills for the look), with each still labelled by its frame (`renders.still_frames`), so its issues name the frame and its motion and feet scores agree with the numbers. **A motion issue takes you to its frame** (2026-12-27): on the Review page (walk and tests) and a change's test videos, each issue's frame, each foot's worst slide and each joint's biggest jump is a link that seeks the video there and pauses, and a strip under the video marks each issue (a marigold dot when high, a ring otherwise, a line for how long it lasts) with the playhead. Every motion video is encoded at 24 fps from the first frame the check measured, so frame → seconds is exact (`motion.ts`: `checkRange`, `frameTime`, `issueMarkers`). The change card's walk video gets no links: the change doesn't record which frame its video starts on. **References side by side** (2026-12-27): under the media, one reference image large (the character's own `refs/` first, then the style's) beside the turntable at an angle you pick, with which references the review's AI pass was given (`refs_used`; the API's `refs`). **The motion check across versions** (2026-12-27): against the review you compare with, else the one its AI issues were compared with, else the last earlier version's, each issue is tagged still there or new (matched by kind and joint, the nearest in frames), the fixed ones are listed, and each foot's worst slide and joint's biggest jump show what they were (`motion.ts` `motionChanges`). **The motion check in the review history** (2026-12-28): under the score chart, one line per measured motion across the same versions (the walk's issues and its worst planted slide, each test's issues; lower is better, each on its own scale; `history[].motion`, `motion.ts` `motionSeries`). **Fix rounds: the motion check round by round** (2026-12-29): each fix round's walk and tests against the round before it (round 1 against the review the run started from): fixed / still there / new (`rounds[].rounds[].motion`, `production.motion_changes.round_motion`), and under the rounds the run in brief, whether motion got better (*Motion better: walk 3 → 1 issue*; `rounds[].motion`, `run_motion`, `motion.ts` `runMotionSummary`). **Decide on a fix round from its row** (2026-12-30): each pending round has Approve / Reject on its row (the change card's `changeset-items/<id>/approve|reject/`), saying what Approve writes (the file becomes that round's version as a new revision; the other rounds of the run conflict). Approving a round marks the run's other pending rounds on that file as conflicts at once, so the run is closed; a round made from a file that has changed since (`rounds[].rounds[].stale`) can't be approved and says why. **The reviewer's issues round by round** (2026-12-30): each round's row also says what the AI reviewer fixed, still finds and finds new against the round before (round 1 against the review the run started from), the texts in the tooltip (each round review's `issue_changes`; `issues.ts` `roundIssues`). **An AI issue takes you to what it names** (2026-12-31): each issue's *where* is a link when it names one of the review's renders (`where.ts` `parseWhere`, from `renders.stills`, `still_frames` and `expressions`): a turntable angle or an expression opens that still under the issue; a frame, still, time or share of the walk, the talking close-up or a motion test switches to that video and pauses there; anything else stays text. **Each character's review on the Characters list** (2026-12-31): each card with a .blend shows whether it's approved, this version's verdict (else the last review's) and its walk's motion issues, linking to its Review page, as Style's base-model cards do; `production.review.statuses` builds every card's status from one query for the reviews and one for the versions waiting. Beside it, the same still from the review it's compared with, and in compare mode a video moment seeks both rows, each by its own frames. **How long each issue has been there** (2026-12-31): each issue still there says since when and in how many reviews in a row (*since Dec 20 · 4 versions*; `production.review.issue_ages`, following `issue_changes`' chain), marked from three, the longest-standing first within a severity. **Stiff joints** (2027-01-01, report only): while the body travels (hips faster than 0.25 m/s) or turns (30°/s), a knee or elbow that doesn't bend, an arm or leg that doesn't swing (an arm judged against the chest it hangs from, a leg against the hips), a spine locked in bend and twist, or a head locked to the hips' turn, for more than about a second, is a `stiff_joint` issue ("left arm doesn't swing, frames 1–109"), wherever the check shows; a whole limb frozen is named once (the arm, not its elbow as well). Verified on Modal: the base walk and the turn and talk tests on both base models are clean; the base walk with its left hand held to the chest is named. The head's yaw is sampled on every rig, with or without ARKit eye keys, so a head locked to the hips is judged on any character (verified on Modal on the base male with its eye keys taken out: the turn test's yaw is about 180° and clean; keyed locked to the hips, it is named). **Stubborn issues on the cards** (2027-01-01): each character card and Style's base-model cards say how many of the shown review's issues (this version's, else the last) have been found three reviews in a row or more, and since when (*2 issues there since Dec 20*, a marigold dot), linking to that review (`production.review.stubborn`, inside `statuses`: no extra queries). **Knees eased through heel strikes** (2027-01-02, an upgrade): the base walk's knee pops at each heel strike were in its keys (the foot controller still at full swing speed on the frame before the heel lands: the knee straightens +10° a frame and bends −5° the next). `dolly_core.contactease` finds the strikes (a heel landing where the knee's speed changes by more than 10° a frame) and re-keys the foot controller over the three frames before each, a Hermite curve arriving at the planted foot's speed; the strike and the plant keep their keys (`blender/contact_ease.py`, job `character.contact_ease`). Registered in `upgrades.py` as `contact_ease`, so the refresh proposes it as a Latest version; upgrades are now proposed one at a time per file (the next waits until the last is decided), and one that conflicted is proposed again on the new version. Verified on Modal on the base male: the knee's jolt at the five strikes 14.7 → 8.8°/frame², no pops, feet still ≤ 5 mm. **Fix rounds at Modal's spend limit** (2027-01-02): when a round's review renders (or the agent's previews) are refused because the workspace is over its spend limit (`dolly_core.spendlimit`, the wording `jobs.budget` also reads), the run stops there instead of failing: *Stopped: Modal's spend limit is reached*, the finished rounds kept as proposals, the cut-short round dropped (`cut_round`); a campaign ends there. **Foot slaps** (2027-01-02): the motion check names a forefoot (the ball) still dropping at 0.3 m/s or more into the frame it stops on the floor, at 70% or more of its fastest drop (`foot_slap`, *right foot slaps down at frame 22*); the base walk slapped at every landing. The `contact_ease` upgrade now also lowers each slapping forefoot from the heel strike before it, leaving the strike at the speed the foot had going out so the curves meet smoothly (or from the clip's first frame). Verified on Modal on the base male: no slaps or knee pops after, the forefoot's last-frame drop 26 → 11 mm, the knee's wobble after contact gone, feet ≤ 5 mm; the whole worker suite passes (84). **Toe drags** (2027-01-02, report only): a swinging foot's ball within 6 mm of its floor while it moves faster than 0.4 m/s along the ground, outside its plants, for two frames or more, is a `toe_drag` issue (*left toe drags along the floor, frames 41–43*); real gait clears about 1.5 cm at its lowest, so only a foot touching the floor counts. The base walks clear by 46 mm or more; the worker suite passes (84). **An arm swinging with its own leg** (2027-01-02, report only): while the body travels, an arm whose forward swing (wrist against shoulder, along the travel) moves with its own side's leg (ankle against hip), correlation over 0.3 across about a stride (1.2 s), both swinging 3 cm or more, is an `arm_with_leg` issue (*left arm swings with the left leg, frames 20–68*); the base male's walk swings against (−0.82). |
| 7 | Helper and add-on | **Done 2026-12-18.** `tools/dolly-helper` (started by `tools/dolly-dev`) on 127.0.0.1:7788. **Open in Blender** (shots, characters, sets, base models): the browser pairs the helper once (a DRF token) and asks it to open a file; it fetches the file and everything it links into `~/Dolly/<project>/` at the same relative paths (unchanged files aren't fetched again) and starts Blender with the Dolly add-on. **Save to Dolly** (sidebar N → Dolly): uploads through a signed S3 URL (the Mac holds no AWS keys; Django checks the bytes match the hash) and commits a revision only if Dolly still has the version you opened, else nothing is overwritten; reopening sets your unsaved copy aside as `<name>.mine-<time>.blend`. Only the add-on (with a key in `~/.config/dolly/helper.json`) can save; only Dolly's page origin can pair or open. Verified: open 45 files in 8.4 s, save → revision, conflict refused, copy kept. **Scrivener (2026-12-19):** the script's `.scriv` (kept in S3 like every project file) opens in Scrivener from Script → *Open in Scrivener* into `~/Dolly/<project>/screenplay/source/`. The page polls the helper, which hashes the package and compares it with the version it fetched and with Dolly's (`package-state`): *Changed in Scrivener → Sync to Dolly* uploads only new files from a snapshot, commits a revision (refused if Dolly's package moved meanwhile, e.g. Save to Scrivener) and re-imports the script; *Dolly has a newer version → Update local copy* re-fetches, moving unsynced edits aside as `<name>.mine-<time>.scriv`. `user.lock` and `.DS_Store` never sync. |
| 8 | Script doctor and Save to Scrivener | **Done 2026-12-18.** Script → **Check**: deterministic rules, no model, formatting and consistency only. Fixes (approve one by one): camera directions formatted as action → shot; scene headings formatted as shots → scene heading; a name spelled differently from its cues (MEDIUM - ON VICTOR → VIKTOR, cues and camera directions only, never dialogue or action). Listed only: headings missing INT./EXT. or a time of day; characters who speak but aren't in Dolly (or have no `.blend`); locations with no set. **Save to Scrivener** splices only the fixed paragraphs (`rtf.splice_element`: Scrivener paragraphs share a `\pard`, so a type change gets its own and the original is restored after it), re-parses to prove nothing else changed, updates `docs.checksum`, commits a revision (the previous one keeps the pre-save copy), writes the `.scriv` at the path you set (local only; refused while `Files/user.lock` exists or if the documents there differ from what Dolly imported), then re-imports. Verified on a copy of the real `.scriv`. **Approve all like this (2026-12-20):** fixes that are the same change (same kind and type change; a spelling fix also keeps its name pair) are grouped, with one button per group that approves its open fixes as a batch (`ScriptFix.batch`) and an *Undo all* for that batch. Not yet: a Scrivener snapshot before saving (needs its on-disk format). |
| 9 | Style | **Done 2026-12-18** (golden-image style checks: part 1 done 2026-12-20, see the end of this row). **Style** view: name, written guide, your look/lighting/materials/clutter rules, palette, reference images, base models (upload a `.blend`; it previews), and Clone from another project (deep copy, `cloned_from` recorded). Agents read the guide, rules and palette verbatim; Dolly never writes them. **Create from base** (`character.from_base`, CPU): a copy of the base restructured into the character-file convention (one top-level collection named after the character, which shots link; the base's own preview camera, ground and lights moved to a `Scene` collection that is never linked; a preview action on the rig unassigned but kept as a clip), with the base version recorded in `character.json`. Uploading a new version of a base marks its characters *base updated*; **Rebase** is a Claude Code job that carries the base's changes over and keeps the character's own, reviewed like any change; approval records the new base version. Characters linked into shots: all their visible top-level collections, one override hierarchy each. Verified live: base upload + preview 83 s, Create from base 38 s, a Viktor + Mira shot file 318 s ($0.24). Not yet: golden-image style checks. **Look settings (2026-12-20):** Style → Look settings has *animate on twos* and *variable line thickness* (`style.json settings`, both off by default); agents read the ones that are on, and Render has an *Animate on twos* checkbox (default from Style) passed to `render.shot` as `on_twos` (sent only when on; the `Render` row records it). **Animate on twos in renders (2026-12-21):** with `on_twos`, `render.shot` renders only every other frame (the shot's first, then every second: `render_frames.py` with `frame_step` 2, chunks of an even length so each starts on a drawing) and holds each for two frames in the MP4 and the ProRes `.mov`; the length, the frame rate and the mixed-down sound are unchanged, and the result reports `on_twos_applied` and its number of `drawings`. Variable line thickness is recorded but not applied: character outlines are the *ASW Outline OffsetOnly* geometry-nodes shells (their Thickness input can read a per-vertex attribute; the group also has Camera / distance-scaling inputs, unused in the files), sets use inverted-hull Solidify and Displace; how much a line should vary is a look decision to make first. **Golden-image style checks, part 1 (2026-12-20):** approved reference stills per view of a character, set or base model (`ReferenceStill`; approving a new one retires the old, kept for history) and comparisons against them (`StyleComparison`: `POST /references/<id>/compare/` with a PNG), scored by `dolly_core.stylecheck` (numpy only, with its own PNG codec): SSIM on luminance for structure and CIE Lab ΔE for colour, a 0–1 score, the share of pixels that clearly changed, and a heat map (the reference faded, changes in ink). Report only. Not yet: rendering the stills to compare (a daytime task) and a page for it. |
| 10 | Deployment | **Part 1, production config: done 2026-12-20** ([DEPLOY.md](DEPLOY.md)). `frontend/Dockerfile` (Vite build → nginx, proxying `/api`, `/admin`, `/static` to the backend, unbuffered for the event stream), the backend image (gunicorn, collectstatic served by WhiteNoise, unprivileged user, health check), `docker-compose.prod.yml` (web, backend, consumer, optional local Postgres), production settings from env vars (TLS at the load balancer, HTTPS redirect except `GET /api/health/`, HSTS, secure cookies) with `manage.py check --deploy` clean (tested). Verified by building both images and running the stack locally. **Part 2, Terraform: written 2026-12-20, not applied** (`infra/terraform/`, passes `fmt -check` and `validate`): VPC without a NAT gateway, ALB with HTTPS, ECS Fargate (app = web + backend in one task, consumer), RDS Postgres 16 with PITR and deletion protection, Secrets Manager, the events FIFO queue + DLQ, ECR, scoped IAM (task role, workers user); about $75 a month, so applying it is the owner's decision. **Part 3, CI: done 2026-12-20** (`.github/workflows/ci.yml`): on every push and pull request, core tests, backend tests against a Postgres service (plus a check that migrations are up to date), frontend type check and build, and Terraform `fmt -check` + `validate`; on main, the backend and web images are built (not pushed). Still to do: pushing images to ECR and deploying (needs AWS credentials in GitHub, the owner's call), `modal deploy`. |

**MVP:** phases 0–6, including the whole Scene workspace (4, 4b, 4c).

**First milestone (scene workspace):**
1. Log in, open *The Stranger*, open a scene. See its script lines on the timeline, the cameras on the plan, and a
   Draft preview you can scrub.
2. Drag camera 2 on the plan and move the cut to it by 12 frames. Draft updates instantly. Press **Look**, and get a
   true EEVEE frame with the edits in a few seconds.
3. Press **Apply 2 edits**. A new scene revision appears, and opening it in Blender shows the same camera and cut.

**Second milestone (agent):**
1. In Characters, see that a character in the script is missing. Open Bridget, change her hair to a short bob, and
   press **Update character**.
2. Close the laptop.
3. Reopen it. Jobs shows the job as done, and the pending changes show before/after turnarounds plus previews from
   every scene she appears in. Approve.

## 13. De-risking experiments (before Phase 0)

Throwaway work in `scratch/`, not Dolly code.

1. **Scrivener round-trip.** Import a copy of a `.scriv` and check every element type is recognised against the
   project's FDX export. Then replace one scene's text, write it back, and confirm Scrivener opens it cleanly.
   (`Served_Screenplay.scriv` has no screenplay text yet, so this ran on `POC_Mystery_Reshoot.scriv`.)
2. **Async loop.** A Modal job writes to S3 and pushes events and heartbeats to SQS. A local consumer catches up after
   being offline, and a message sent to the job's S3 inbox reaches the running job.
3. **Relink and materialise.** Copy `poc_mystery_remake/sh010` and its linked set into the section 6.2 layout,
   rewrite the library paths, and confirm headless Blender opens it with every link resolved and renders a frame.
4. **Scene sheet and Draft.** From that same `sh010`:
   - extract a sheet (cameras, keys, markers, NLA strips);
   - export a GLB with baked animation;
   - load it in a bare three.js page and scrub it through the scene camera;
   - apply one `set_camera_key` edit headlessly and confirm the result.

   This tests the whole Scene workspace loop, and shows how far the Draft view's approximation of the look falls
   short.

### Results so far (2026-12-17)

**Experiments 3 and 4 passed** on `poc_mystery_remake/sh010`. The code is in `scratch/dolly_spike/`.

- **Relinking and copying into the new layout:**
  - the scene and its lounge set copied over with every path rewritten;
  - all 26 linked set objects resolve headlessly;
  - the scene renders correctly.
- **Scene sheet:** reads the real scene correctly, including:
  - the camera with depth of field focused on a rig bone;
  - an implicit single shot, since the scene has no markers;
  - the appended character's action and facial shape-key animation;
  - a sound strip starting before frame 1;
  - the set footprints for the plan view.
- **Draft:**
  - loads in about 0.6 s;
  - the browser camera built from the sheet frames the shot exactly like EEVEE, before and after edits;
  - colours need the export-time preparation in section 7.5.
- **Edits.** A move and re-aim on the plan plus a lens change applied headlessly:
  - saving took 0.1 s;
  - the re-extracted sheet matched the edits;
  - the EEVEE Look frame matched Draft's framing (about 10 s locally at 25% resolution, cold start);
  - re-applying the same edits to the changed scene was rejected, with nothing written.
- **Dialogue.** The existing `dialogue_timing.json` doesn't line up with the take's voice strip. This confirms the
  `scene.align_dialogue` job is needed rather than reusing old timing files.

**Experiment 2 passed.** The code is in `scratch/async_spike/`.

- A deployed Modal job (12 steps, about 90 s) was spawned, and the local process exited at once. With no consumer
  running, the job:
  - wrote content-addressed blobs and a result manifest to S3;
  - sent 15 ordered events to `dolly-dev-events.fifo`;
  - picked up a message dropped into its S3 inbox 35 s in.
- About two minutes later the consumer started. It drained that job's events plus those of a second job left over
  from an earlier attempt, also completed unattended:
  - each job's events arrived in order and interleaved with the other's;
  - sequence numbers were contiguous, with nothing missing;
  - the oldest event was 162 s old when it arrived.
- Modal's own call status agreed with the result in S3, which is what stuck detection will check.

**Experiment 1 passed** on a copy of `POC_Mystery_Reshoot.scriv`. The code is in `scratch/scriv_spike/`.

- **Import:** all 129 elements match the FDX export exactly (type and text), giving 5 scenes. Elements are typed by
  paragraph geometry alone (table in section 7.6).
- **Write-back.** One scene was replaced with an edited version that adds a character, parenthetical and dialogue,
  and uses curly quotes and em dashes:
  - only that scene's byte range changed;
  - the other scenes re-parse identically;
  - macOS's RTF reader accepts the file;
  - the only files that changed are the document's `content.rtf` and `docs.checksum`.
- **Scrivener** opened the edited copy without complaint, showed the right element types (including the
  parenthetical), and left the content as written.
- **Learned along the way:**
  - the whole screenplay can be one binder document;
  - Scrivener renames the `.scrivx` to match the package;
  - `Files/user.lock` marks an open project;
  - none of your projects has a snapshot yet, so the snapshot format is still unknown;
  - `POC_Mystery_Reshoot.scriv` exists both in the repo and in `~/Documents` (identical today). Dolly needs one
    registered location per project.

## 14. Risks and open questions

- **Scrivener RTF fidelity.** Scrivener's RTF dialect and the `.scrivx` structure aren't formally documented.
  Experiment 1 passed on one project. The remaining unknowns:
  - other script formats, or custom element geometry, would need their own signature table;
  - the snapshot format;
  - scene matching when you heavily rewrite or reorder scenes in Scrivener.
- **Sandboxed `bpy` quality.** Generated scripts can make unwanted changes. Mitigation: target-scoped
  materialisation, a check that lists the datablocks a script changed, and mandatory preview before proposing.
- **Changes ripple through linked assets.** One character change touches many scenes. The affected-scene previews
  make it visible, but they cost renders; previews may need capping or batching.
- **Latency.** Even with caching and warm containers, a character update takes minutes. The UI should treat it as a
  job, never as a spinner.
- **Draft vs Look fidelity.** Cel shading and outlines in three.js won't match EEVEE exactly. Mitigation: treat Draft
  as blocking-only, and make Look one click away and fast (warm worker, scene preloaded).
- **Reading cameras and cuts from arbitrary `.blend` files.** Hand-built scenes may use constraints, rigs or
  drivers that the sheet can't describe as simple keys. The sheet marks those cameras *edit in Blender*, and the web
  UI won't offer edits it can't apply faithfully.
- **Edits against a changed scene.** If you save from Blender while web edits are pending, the edits are checked
  against the new sheet and rejected if they no longer apply, never silently merged.
- **GLB size and export time.** Big sets make heavy GLB files. Decimated geometry, Draco compression, and caching per
  linked asset (re-exporting a scene only when its own content changes) keep this down.
- **Provider parity.** Claude Code and OpenAI models may handle the MCP tools differently. The Claude Agent SDK is
  the reference, and other providers are added after it works.
- **Prerequisites:**
  - Done:
    - code lives in this repo, restructured;
    - dev AWS resources exist: the `dolly-dev` IAM user, `dolly-dev-events.fifo` plus its dead-letter queue, and the
      `dolly-dev/` prefix in `12thststudio-3d`;
    - the Modal secret `dolly-dev-aws` and the local `dolly-dev` AWS profile.
  - Still needed:
    - provider API keys (Anthropic, and others later) as Modal secrets;
    - eventually, prod equivalents.

## 15. Success criteria

- Both milestones (section 12) work end to end.
- Scrubbing Draft feels instant, and a Look frame arrives in under ~10 s with a warm worker.
- An edit applied from the web UI and opened in desktop Blender matches exactly what Draft and Look showed.
- Every change is reversible from the UI, per scene, character, setting or style.
- The nightly Postgres backup restores cleanly. Restore was tested on 2026-12-18 and matched row for row.
- Imported projects open headlessly with every library link resolved.
- Approved scene edits reach Scrivener with a "Before Dolly" snapshot and no corruption, across repeated round-trips.
- The same container images run locally and on ECS with only env-var changes.
