"""Dolly's Blender add-on: a "Dolly" tab in the 3D view's sidebar (N) with Save to Dolly.

The helper starts Blender with this script (``blender file.blend --python dolly_addon.py``), so nothing needs
installing. Save to Dolly saves the file, then the helper uploads it and Dolly records a new revision, if Dolly still
has the version you opened. If it changed meanwhile (an approved change, an Apply, someone else's save), nothing is
overwritten and the panel tells you.
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

import bpy

HELPER = os.environ.get("DOLLY_HELPER_URL", "http://127.0.0.1:7788")
CONFIG = Path(os.environ.get("DOLLY_HELPER_CONFIG", Path.home() / ".config" / "dolly" / "helper.json"))
_status = {"text": "", "error": False, "state": None}


def _call(method, path, body=None):
    key = json.loads(CONFIG.read_text()).get("local_key", "") if CONFIG.exists() else ""
    req = urllib.request.Request(HELPER + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Dolly-Key": key})
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return {"detail": json.loads(e.read() or b"{}").get("detail", f"HTTP {e.code}"), "error": True}
    except urllib.error.URLError:
        return {"detail": "The Dolly helper isn't running (start it with tools/dolly-helper).", "error": True}


def _refresh_state():
    if bpy.data.filepath:
        from urllib.parse import quote
        _status["state"] = _call("GET", "/state?file=" + quote(bpy.data.filepath))


class DOLLY_OT_save(bpy.types.Operator):
    bl_idname = "dolly.save"
    bl_label = "Save to Dolly"
    bl_description = "Save this file and record it in Dolly as a new revision"

    message: bpy.props.StringProperty(name="Note", default="")

    def execute(self, context):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Open this file from Dolly first")
            return {"CANCELLED"}
        bpy.ops.wm.save_mainfile()
        r = _call("POST", "/save", {"file": bpy.data.filepath, "message": self.message})
        if r.get("error"):
            _status.update(text=r["detail"], error=True)
            self.report({"ERROR"}, r["detail"])
            return {"CANCELLED"}
        if r.get("conflict"):
            _status.update(text=r["detail"], error=True)
            self.report({"WARNING"}, r["detail"])
            return {"CANCELLED"}
        text = "No changes to save" if r.get("unchanged") else f"Saved to Dolly as revision {r.get('revision')}"
        _status.update(text=text, error=False)
        self.report({"INFO"}, text)
        _refresh_state()
        return {"FINISHED"}


class DOLLY_OT_refresh(bpy.types.Operator):
    bl_idname = "dolly.refresh"
    bl_label = "Check"
    bl_description = "Check this file's state with the Dolly helper"

    def execute(self, context):
        _refresh_state()
        return {"FINISHED"}


class DOLLY_PT_panel(bpy.types.Panel):
    bl_label = "Dolly"
    bl_idname = "DOLLY_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Dolly"

    def draw(self, context):
        col = self.layout.column()
        st = _status["state"]
        if st and st.get("dolly"):
            col.label(text=f"{st['project']}", icon="FILE_BLEND")
            col.label(text=st["path"])
            col.label(text="Changed since you opened it" if st.get("changed") else "Same as in Dolly",
                      icon="DOT" if st.get("changed") else "CHECKMARK")
        elif st:
            col.label(text="Not opened from Dolly", icon="INFO")
        col.separator()
        col.operator("dolly.save", icon="EXPORT")
        col.operator("dolly.refresh", icon="FILE_REFRESH")
        if _status["text"]:
            box = col.box()
            for line in _wrap(_status["text"], 34):
                box.label(text=line, icon="ERROR" if _status["error"] else "NONE")


def _wrap(text, n):
    out, line = [], ""
    for w in text.split():
        if len(line) + len(w) + 1 > n:
            out.append(line); line = w
        else:
            line = f"{line} {w}".strip()
    return out + ([line] if line else [])


CLASSES = (DOLLY_OT_save, DOLLY_OT_refresh, DOLLY_PT_panel)


def register():
    for c in CLASSES:
        try:
            bpy.utils.register_class(c)
        except ValueError:
            pass                                             # already registered (script run twice)
    bpy.app.timers.register(lambda: (_refresh_state(), None)[1], first_interval=1.0)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)


register()
