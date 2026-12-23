"""Building a new shot file before the agent places the characters (DOLLY.md: Scenes → Create shot file).

Deterministic, not the agent: link the set's top-level collections (never `Scene`) and its World, add a starting
camera at the set's own preview camera, and link each character with an override. The agent then only places the
characters from the script; the camera stays the director's.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .blender import SCRIPTS, BlenderError, run, run_empty


def offers(path: Path) -> dict:
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "c.json"
        run(path, SCRIPTS / "collections_of.py", str(out))
        return json.loads(out.read_text())


def character_collection(name: str, info: dict, wanted) -> list[str]:
    """Which top-level collections are the character: character.json "collection" (a name or a list) if set, else
    every visible top-level collection except `Scene` (a base model keeps its rig, body and head apart)."""
    names = [c["name"] for c in info["collections"]]
    if wanted:
        wanted = [wanted] if isinstance(wanted, str) else list(wanted)
        bad = [w for w in wanted if w not in names]
        if bad:
            raise BlenderError(f"{name}: character.json names collection(s) {bad}, but the file has {names}")
        return wanted
    visible = [c for c in info["collections"] if not c["hidden"] and not c["is_scene_collection"]]
    if not any(c["armature"] for c in visible):
        raise BlenderError(f"{name}: no visible collection with a rig ({names}); set \"collection\" in its character.json")
    return [c["name"] for c in visible]


def build_shot(root: Path, target: str, plan: dict, reporter=None) -> dict:
    """Create root/target from the plan built by Django (production.builders.shot_file)."""
    rel = lambda p: "//" + "../" * (len(Path(target).parts) - 1) + p
    set_file = root / plan["set"]["file"]
    if reporter:
        reporter.heartbeat("Reading the set", progress=0.03)
    s = offers(set_file)
    out = root / target
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "plan.json"
        p.write_text(json.dumps({"shot": plan["shot"], "fps": plan.get("fps", 24), "frames": plan.get("frames", 120),
                                 "resolution": plan.get("resolution", [1920, 1080]), "camera": s.get("camera"),
                                 "set": {"name": plan["set"]["name"], "path": rel(plan["set"]["file"]), "world": s.get("world"),
                                         "collections": [c["name"] for c in s["collections"] if not c["is_scene_collection"]]}}))
        if reporter:
            reporter.heartbeat("Linking the set", progress=0.05)
        run_empty(SCRIPTS / "new_shot.py", str(p), str(out))
        chars = []
        for c in plan.get("characters", []):
            info = offers(root / c["file"])
            chars.append({"name": c["name"], "path": rel(c["file"]), "collection": character_collection(c["name"], info, c.get("collection"))})
        linked = []
        if chars:
            if reporter:
                reporter.heartbeat("Linking the characters", progress=0.07)
            cj = Path(td) / "chars.json"
            cj.write_text(json.dumps(chars))
            res = run(out, SCRIPTS / "link_characters.py", str(cj))
            line = next((l for l in res.splitlines() if l.startswith("DOLLY_LINKED ")), None)
            if not line:
                raise BlenderError(res[-3000:])
            linked = json.loads(line.split(" ", 1)[1])
    return {"characters": linked, "camera": s.get("camera")}


def run_shot_camera(*, reporter, store, target: str, inputs: dict, mark: dict, resolution=(1920, 804), frame: int = 0) -> dict:
    """A camera set-up from the script's shot mark (dolly_core.camera): measure the shot's characters, frame them as
    the words say (neutral guesses where they're silent, listed), place the shot camera on a copy, and propose it as a
    change with before/after frames. Nothing reaches the project until it's approved."""
    import os

    from dolly_core import camera as cm

    from .blender import Workspace
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        store.materialize(inputs, root)
        remote = None
        if os.environ.get("DOLLY_REMOTE_RENDER"):
            from .remote_render import make_remote_renderer
            remote = make_remote_renderer(store, inputs, target)
        ws = Workspace(root, target, remote_render=remote)
        try:
            reporter.heartbeat("Measuring the characters in the shot", progress=0.15)
            geo = Path(td) / "measure.json"
            run(ws.blend, SCRIPTS / "shot_camera.py", "measure", str(geo), str(frame))
            m = json.loads(geo.read_text())
            current = m.get("camera")
            if current and current.get("moves"):
                raise BlenderError(f"The shot camera {current['name']} moves; Dolly only proposes a still set-up. Set this one up in Blender.")
            if current and current.get("linked"):
                raise BlenderError(f"The shot camera {current['name']} is linked from a library; set it up in Blender.")
            res = tuple(m.get("resolution") or resolution)
            try:
                plan = cm.plan_camera(mark, m["characters"], current=current, resolution=res)
            except ValueError as err:
                raise BlenderError(str(err)) from None
            size = (960, round(960 * res[1] / res[0]))
            reporter.heartbeat("Rendering the before frame", progress=0.35)
            before = ws.preview("before", view="camera" if current else "three_quarter", size=size, frame=m.get("frame"))
            pj = Path(td) / "plan.json"
            pj.write_text(json.dumps(plan))
            reporter.heartbeat("Placing the camera", progress=0.6)
            out = run(ws.blend, SCRIPTS / "shot_camera.py", "place", str(pj))
            line = next((l for l in out.splitlines() if l.startswith("DOLLY_CAMERA ")), None)
            if not line:
                raise BlenderError(out[-3000:])
            rep = json.loads(line.split(" ", 1)[1])
            reporter.heartbeat("Looking for anything between the lens and the faces", progress=0.7)
            subj = Path(td) / "subjects.json"
            subj.write_text(json.dumps(plan["subjects"]))
            sl = Path(td) / "sightlines.json"
            try:
                run(ws.blend, SCRIPTS / "shot_camera.py", "sightlines", str(sl), str(geo), str(subj), str(m.get("frame") or 0))
                sightlines = json.loads(sl.read_text())
            except (BlenderError, OSError, ValueError):     # report only: a failed check never loses the proposal
                sightlines = None
            blocked = cm.blockers(sightlines) if sightlines else []
            reporter.heartbeat("Rendering the after frame", progress=0.8)
            after = ws.preview("after", view="camera", size=size, frame=m.get("frame"))
            new, _ = store.put_file(ws.blend)
            words = f"“{mark['words']}”" if mark.get("words") else "the script says nothing about the framing"
            summary = f"Camera from the script ({words}): {plan['reading']}, {plan['lens']:g} mm at {plan['distance_m']:.1f} m."
            steps = [f"{'added' if rep['created'] else 'moved'} {rep['camera']}: lens {plan['lens']:g} mm, "
                     f"at ({', '.join(f'{x:.2f}' for x in plan['location'])}), aimed at ({', '.join(f'{x:.2f}' for x in plan['aim'])})",
                     *plan["notes"], *[f"guess: {g}" for g in plan["guesses"]],
                     *[f"in the way: {b} (the camera wasn't moved for it)" for b in blocked],
                     *(["nothing between the lens and " + " and ".join(plan["subjects"])] if sightlines is not None and not blocked else [])]
            item = {"path": target, "old": inputs[target], "new": new, "summary": summary, "steps": steps,
                    "preview_before": store.put_file(before)[0], "preview_after": store.put_file(after)[0],
                    "checks": {"sightlines": {"blocked": blocked, "hits": sightlines}} if sightlines is not None else {}}
            reporter.emit("proposal", items=[item], summary=summary, message="Ready for review")
            return {"summary": summary, "plan": plan, "camera": rep["camera"], "created": rep["created"], "before": rep["before"]}
        finally:
            ws.cleanup()
