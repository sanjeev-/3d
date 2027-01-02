"""Character review (VISION.md: the realism standard): renders of a base model or a character, and an AI review of
them against the filmmaker's references and the "reads as human" bar.

Renders (one GPU container, so EEVEE compiles its shaders once): a turntable (video + 8 angle stills), an expression
sheet from the ARKit face keys, a walk from the file's own walk cycle, a talking close-up with lip sync and a blink,
and the file's motion tests when it has them (a turn in place and a talk, dolly_core.motiontests: ``test_turn`` and
``test_talk``). The walk and each test are also measured (the motion check: foot slide, pops, flipped knees, hands
through the body). The reviewer names what's off and where, and proposes fixes; the filmmaker approves any fix like
any change.
"""
from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path

from dolly_core.motioncheck import as_text
from dolly_core.motiontests import TALK_LINE, TESTS, talk_words      # the same line as the talk motion test
from dolly_core.performance import lipsync_channels

from .blender import SCRIPTS, BlenderError, run
from .motion import motion_check, test_voice
from .performance import _ffmpeg


def talk_plan(fps: int = 24) -> dict:
    words = talk_words()
    frames, ch = lipsync_channels(words, fps)
    return {"channels": ch, "frames": frames, "line": TALK_LINE}


def run_review_renders(*, reporter, store, target: str, inputs: dict, turntable_frames: int = 72, walk_frames: int = 120) -> dict:
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root = td / "project"
        store.materialize(inputs, root)
        out = td / "out"
        talk = talk_plan()
        plan = td / "plan.json"
        plan.write_text(json.dumps({"turntable_frames": turntable_frames, "walk_frames": walk_frames, "talk": talk}))
        reporter.heartbeat("Rendering the turntable, expressions, walk and talk tests", progress=0.1)
        log = run(root / target, SCRIPTS / "review_renders.py", str(plan), str(out), timeout=5400)
        line = next((l for l in log.splitlines() if l.startswith("DOLLY_REVIEW ")), None)
        if not line:
            raise BlenderError(log[-3000:])
        rep = json.loads(line.split(" ", 1)[1])
        reporter.heartbeat("Encoding the videos", progress=0.85)
        res = {"report": rep, "videos": {}, "stills": {}, "still_frames": {}, "expressions": {}, "talk_line": talk["line"],
               "tests": {}}
        tests = rep.get("tests") or {}
        for name in ("turntable", "walk", "talk", *(f"test_{k}" for k in tests)):
            frames = sorted((out / name).glob("*.png")) if (out / name).exists() else []
            if not frames:
                continue
            mp4 = td / f"{name}.mp4"
            _ffmpeg("-framerate", "24", "-start_number", frames[0].stem, "-i", str(out / name / "%04d.png"), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", str(mp4))
            res["videos"][name] = store.put_file(mp4)[0]
            # stills for the reviewer: 8 turntable angles; 6 evenly spaced frames of the walk, the talk and each test
            want = 8 if name == "turntable" else 6
            picks = [frames[round(i * (len(frames) - 1) / max(1, want - 1))] for i in range(want)] if len(frames) > want else frames
            res["stills"][name] = [store.put_file(f)[0] for f in picks]
            if all(f.stem.isdigit() for f in picks):             # Blender's #### names: the frame each still is of
                res["still_frames"][name] = [int(f.stem) for f in picks]
        for f in sorted((out / "expressions").glob("*.png")) if (out / "expressions").exists() else []:
            res["expressions"][f.stem] = store.put_file(f)[0]
        if "walk" in rep.get("rendered", []):
            reporter.heartbeat("Measuring the walk (foot slide, pops, knees)", progress=0.95)
            w = rep.get("walk", {}).get("frames") or [0, 0]
            res["motion"] = motion_check(root / target, td / "motion", first=w[0], last=w[1])
        for i, (key, t) in enumerate(tests.items()):
            reporter.heartbeat(f"Measuring the {TESTS.get(key, {}).get('label', key).lower()} test", progress=0.96)
            res["tests"][key] = {"action": t["action"], "label": TESTS.get(key, {}).get("label", key.title()),
                                 "about": TESTS.get(key, {}).get("about", ""), "frames": t["frames"][1] - t["frames"][0] + 1,
                                 "motion": motion_check(root / target, td / f"motion_{key}", action=t["action"],
                                                        voice=test_voice(key))}
        return res


# ---------- the AI reviewer (the Anthropic API: reviewing images, not touching Blender) ----------
ASPECTS = ("proportions", "silhouette", "face", "expressions", "hands", "motion", "feet_contact", "eyes", "materials_and_line")
SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["reads_as_human", "close", "not_yet"]},
        "summary": {"type": "string"},
        "scores": {"type": "object", "properties": {a: {"type": "integer"} for a in ASPECTS}, "required": list(ASPECTS),
                   "additionalProperties": False},
        "issues": {"type": "array", "items": {"type": "object", "properties": {
            "aspect": {"type": "string", "enum": list(ASPECTS)},
            "severity": {"type": "string", "enum": ["high", "medium", "low"]},
            "where": {"type": "string"}, "what": {"type": "string"}, "fix": {"type": "string"}},
            "required": ["aspect", "severity", "where", "what", "fix"], "additionalProperties": False}},
        "strengths": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "summary", "scores", "issues", "strengths"], "additionalProperties": False,
}

PROMPT = """You are reviewing review renders of a 3D character for an animated feature aimed at the top festivals.
The style is cel / toon shading in the spirit of Satoshi Kon (Perfect Blue): judge against that style, not photorealism.
The bar: the character must READ AS HUMAN, with the polish of the best studio animation (think Studio Ghibli):
believable, aesthetically pleasing proportions, silhouette and face; expressions that read clearly; smooth, weighted
motion with planted feet, no stiff joints, no popping, eyes that feel alive. If reference images are included, the
character should look like them.

You review craft only. Never comment on story, personality, costume choices or what the character "should" be:
those are the filmmaker's. Be specific and honest: name what's off, where (which view, which expression, which
part of the walk or talk), and a concrete technical fix an artist or a Blender agent could make (e.g. "shorten the
upper arm by about 5%", "the smile shape key pulls the lower lip down; raise mouthSmile's lower-lip weight").
Score each aspect 1-10 (10 = studio-feature quality). Keep the summary to 2-3 sentences."""


MEASURED = """Measured motion. The numbers below are MEASURED from the rig's joints frame by frame (the motion check:
foot slide, knee and elbow pops, flipped knees, hands inside the body, blinks and a fixed stare); the stills cannot
show these, so trust the numbers for them, and use the stills for the look. When a measured issue matters, name it
with its frame in "where" (e.g. "walk, frame 26: the left knee pops") and give a fix. Score motion and feet_contact so
they agree with the numbers: a measured slide, pop, flip or hand through the body caps feet_contact or motion at 6,
several at 4; clean numbers are no proof of good motion, so judge the rest (weight, arcs, timing, posture) from the
stills. Don't invent frame numbers: name a frame only from this list or a still's own frame."""

STEP_LABELS = (("walk", "walk"), ("talk", "talking close-up"))


def review_prompt(name: str, notes: str, listing: list[str], motion: dict | None = None) -> str:
    """The reviewer's prompt: the brief, the files to read and, when measured, the motion check of the walk and each
    test as plain text (motion: {"walk": motioncheck.compact, "test_turn": ..., "test_talk": ...})."""
    measured = []
    for key, label in (("walk", "The walk"), *((f"test_{k}", f"The {t['label'].lower()} test") for k, t in TESTS.items())):
        if (motion or {}).get(key):
            measured.append(as_text(motion[key], label))
    return (f"{PROMPT}\n\nCharacter: {name}." + (f" Notes from the filmmaker: {notes}" if notes else "")
            + "\n\nThe renders are image files in the current folder. Read EVERY one of them with the Read tool "
              "before you answer:\n" + "\n".join(listing)
            + (f"\n\n{MEASURED}\n\n" + "\n\n".join(measured) if measured else "")
            + "\n\nAnswer with the structured review only.")


def run_ai_review(*, store, images: dict, refs: list, name: str, notes: str = "", model: str = "claude-opus-5-5",
                  motion: dict | None = None, frames: dict | None = None) -> dict:
    """images: {"turntable": [hashes], "expressions": {name: hash}, "walk": [hashes], "talk": [hashes], and the motion
    tests' "test_turn" / "test_talk": [hashes] when the file has them}. motion: the motion check of the walk and each
    test, by the same keys (run_review_renders' "motion" and "tests"), given to the reviewer as measured text; frames:
    the frame each still is of, by the same keys (run_review_renders' "still_frames"). Runs through
    Claude Code headless (so it can bill to the Claude subscription); Claude reads the image files it's given."""
    import tempfile
    from .claude_cli import ask_json
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        listing = []

        def add(label, h, fname):
            (td / fname).write_bytes(store.get_bytes(h))
            listing.append(f"- {fname}: {label}")
        for i, h in enumerate(refs[:6]):
            add(f"reference image {i + 1} from the filmmaker", h, f"ref_{i + 1}.png")
        tt = images.get("turntable", [])
        for i, h in enumerate(tt):
            add(f"turntable in the rig's rest pose (a T-pose, for judging proportions and topology, not posture), "
                f"{round(i * 360 / max(1, len(tt)))} degrees from the front", h, f"turntable_{i + 1:02d}.png")
        for k, h in images.get("expressions", {}).items():
            add(f"expression: {k}", h, f"expression_{k}.png")
        test_labels = [(f"test_{k}", f"{t['label'].lower()} motion test ({t['about']})") for k, t in TESTS.items()]
        for key, label in (*STEP_LABELS, *test_labels):
            seq = images.get(key, [])
            at = (frames or {}).get(key) or []
            for i, h in enumerate(seq):
                where = f"frame {at[i]} (still {i + 1} of {len(seq)})" if len(at) == len(seq) else \
                    f"frame {i + 1} of {len(seq)} (evenly spaced)"
                add(f"{label}, {where}", h, f"{key}_{i + 1:02d}.png")
        prompt = review_prompt(name, notes, listing, motion)
        review, meta = ask_json(prompt, SCHEMA, files_dir=td, model=model)
    review["model"] = model
    review["usage"] = meta
    return review
