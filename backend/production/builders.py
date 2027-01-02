"""Spawn arguments for agent and preview jobs (see jobs.services.BUILDERS)."""
import json

from dolly_core.config import store_from_env
from projects.revisions import files_at
from .services import catalog, inputs_for, style_guide


def _resolve(project, target):
    if target.startswith("style/base/"):                     # a base model: previewed like a character
        files = files_at(project)
        path = target + ".blend"
        if path not in files:
            raise ValueError(f"No base model {target}")
        entry = {"blend": path, "blend_hash": files[path], "spec": {}}
        return "character", target.rsplit("/", 1)[1], store_from_env(), files, entry
    area, _, slug = target.partition("/")
    kind = {"characters": "character", "settings": "setting"}.get(area)
    if not kind or not slug:
        raise ValueError(f"target must be characters/<slug> or settings/<slug>, not {target!r}")
    store = store_from_env()
    files = files_at(project)
    entry = next((e for e in catalog(project, kind, store, files) if e["slug"] == slug), None)
    if not entry or not entry["blend"]:
        raise ValueError(f"{target} has no .blend file yet")
    return kind, slug, store, files, entry


REBASE = """Rebase this character onto the new version of its base model. The base it was made from has changed:
the new base is {base} (in this job's files). Bring the base model's changes (body, rig, shared materials, fixes) into
this character, and keep everything that makes this character theirs (costume, hair, colours, props and any other
change made to the character since it was created). Don't change or decide anything about the look beyond carrying
over the base's own changes. Summarise exactly what you carried over and anything you couldn't."""


def agent(project, target, params):
    kind, slug, store, files, entry = _resolve(project, target)
    params["base_revision"] = project.head_revision
    if params.get("rebase_to"):
        params["instructions"] = REBASE.format(base=entry["spec"]["base"]["path"])
    inputs = ({p: h for p, h in files.items() if p.startswith("style/")} if target.startswith("style/base/")
              else inputs_for(files, kind, slug))
    if params.get("review"):                                    # fixes the filmmaker chose from a realism review
        kind = "character_fix"
    return {"kind": kind, "target": entry["blend"], "inputs": inputs, "spec": entry["spec"],
            "instructions": params.get("instructions", ""), "style_guide": style_guide(files, store),
            "provider": params.get("provider") or {"kind": "claude_code"}, "control": params.get("control") or "scripts"}


def preview(project, target, params):
    """A preview of the current version, or of an earlier one (params["version"]: a hash this file once had)."""
    from projects.models import RevisionFile
    kind, slug, store, files, entry = _resolve(project, target)
    inputs = ({p: h for p, h in files.items() if p.startswith("style/")} if target.startswith("style/base/")
              else inputs_for(files, kind, slug))
    version = params.get("version")
    if version:
        if not RevisionFile.objects.filter(revision__project=project, path=entry["blend"], sha256=version).exists():
            raise ValueError("That isn't a version of this file.")
        inputs = dict(inputs, **{entry["blend"]: version})
    params["source"] = version or entry["blend_hash"]
    return {"target": entry["blend"], "inputs": inputs, "kind": kind}


def shot_voices(project, files: dict, slug: str, inputs: dict) -> dict:
    """Each character's dialogue in the shot, for the motion check's mouth against the voice: {CHAR collection:
    [{"audio": path, "start_frame": n}]}, from the shot's performance.json: the audio takes whose last lip sync was
    approved (so it's in the file), each at the frame it was applied at. Only takes whose audio the job has."""
    from changes.models import ChangesetItem
    from .performance import spec_path
    h = files.get(spec_path(slug))
    if not h:
        return {}
    try:
        items = json.loads(store_from_env().get_bytes(h)).get("items") or []
    except Exception:                              # unreadable: measure without voices rather than fail the job
        return {}
    last = {i["id"]: (i.get("applied") or [None])[-1] for i in items if i.get("kind") == "audio"}
    jobs = [a["job"] for a in last.values() if a and a.get("job")]
    approved = set(ChangesetItem.objects.filter(changeset__job_id__in=jobs, state=ChangesetItem.State.APPROVED)
                   .values_list("changeset__job_id", flat=True)) if jobs else set()
    out: dict = {}
    for i in items:
        a, src = last.get(i["id"]), (i.get("files") or {}).get("source")
        if a and a.get("job") in approved and src in inputs and i.get("character"):
            out.setdefault(i["character"], []).append({"audio": src, "start_frame": int(a.get("start_frame") or 1)})
    return out


def scene(project, target, params):
    from .services import catalog, scene_inputs, scene_source
    area, _, slug = target.partition("/")
    if area != "scenes" or not slug:
        raise ValueError(f"target must be scenes/<slug>, not {target!r}")
    files = files_at(project)
    entry = next((e for e in catalog(project, "scene", None, files) if e["slug"] == slug), None)
    if not entry or not entry["blend"]:
        raise ValueError(f"{target} has no .blend file")
    inputs = scene_inputs(files, slug)
    params["source"] = scene_source(inputs)
    out = {"target": entry["blend"], "inputs": inputs, "source": params["source"]}
    voices = shot_voices(project, files, slug, inputs)
    if voices:                                     # only when there are any, so a worker without them still runs
        out["voices"] = voices
    return out


def _scene_base(project, target, params):
    """Inputs for a job on scenes/<slug>, plus the Scene sheet the edits were made against (its blob hash)."""
    from .models import DerivedFile
    from .services import catalog, scene_inputs, scene_source
    area, _, slug = target.partition("/")
    files = files_at(project)
    entry = next((e for e in catalog(project, "scene", None, files) if e["slug"] == slug), None) if area == "scenes" else None
    if not entry or not entry["blend"]:
        raise ValueError(f"{target} has no .blend file")
    inputs = scene_inputs(files, slug)
    src = scene_source(inputs)
    sheet = DerivedFile.objects.filter(project=project, source_hash=src, kind="sheet").first()
    if params.get("source") and params["source"] != src:
        raise ValueError("The scene changed since you opened it (another edit or a save from Blender). Reload it and redo the edits.")
    if sheet is None:
        raise ValueError("The scene isn't prepared yet; open it again in a minute.")
    return entry, inputs, sheet.blob


def apply_edits(project, target, params):
    edits = params.get("edits")
    if not isinstance(edits, list) or not edits:
        raise ValueError("No edits to apply.")
    entry, inputs, sheet = _scene_base(project, target, params)
    out = {"target": entry["blend"], "inputs": inputs, "edits": edits, "base_sheet": sheet}
    voices = shot_voices(project, files_at(project), target.partition("/")[2], inputs)
    if voices:                                     # the re-prepared sheet judges the mouths too
        out["voices"] = voices
    return out


def look(project, target, params):
    entry, inputs, sheet = _scene_base(project, target, params)
    if not params.get("camera"):
        raise ValueError("Choose a camera.")
    return {"target": entry["blend"], "inputs": inputs, "edits": params.get("edits") or [], "base_sheet": sheet,
            "camera": params["camera"], "frame": int(params.get("frame", 1))}


def shot_breakdown(project, target, params):
    """script/<scene dolly_id> -> the scene's lines and cast, for Claude to propose a shot list."""
    from .shots import cast_of, elements_of, script_scene
    area, _, sid = target.partition("/")
    sc = script_scene(project, sid) if area == "script" else None
    if sc is None:
        raise ValueError("That script scene isn't in the current screenplay import.")
    els = elements_of(sc)
    if not els:
        raise ValueError("That scene has no lines.")
    return {"heading": sc.heading, "elements": els, "cast": cast_of(els)}


def shot_file(project, target, params):
    """agent.shot: build scenes/<slug>/<slug>.blend from the shot's set and characters (all must exist)."""
    from .models import Shot
    from .services import scene_inputs
    from .shots import elements_of, file_of, needs, script_scene
    from projects import settings as ps
    shot = Shot.objects.filter(project=project, pk=params.get("shot")).first()
    if shot is None or target != f"scenes/{shot.slug}":
        raise ValueError("Unknown shot.")
    files = files_at(project)
    if file_of(shot.slug) in files:
        raise ValueError(f"{shot.slug} already has a file.")
    sc = script_scene(project, shot.scene_id)
    if sc is None:
        raise ValueError("The shot's script scene isn't in the current screenplay import.")
    n = needs(project, sc, shot, files)
    if not n["ok"]:
        raise ValueError("Can't create this shot yet: " + "; ".join(n["problems"]) + ".")
    els = elements_of(sc)
    params["base_revision"] = project.head_revision
    plan = {"shot": shot.slug, "title": shot.title, "size": shot.size, "description": shot.description,
            "scene_heading": sc.heading, "frames": shot.frames, "fps": ps.get(project, "fps"), "resolution": ps.get(project, "resolution"),
            "lines": els[shot.start:shot.end + 1],
            "set": {"name": n["set"]["slug"], "file": n["set"]["blend"]},
            "characters": [{"name": c["name"], "file": c["blend"], "collection": c["spec"].get("collection")}
                           for c in n["characters"]]}
    return {"kind": "shot", "target": file_of(shot.slug), "inputs": scene_inputs(files, shot.slug), "spec": plan,
            "instructions": params.get("instructions") or "", "style_guide": style_guide(files, store_from_env()),
            "provider": params.get("provider") or {"kind": "claude_code"}, "control": "scripts"}


def from_base(project, target, params):
    """character.from_base: characters/<slug> from style/base/<base>.blend (it must not have a .blend yet)."""
    area, _, slug = target.partition("/")
    files = files_at(project)
    base = f"style/base/{params.get('base', '')}.blend"
    if area != "characters" or not slug:
        raise ValueError("target must be characters/<slug>")
    if base not in files:
        raise ValueError("Choose one of the style's base models.")
    path = f"characters/{slug}/{slug}.blend"
    if path in files:
        raise ValueError(f"{slug} already has a .blend file.")
    name = params.get("name") or slug.replace("_", " ").title()
    name = name.title() if name.isupper() else name           # from a script cue (FEMALE FIGURE -> Female Figure)
    params["name"] = name
    return {"base": base, "inputs": {base: files[base]}, "target": path, "name": name}


def _perf_item(project, params):
    from .performance import item, read
    d = read(project, params["shot"])
    it = item(d, params["item"])
    if it is None:
        raise ValueError("That performance item is gone.")
    return d, it


def perf_transcribe(project, target, params):
    from .performance import shot_dialogue
    _, it = _perf_item(project, params)
    files = files_at(project)
    src = it["files"]["source"]
    return {"audio": src, "inputs": {src: files[src]}, "lines": shot_dialogue(project, params["shot"])}


def perf_prepare(project, target, params):
    _, it = _perf_item(project, params)
    files = files_at(project)
    v = it["files"]["video"]
    return {"video": v, "inputs": {v: files[v]}, "audio": it["kind"] == "face"}


def perf_capture(project, target, params):
    _, it = _perf_item(project, params)
    files = files_at(project)
    v = it["files"]["video"]
    return {"video": v, "inputs": {v: files[v]}}


def _shot_fps(project, shot, files):
    """(the shot file's catalog entry, its inputs, its frame rate from the Scene sheet, else 24)."""
    import json as _json
    from .models import DerivedFile
    from .services import catalog, scene_inputs, scene_source
    entry = next((e for e in catalog(project, "scene", None, files) if e["slug"] == shot), None)
    if not entry or not entry["blend"]:
        raise ValueError(f"{shot} has no shot file yet.")
    inputs = scene_inputs(files, shot)
    sheet = DerivedFile.objects.filter(project=project, source_hash=scene_source(inputs), kind="sheet").first()
    fps = _json.loads(store_from_env().get_bytes(sheet.blob)).get("fps", 24) if sheet else 24
    return entry, inputs, fps


def perf_retarget(project, target, params):
    """Make keyframes: a body reference's capture -> per-frame values for the rig's controls (dolly_core.retarget), at
    the shot's frame rate, tuned by params.options (trim, smoothing, foot_lock, hands_off_body, toes_clear). The rig skeleton
    travels with the job (workers ship code only), and the shot file with what it links, so the worker can measure the
    character's body from its mesh."""
    from dolly_core.retarget import rig_skeleton
    _, it = _perf_item(project, params)
    if it["kind"] != "reference" or not it["files"].get("capture"):
        raise ValueError("Only a body reference with a capture can be made into keyframes (the capture runs on upload).")
    files = files_at(project)
    cap = it["files"]["capture"]
    if cap not in files:
        raise ValueError("The capture file is missing; upload the video again.")
    trim, n = (params.get("options") or {}).get("trim"), (it.get("info") or {}).get("capture_frames")
    if trim and n and trim[1] > n:
        raise ValueError(f"Trim: the capture has {n} frames, so the last can be at most {n}.")
    entry, inputs, fps = _shot_fps(project, params["shot"], files)
    return {"capture": cap, "inputs": dict(inputs, **{cap: files[cap]}), "fps": fps, "rig": rig_skeleton(),
            "options": params.get("options"), "blend": entry["blend"], "character": it.get("character") or ""}


def shot_camera(project, target, params):
    """A camera set-up from the script's shot mark (dolly_core.camera) onto the shot file's camera, as a change."""
    from .models import Shot
    from .shots import camera_mark, elements_of, script_scene
    from projects import settings as ps
    slug = params["shot"]
    shot = Shot.objects.filter(project=project, slug=slug).first()
    if shot is None:
        raise ValueError(f"No shot {slug} in the shot lists.")
    sc = script_scene(project, shot.scene_id)
    if sc is None:
        raise ValueError("The shot's script scene isn't in the current script.")
    mark = camera_mark(shot, elements_of(sc))
    if mark["unframed"]:
        raise ValueError(f"Dolly doesn't frame this one from the words: {mark['unframed']}. Set it up in Blender.")
    files = files_at(project)
    entry, inputs, _ = _shot_fps(project, slug, files)
    params["base_revision"] = project.head_revision
    params["mark"] = mark
    return {"target": entry["blend"], "inputs": inputs, "resolution": list(ps.get(project, "resolution")),
            "mark": {k: mark[k] for k in ("words", "size", "angle", "subjects", "guesses", "said")}}


def perf_eyes(project, target, params):
    """perf.eyes: blinks and eye movement for a character in a shot (params: shot, character, character_name)."""
    files = files_at(project)
    entry, inputs, _ = _shot_fps(project, params["shot"], files)
    params["base_revision"] = project.head_revision
    return {"target": entry["blend"], "inputs": inputs, "character": params["character"],
            "character_name": params.get("character_name", "")}


def perf_apply(project, target, params):
    """Lip sync (an audio item with a transcript), a face take, or a body reference's keyframes onto its character."""
    _, it = _perf_item(project, params)
    shot = params["shot"]
    files = files_at(project)
    entry, inputs, fps = _shot_fps(project, shot, files)
    params["base_revision"] = project.head_revision
    kw = {"target": entry["blend"], "character": it["character"], "character_name": it["character_name"],
          "start_frame": int(params.get("start_frame") or it.get("start_frame") or 1), "fps": fps, "label": it["name"]}
    if it["kind"] == "audio":
        if not (it.get("transcript") or {}).get("words"):
            raise ValueError("Transcribe the audio first (it runs when you upload it).")
        audio = it["files"]["source"]
        kw.update(kind="lipsync", words=it["transcript"]["words"], audio=audio if params.get("include_audio", True) else None)
        need = [audio]
    elif it["kind"] == "face":
        csv = it["files"]["csv"]
        audio = it["files"].get("audio") if params.get("include_audio", True) else None
        kw.update(kind="face", csv=csv, audio=audio, take_fps=float(it.get("info", {}).get("take_fps", 60)),
                  head=bool(params.get("head", True)), gains=params.get("gains") or None)
        need = [csv] + ([audio] if audio else [])
    elif it["kind"] == "reference":
        keys = it["files"].get("keys")
        if not keys or keys not in files:
            raise ValueError("Make keyframes from the capture first.")
        kw.update(kind="body", plan=keys)
        need = [keys]
    else:
        raise ValueError("Only dialogue audio, face takes and body keyframes can be applied to a shot.")
    kw["inputs"] = dict(inputs, **{p: files[p] for p in need})
    params["applied_start"] = kw["start_frame"]                 # for the timeline when the job finishes (performance.on_done)
    return kw


def render_shot(project, target, params):
    """render.shot on scenes/<shot>: the whole frame range of the shot file (or params first/last)."""
    import json as _json
    from .models import DerivedFile, Render
    from .services import catalog, scene_inputs, scene_source
    shot = target.split("/", 1)[1]
    files = files_at(project)
    entry = next((e for e in catalog(project, "scene", None, files) if e["slug"] == shot), None)
    if not entry or not entry["blend"]:
        raise ValueError(f"{shot} has no shot file yet.")
    quality = params.get("quality", "preview")
    if quality not in ("preview", "final"):
        raise ValueError("quality is preview or final")
    inputs = scene_inputs(files, shot)
    src = scene_source(inputs)
    sheet = DerivedFile.objects.filter(project=project, source_hash=src, kind="sheet").first()
    if sheet is None:
        raise ValueError(f"{shot} isn't prepared yet; open it and try again in a couple of minutes.")
    sh = _json.loads(store_from_env().get_bytes(sheet.blob))
    first, last = int(params.get("first") or sh["frame_range"][0]), int(params.get("last") or sh["frame_range"][1])
    if last < first:
        raise ValueError("The shot's frame range is empty.")
    on_twos = params.get("on_twos")
    if on_twos is None:                           # not chosen on Render: Style's setting decides
        from .style import read
        on_twos = read(project, store_from_env(), files)["style"]["settings"]["animate_on_twos"]
    if not isinstance(on_twos, bool):
        raise ValueError("on_twos is true or false")
    params.update(shot=shot, quality=quality, source=src, first=first, last=last, fps=sh.get("fps", 24), on_twos=on_twos)
    out = {"target": entry["blend"], "inputs": inputs, "first": first, "last": last, "fps": sh.get("fps", 24), "quality": quality}
    if on_twos:          # only sent when on, so a worker deployed before the flag existed still renders everything else
        out["on_twos"] = True
    return out


def review_render(project, target, params):
    from .review import blend_of, inputs_for_target
    files = files_at(project)
    path = blend_of(target)
    if path not in files:
        raise ValueError(f"{target} has no .blend file yet.")
    inputs = inputs_for_target(files, target)
    params["blend_hash"] = files[path]
    if params.get("item"):                       # the proposed version of a change item, before it's approved
        from changes.models import ChangesetItem
        item = ChangesetItem.objects.get(pk=params["item"], changeset__project=project)
        if item.path != path:
            raise ValueError(f"{item.path} isn't {target}'s file.")
        params["blend_hash"] = inputs[path] = item.new_hash
    return {"target": path, "inputs": inputs, "turntable_frames": int(params.get("turntable_frames", 72)),
            "walk_frames": int(params.get("walk_frames", 120))}


def review_ai(project, target, params):
    return {"images": params["images"], "refs": params.get("refs", []), "name": params["name"], "notes": params.get("notes", ""),
            "motion": params.get("motion") or {}, "frames": params.get("frames") or {}}


def change_motion(project, target, params):
    """Before/after videos of a changeset item: the file at both hashes, with the libraries it links."""
    from changes.models import ChangesetItem
    from dolly_core.scenes import scene_inputs
    item = ChangesetItem.objects.get(pk=params["item"], changeset__project=project)
    files, path = files_at(project), item.path
    area, _, rest = path.partition("/")
    slug = rest.split("/", 1)[0]
    if area == "style":
        inputs = {p: h for p, h in files.items() if p.startswith("style/")}
    elif area in ("characters", "settings"):
        inputs = inputs_for(files, {"characters": "character", "settings": "setting"}[area], slug)
    elif area == "scenes":
        inputs = scene_inputs(files, slug)
    else:
        raise ValueError(f"no motion preview for {path}")
    inputs = dict(inputs, **{path: item.old_hash or item.new_hash})
    out = {"target": path, "inputs": inputs, "old": item.old_hash, "new": item.new_hash}
    tests = {k: t["action"] for k, t in ((item.checks or {}).get("motion_tests") or {}).items() if t.get("action")}
    if tests:                                    # a motion-tests proposal: each test is filmed too
        out["tests"] = tests
    return out


def motion_tests(project, target, params):
    """character.motion_tests: a turn in place and a talk proposed on a base model (style/base/<type>) or a character
    (characters/<slug>), next to its walk."""
    from .review import blend_of, inputs_for_target
    files = files_at(project)
    path = blend_of(target)
    if path not in files:
        raise ValueError(f"{target} has no .blend file yet.")
    return {"target": path, "inputs": inputs_for_target(files, target)}


def contact_ease(project, target, params):
    """character.contact_ease: the walk's knees eased through each heel strike, proposed on a base model or a
    character (the same inputs as its motion tests)."""
    return motion_tests(project, target, params)


def character_rounds(project, target, params):
    """character.rounds: fix rounds on a base model or a character, from a finished review of its current version.
    params: review (its id), focus (aspects; empty = all), rounds (default 3), cap {gpu_minutes, usage_usd}."""
    from dolly_core.rounds import ASPECTS, in_focus, normalise_cap
    from .models import Review
    from .review import blend_of, inputs_for_target, kind_label, name_of, refs_for
    r = Review.objects.filter(project=project, pk=params.get("review"), target=target).select_related("item").first()
    if r is None or not (r.ai or {}).get("verdict"):
        raise ValueError("Start the rounds from a finished review of this file.")
    files = files_at(project)
    path = blend_of(target)
    old = None
    if r.item is not None and r.item.state == "pending" and r.item.old_hash == files.get(path):
        old = files[path]          # continuing from another run's round: its proposals still replace the project's file
    elif files.get(path) != r.blend_hash:
        raise ValueError("The file changed since this review; review the current version first.")
    control = params.get("control") or "scripts"
    if control not in ("scripts", "computer_use"):
        raise ValueError("control is scripts or computer_use")
    focus = [a for a in (params.get("focus") or []) if a in ASPECTS]
    if not in_focus(r.ai, focus):
        raise ValueError("That review has no issues in the chosen focus.")
    cap = normalise_cap(params.get("cap"), params.get("rounds") or 3)
    _, _, store, _, entry = _resolve(project, target)
    params.update(focus=focus, cap=cap, rounds=cap["rounds"], base_revision=project.head_revision, blend_hash=r.blend_hash,
                  control=control)
    inputs = dict(inputs_for_target(files, target), **{path: r.blend_hash})
    return {"target": path, "inputs": inputs, "start_review": {"id": r.id, "ai": r.ai}, "control": control, "old": old,
            "focus": focus, "cap": cap, "kind_label": kind_label(target), "spec": entry["spec"],
            "style_guide": style_guide(files, store), "provider": params.get("provider") or {"kind": "claude_code"},
            "refs": refs_for(files, target), "name": name_of(target)}
