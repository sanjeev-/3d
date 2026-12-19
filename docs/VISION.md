# Dolly: long-term vision

What Dolly is for and where it's going. `DOLLY.md` describes how Dolly is built; this describes the destination, so
every feature (and every overnight run) can be judged by whether it moves Dolly towards it. It changes rarely; when
it does, the owner changes it.

## North star

**Award-winning animated films, made by one filmmaker, with Dolly as the studio.** Short films first (about 10
minutes), then features (1.5–3 hours), aimed at the top festivals and awards: Cannes, the Academy Awards. The bar is
exceptional craft in every frame. **Quality always wins over speed;** there is no deadline that justifies a weaker
shot.

## The division of labour

| The filmmaker | Dolly | DaVinci Resolve |
|---|---|---|
| The script (written in Scrivener), the story and every creative idea | Translating the script to the screen: sets, characters, blocking, camera, dialogue, animation and touch-ups | Final edit, colour, music, sound design and delivery (DCP) |
| Approving everything before it exists | Proposing; never creating or deciding on its own | |

- **The script is the source of truth.** Dolly reads it; it never writes story, dialogue or structure.
- **Dolly proposes, the filmmaker approves.** Dolly infers presets from the script (the sets its scene headings
  need, the characters its cues and descriptions need, the shots its cuts mark, where people stand, a camera set-up)
  and shows them as proposals. Nothing is created (no set, character or shot file) until it's approved. Where the
  script is specific, the proposal follows it exactly; where it's silent, the proposal is a neutral, conventional
  first guess, clearly marked as one.
- **Every result is editable.** Anything Dolly or an agent makes can be hand-tuned, in Dolly or in desktop Blender
  (Open in Blender / Save to Dolly), and the tuned version is what counts. The UI is flexible and permissive: it
  helps, it never locks the filmmaker out.

## The look

- **Default style: cel-shaded, in the spirit of Satoshi Kon** (*Perfect Blue*): fully 3D-rendered sets and characters
  in a toon / cel-shaded style, with lifelike motion. Not painted backgrounds; real 3D sets rendered in the style.
- **Style settings** (per project, defaults in brackets): animate on twos, a render checkbox [off]; variable line
  thickness, a Style setting [off]. The look is set per project in Style, and agents read it.
- **Delivery:** 1920×804 (2.39:1 scope), 24 fps, until a 4K/2K-DCP pipeline is worth it. Finals render in EEVEE.
  Resolve makes the DCP.

## The realism standard

Characters and motion must **read as human**, judged against the toon style, not photorealism:

- proportions, silhouettes and faces that are aesthetically pleasing and believable (unless deliberately not);
- smooth, weighted, professional motion: no foot sliding, no stiff joints, no dead eyes, no popping;
- the polish of the best studio animation (think Studio Ghibli): nothing that looks like a default rig or an
  amateur render.

If the filmmaker provides reference images, characters should look like them. Dolly helps judge this: turnaround
videos, stills and animated tests for review, and an AI reviewer that names what's off (and where, and when) and can
propose fixes, which the filmmaker approves like any other change. Realism of characters and animation is today's
biggest gap, so it's the first priority.

## Characters

- **The base models are the source of truth** (with reference images). Every character starts from a base and is
  iterated until approved.
- Dolly makes review easy: turnarounds, expression and pose sheets, short motion tests (walk, turn, talk), side by
  side with references and earlier versions.
- Agents can iterate on a character (proposals, reviewed), and review realism themselves, including overnight.

## Motion

All sources, combined and always hand-tunable:

- **Mocap:** the filmmaker performs (iPhone Live Link Face for the face; video for the body) and is willing to
  mocap everything. Body mocap must become keyframes on the rig, not just reference.
- **AI motion tools** and **agentic workflows:** agents can clean up and touch up mocap, or animate fully, and
  their passes can be tweaked again on top.
- **Hand-tuning in Blender** is the final word.

## Voices and dialogue

Each **character has a voice** tied to it, of one of three kinds: **synthetic** (an AI voice), **recorded** (an
actor's or the filmmaker's own takes), or **recorded and converted** (a recording re-voiced by AI to the character's
voice). Dolly handles dialogue end to end: recording or generating lines from the script, timing them, and lip sync
that looks natural in the style. Music and sound effects stay in Resolve.

## At feature scale

A feature is hundreds of shots, so Dolly has to help a perfectionist keep track:

- **continuity checks** across shots: wardrobe, props, positions, eyelines, screen direction, time of day;
- a **review board**: every shot's latest render, its status and what's waiting for approval;
- **versions per shot** that can be compared side by side;
- **"what changed since yesterday"**: renders, approvals, overnight work, script changes;
- shot-level notes and approvals, so nothing slips.

## Working style

- **Overnight work:** the code routine improves Dolly each night (see `NIGHTLY.md`). Content work also runs
  overnight on Modal: character turnarounds and realism reviews, agent animation passes. All of it waits for
  approval in the morning.
- **Budget:** about **$100 a month** for Modal and AI services combined. Dolly should show what each job cost and
  stay inside it.
- **Privacy:** sending scripts, references, recordings and renders to AI services is fine.
- **Collaborators later:** single-user today, but built so that collaborators (and eventually other filmmakers)
  can be added without re-architecture: organisations, per-user attribution, approvals that record who approved,
  nothing tied to one Mac.

## Milestones

1. **A short film made end to end in Dolly,** festival-ready: every shot built, animated, voiced and rendered
   through Dolly, finished in Resolve. (Not necessarily the POC mystery.)
2. **The realism bar met consistently:** characters and motion that read as professional animation, with review
   tools that prove it shot by shot.
3. **A feature film's worth of scale:** hundreds of shots managed with continuity, versions and review.
4. **Collaborators:** others working in the same project.

## Where Dolly is today (2026-12-19), against this vision

Built: script import and formatting checks, Save to Scrivener, shot lists from the script's cuts, shot files with
sets and characters linked, 3D blocking and camera, performance (lip sync, Live Link Face, body capture as
reference), rendering with Resolve export, Style with base models, Open in Blender.

Biggest gaps, in priority order:

1. **Realism of characters and animation:** body mocap onto the rig; AI motion; agent animation and cleanup
   passes; motion and character review tools (turnarounds, motion tests, an AI realism reviewer).
2. **Propose → approve everywhere:** sets, characters and shots inferred from the script as proposals before
   anything is created.
3. **Character voices:** synthetic, recorded and converted voices tied to characters; natural lip sync.
4. **Style settings:** animate on twos, variable line thickness, scope delivery format by default.
5. **Feature-scale tools:** continuity, review board, version compare, "what changed".
6. **Content overnight on Modal** within the budget, with cost tracking.
7. **Collaboration-ready** and deployable (Phase 10).

When choosing what to build next, pick from the top of this list first, and prefer work that makes the next
finished frame better over work that makes Dolly bigger.
