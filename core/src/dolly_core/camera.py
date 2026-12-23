"""A camera set-up from the script's own shot marks (VISION.md: propose → approve; DOLLY.md section 3: the framing is
the writer's, Dolly only translates it). Deterministic: no model.

    mark = read_mark("MEDIUM WIDE, LOW: Past a table…", cast=["Viktor", "Mira"])
    plan = plan_camera(mark, subjects, current=camera_or_None, resolution=(1920, 804))

``read_mark`` reads the writer's words for the cut: the size (WIDE, FULL, MEDIUM WIDE, MEDIUM, MEDIUM CLOSE, CLOSE,
EXTREME CLOSE, TWO SHOT, OVER THE SHOULDER), the angle (LOW, HIGH, else eye level) and who it's on ("ON VIKTOR",
"CLOSE ON VIKTOR", "VIKTOR AND MIRA"). What the words don't say is filled with a neutral, conventional guess, and
each guess is listed: a medium, at eye level, on everyone in the shot.

``plan_camera`` frames the subjects that way. Subjects are measured in the shot file (blender/shot_camera.py):
feet and head-top heights, eye point, centre, facing and shoulders, in world space (Z up), and standing height
(stature, from the rig's rest pose), so a seated figure's "from the waist" is still its waist. Conventions (not the
script's; listed in the plan's notes): a lens per size, headroom per size, and where the camera stands: on the side
the shot's own camera already looks from (so coverage keeps its side of the line), else in front of the subject.
LOW looks up at 20°, HIGH down at 25°, eye level from the subject's eyes. Inserts and POVs aren't framed: those need
an object or a point of view that the words alone don't place.
"""
from __future__ import annotations

import math
import re

import numpy as np

# size -> (frame height as a share of the subject's height, headroom above the head as a share of it, lens mm)
FRAMING = {
    "wide": (2.6, None, 24.0),            # the whole figure small in its surroundings (centred on the body)
    "full": (1.25, 0.08, 32.0),           # head to toe
    "medium wide": (0.78, 0.06, 35.0),    # from the knees
    "medium": (0.54, 0.05, 40.0),         # from the waist
    "medium close": (0.37, 0.04, 50.0),   # from the chest
    "close": (0.25, 0.035, 65.0),         # head and shoulders
    "extreme close": (0.11, None, 85.0),  # the face (centred on the eyes)
}
SIZE_WORDS = [  # first match wins, so longer phrases come first
    (r"\bEXTREME CLOSE|\bECU\b|\bXCU\b", "extreme close"), (r"\bMEDIUM CLOSE|\bMCU\b", "medium close"),
    (r"\bCLOSE\b|\bCLOSE-UP\b|\bCU\b", "close"), (r"\bMEDIUM WIDE|\bMEDIUM LONG|\bMWS\b|\bCOWBOY\b", "medium wide"),
    (r"\bMEDIUM FULL\b", "medium wide"), (r"\bOVER THE SHOULDER|\bOVER[- ]SHOULDER|\bOTS\b", "over the shoulder"),
    (r"\bTWO[- ]SHOT\b|\b2[- ]SHOT\b", "two shot"), (r"\bFULL\b", "full"),
    (r"\bWIDE\b|\bLONG SHOT\b|\bESTABLISHING\b|\bWS\b", "wide"), (r"\bMEDIUM\b|\bMS\b|\bMID\b", "medium"),
    (r"\bINSERT\b", "insert"), (r"\bPOV\b", "pov"),
]
ANGLE_WORDS = [(r"\bLOW\b|\bLOW[- ]ANGLE\b|\bWORM", "low"), (r"\bHIGH\b|\bHIGH[- ]ANGLE\b|\bOVERHEAD\b|\bBIRD", "high"),
               (r"\bEYE[- ]LEVEL\b", "eye")]
PITCH = {"eye": None, "low": -20.0, "high": 25.0}          # degrees the camera looks down (+) or up (-)
UNFRAMED = {"insert": "an insert frames an object, which the words don't place",
            "pov": "a POV is a character's eyes looking at something the words don't place"}
MARK_RE = re.compile(r"^([A-Z0-9][A-Z0-9 ,'’./-]{2,60}):")


def mark_words(text: str) -> str:
    """The camera direction of a cut line: before the colon of an action line ("MEDIUM WIDE, LOW: Past…"), or the
    whole shot line ("CLOSE ON VIKTOR")."""
    t = (text or "").strip()
    m = MARK_RE.match(t)
    return (m.group(1) if m else t).strip()


def read_mark(text: str, cast: list[str] | tuple = ()) -> dict:
    """The writer's words -> {words, size, angle, subjects, guesses, said} (see the module docstring)."""
    words = mark_words(text)
    up = words.upper()
    size = next((s for rx, s in SIZE_WORDS if re.search(rx, up)), None)
    angle = next((a for rx, a in ANGLE_WORDS if re.search(rx, up)), None)
    named = [c for c in cast if re.search(r"\b" + re.escape(c.upper()) + r"\b", up)]
    guesses = []
    if size is None:
        size = "medium"
        guesses.append("the script doesn't say how close: a medium (from the waist)")
    if angle is None:
        angle = "eye"
        guesses.append("the script doesn't say the angle: eye level")
    subjects = named or list(cast)
    if not named:
        guesses.append("the script doesn't say who it's on: " + (", ".join(cast) if cast else "whoever is in the shot"))
    return {"words": words, "size": size, "angle": angle, "subjects": subjects, "guesses": guesses,
            "said": {"size": not any(g.startswith("the script doesn't say how") for g in guesses),
                     "angle": not any("angle" in g for g in guesses), "subjects": bool(named)}}


def describe(mark: dict) -> str:
    """"medium wide · low angle · on Viktor" for buttons and change cards."""
    ang = {"eye": "eye level", "low": "low angle", "high": "high angle"}[mark["angle"]]
    on = f" · on {' and '.join(mark['subjects'])}" if mark["subjects"] else ""
    return f"{mark['size']} · {ang}{on}"


# ---------- placement ----------
def _unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else v


def look_at_euler(location, target) -> list[float]:
    """Blender XYZ Euler for a camera at ``location`` looking at ``target`` with world Z up (a camera looks down its
    -Z, with +Y up)."""
    f = _unit(np.asarray(target, float) - np.asarray(location, float))
    right = np.cross(f, [0.0, 0.0, 1.0])
    if np.linalg.norm(right) < 1e-6:                      # straight up or down
        right = np.array([1.0, 0.0, 0.0])
    right = _unit(right)
    up = np.cross(right, f)
    m = np.column_stack([right, up, -f])                  # camera X, Y, Z axes in world space
    # XYZ Euler (Blender's default): R = Rz @ Ry @ Rx
    sy = -m[2, 0]
    y = math.asin(max(-1.0, min(1.0, sy)))
    if abs(sy) < 0.99999:
        x = math.atan2(m[2, 1], m[2, 2])
        z = math.atan2(m[1, 0], m[0, 0])
    else:
        x, z = math.atan2(-m[1, 2], m[1, 1]), 0.0
    return [x, y, z]


def euler_matrix(e) -> np.ndarray:
    x, y, z = e
    rx = np.array([[1, 0, 0], [0, math.cos(x), -math.sin(x)], [0, math.sin(x), math.cos(x)]])
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rz = np.array([[math.cos(z), -math.sin(z), 0], [math.sin(z), math.cos(z), 0], [0, 0, 1]])
    return rz @ ry @ rx


def project(point, cam: dict, resolution) -> tuple[float, float]:
    """Where a world point lands in the frame: (x, y) from -1 to 1 (left to right, bottom to top), horizontal sensor
    fit, as Blender does with the sensor width for a wide frame."""
    w, h = resolution
    m = euler_matrix(cam["rotation_euler"])
    p = m.T @ (np.asarray(point, float) - np.asarray(cam["location"], float))
    if p[2] >= 0:
        return (math.inf, math.inf)                       # behind the camera
    half_w = cam["sensor_width"] / 2 / cam["lens"]
    half_h = half_w * h / w
    return (float(p[0] / -p[2] / half_w), float(p[1] / -p[2] / half_h))


def plan_camera(mark: dict, subjects: list[dict], current: dict | None = None, resolution=(1920, 804),
                sensor_width: float = 36.0) -> dict:
    """mark (read_mark) + the measured subjects -> {location, rotation_euler, lens, sensor_width, aim, distance_m,
    notes, guesses} (raises ValueError when it can't be framed)."""
    size = mark["size"]
    if size in UNFRAMED:
        raise ValueError(f"Dolly doesn't frame this one from the words: {UNFRAMED[size]}. Set it up in Blender.")
    by = {s["name"].upper(): s for s in subjects}
    picked = [by[n.upper()] for n in mark["subjects"] if n.upper() in by]
    missing = [n for n in mark["subjects"] if n.upper() not in by]
    guesses, notes = list(mark.get("guesses", [])), []
    if missing:
        notes.append(f"not in the shot file, so not framed: {', '.join(missing)}")
    if not picked:
        if not subjects:
            raise ValueError("There's no character in the shot file to frame.")
        picked = list(subjects)
        guesses.append("framing everyone in the shot file")
    aspect = resolution[0] / resolution[1]
    fg = None
    if size == "over the shoulder":
        others = [s for s in subjects if s not in picked]
        if not others:
            raise ValueError("An over-the-shoulder needs someone in the foreground: only "
                             + ", ".join(s["name"] for s in picked) + " is in the shot file.")
        fg = others[0] if len(picked) == 1 else picked[1]
        picked = picked[:1]
        if len(others) > 1:
            guesses.append(f"over {fg['name']}'s shoulder (the script doesn't say whose)")
    if size == "two shot" and len(picked) < 2 and len(subjects) >= 2:
        picked = picked + [s for s in subjects if s not in picked][:2 - len(picked)]
    frame_key = {"two shot": "medium", "over the shoulder": "medium close"}.get(size, size)
    share, headroom, lens = FRAMING[frame_key]
    notes.append(f"lens {lens:g} mm: Dolly's convention for a {frame_key}")
    # sizes are shares of a standing figure: a seated or crouching subject is framed by its standing height
    # (stature, from the rig's rest pose) so "from the waist" still means the waist; positions are where it is now
    h = float(np.mean([s.get("stature") or (s["head_top"] - s["feet"]) for s in picked]))
    feet = min(s["feet"] for s in picked)
    top = max(s["head_top"] for s in picked)
    eyes = np.mean([s["eyes"] for s in picked], axis=0)
    body = np.mean([[*s["centre"][:2]] for s in picked], axis=0)
    # across, aim at the head for a medium and closer (a figure leaning forward stays centred), between the head and
    # the body for wider sizes
    toward_head = 1.0 if frame_key in ("medium", "medium close", "close", "extreme close") else 0.5
    centre = body + toward_head * (np.mean([s["eyes"][:2] for s in picked], axis=0) - body)

    # which side the camera stands: the shot camera's side of the subject, else in front of them
    if fg is not None:
        back = _unit(np.r_[np.asarray(fg["centre"][:2]) - centre, 0])
    elif current is not None and np.linalg.norm(np.asarray(current["location"][:2]) - centre) > 1e-3:
        back = _unit(np.r_[np.asarray(current["location"][:2]) - centre, 0])
        notes.append("from the side the shot's camera already looks from")
    else:
        back = _unit(np.r_[np.mean([s["facing"][:2] for s in picked], axis=0), 0])
        notes.append("from in front of " + " and ".join(s["name"] for s in picked))
        if np.linalg.norm(back) < 1e-6:
            back = np.array([0.0, -1.0, 0.0])

    # how much of the frame: its height from the size, widened until everyone fits across with room at the sides
    frame_h = share * h
    if frame_key == "full":                                  # head to toe as the subject is now (seated or standing)
        frame_h = share * (top - feet)
    across = np.cross([0.0, 0.0, 1.0], back)
    span = 0.0
    if len(picked) > 1:
        offs = [float(np.dot(np.r_[np.asarray(s["centre"][:2]) - centre, 0], across)) for s in picked]
        span = max(offs) - min(offs)
    need_w = span + (0.5 * h if len(picked) > 1 else 0.0)
    frame_h = max(frame_h, need_w / aspect)
    if headroom is None:
        aim_z = feet + 0.55 * (top - feet) if frame_key == "wide" else float(eyes[2])
    else:
        aim_z = top + headroom * (top - feet if frame_key == "full" else h) - frame_h / 2
    aim = np.r_[centre, aim_z]

    half_h = sensor_width / 2 / lens / aspect               # tan(vertical fov / 2)
    dist = (frame_h / 2) / half_h
    pitch = PITCH[mark["angle"]]
    if pitch is None:                                        # eye level: the camera at the subjects' eyes
        dz = float(eyes[2]) - aim_z
        horiz = math.sqrt(max(dist * dist - dz * dz, (0.6 * dist) ** 2))
        loc = aim + back * horiz + np.array([0, 0, dz])
        if fg is None:
            notes.append(f"camera at {', '.join(s['name'] for s in picked)}'s eye height")
    else:
        a = math.radians(pitch)
        loc = aim + back * dist * math.cos(a) + np.array([0, 0, dist * math.sin(a)])
        notes.append(f"looking {'down' if pitch > 0 else 'up'} {abs(pitch):g}° ({mark['angle']} angle)")
    if fg is not None:                                       # behind the foreground shoulder, a little to one side
        side = np.cross([0.0, 0.0, 1.0], back)
        sh = np.asarray(fg.get("shoulders", [fg["eyes"], fg["eyes"]]), float)
        sh_z = float(np.mean(sh[:, 2])) if len(sh) else float(fg["eyes"][2])
        fg_c = np.r_[np.asarray(fg["centre"][:2]), sh_z]
        loc = fg_c + back * 0.6 + side * 0.35 * h / 1.8 + np.array([0, 0, 0.12 * h / 1.8])
        aim = np.r_[centre, float(eyes[2]) - 0.05 * h]
        dist = float(np.linalg.norm(aim - loc))
        notes.append(f"behind {fg['name']}'s shoulder")
    loc[2] = max(loc[2], feet + 0.15)                        # never under the floor
    rot = look_at_euler(loc, aim)
    return {"location": [round(float(x), 4) for x in loc], "rotation_euler": [round(x, 5) for x in rot],
            "lens": lens, "sensor_width": sensor_width, "sensor_fit": "HORIZONTAL",
            "aim": [round(float(x), 4) for x in aim], "distance_m": round(dist, 3), "frame_height_m": round(frame_h, 3),
            "subjects": [s["name"] for s in picked], "foreground": fg["name"] if fg else None,
            "notes": notes, "guesses": guesses, "reading": describe(dict(mark, subjects=[s["name"] for s in picked]))}


_PART_ORDER = ("eyes", "head", "chest", "hips", "knees")


def _thing(blocker: str, collection: str) -> str:
    """A blocking object in plain words: another character by name, else the object's name tidied ("Table_Round.001"
    -> "the table round")."""
    if collection.startswith("CHAR"):
        return collection.split("•")[-1].strip() if "•" in collection else collection.replace("CHAR", "").strip(" _-")
    name = re.sub(r"\.\d{3}$", "", blocker)
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace("_", " ").replace("-", " ")
    name = re.sub(r"\s+", " ", name).strip().lower()
    return f"the {name}" if name else "something"


def blockers(sightlines: dict) -> list[str]:
    """What's between the lens and each subject, in words: ["the table covers Viktor's chest and hips"]. Report only."""
    out = []
    for who, hits in sightlines.items():
        by: dict[tuple, list] = {}
        for h in hits:
            by.setdefault((h["blocker"], h.get("collection", "")), []).append(h["part"])
        for (b, coll), parts in by.items():
            parts = sorted(set(parts), key=_PART_ORDER.index)
            if "eyes" in parts and "head" in parts:
                parts = ["face"] + [p for p in parts if p not in ("eyes", "head")]
            words = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
            out.append(f"{_thing(b, coll)} covers {who}'s {words}")
    return out
