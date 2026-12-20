// toEdits: the scene workspace's pending edits -> the ops Apply sends to Blender. Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { clipKey, EMPTY_PENDING, NO_TIMELINE_EDITS, toEdits, type Pending } from "../src/scene/edits.ts";
import type { SceneSheet, SheetCamera } from "../src/scene/types.ts";

const camera = (name: string, move: "static" | "animated" = "static"): SheetCamera => ({
  name, active: true, location: [1, 2, 3], rotation_euler: [1.5, 0, 0.5], rotation_mode: "XYZ", lens: 35, sensor_width: 36,
  sensor_fit: "AUTO", clip: [0.1, 100], dof: { enabled: false, f_stop: 2.8, focus_object: null, focus_bone: null, focus_distance: 10 },
  move, keys: null, lens_keys: null, web_editable: true, edit_in_blender_reasons: [],
});

const sheet: SceneSheet = {
  scene: "sh010", fps: 24, frame_range: [1, 100], resolution: [1920, 804], engine: "BLENDER_EEVEE_NEXT", libraries: [],
  cameras: [camera("Cam"), camera("Dolly", "animated")], shots: [],
  characters: [{ collection: "CHAR • Viktor", name: "Viktor", rig: "rig", source: "override", library: null, mark: [0, 0, 0],
    clips: [{ kind: "nla", name: "sit", track: "body", range: [1, 50] }, { kind: "action", name: "breathe", range: [1, 100] }], face_animation: [] }],
  sound: [], plan: { objects: [] },
};
const cam = (patch: Partial<{ location: number[]; rotation_euler: number[]; lens: number }>, frame: number | null = null) =>
  ({ state: { location: [1, 2, 3], rotation_euler: [1.5, 0, 0.5], lens: 35, ...patch }, frame });
const pending = (p: Partial<Pending>): Pending => ({ ...EMPTY_PENDING, ...p });

test("nothing pending, nothing to apply", () => {
  assert.deepEqual(toEdits(sheet, EMPTY_PENDING), []);
});

test("a camera that didn't really move is dropped; only the fields that changed are sent, rounded", () => {
  const p = pending({ cams: { Cam: cam({ location: [1.0000004, 2, 3] }) } as Pending["cams"] });
  assert.deepEqual(toEdits(sheet, p), []);
  const moved = pending({ cams: { Cam: cam({ location: [1.23456, 2, 3], lens: 50.004 }) } as Pending["cams"] });
  assert.deepEqual(toEdits(sheet, moved), [{ op: "set_camera", camera: "Cam", frame: null, location: [1.235, 2, 3], lens: 50 }]);
});

test("an animated camera keys at the playhead; a static one has no frame", () => {
  const p = pending({ cams: { Dolly: cam({ rotation_euler: [1.5, 0, 0.7853981] }, 42), Cam: cam({ lens: 24 }, 42) } as Pending["cams"] });
  assert.deepEqual(toEdits(sheet, p), [
    { op: "set_camera", camera: "Dolly", frame: 42, rotation_euler: [1.5, 0, 0.7854] },
    { op: "set_camera", camera: "Cam", frame: null, lens: 24 },
  ]);
});

test("unknown cameras and characters are ignored", () => {
  const p = pending({ cams: { Gone: cam({ lens: 85 }) } as Pending["cams"], marks: { "CHAR • Nobody": [1, 1, 0] } });
  assert.deepEqual(toEdits(sheet, p), []);
});

test("a mark move and a turn are one op per character", () => {
  const p = pending({ marks: { "CHAR • Viktor": [0.5, -0.25, 0] }, turns: { "CHAR • Viktor": 0.785398 } });
  assert.deepEqual(toEdits(sheet, p), [{ op: "move_mark", character: "CHAR • Viktor", location: [0.5, -0.25, 0], turn: 0.7854 }]);
  assert.deepEqual(toEdits(sheet, pending({ turns: { "CHAR • Viktor": 0 } })), []);
});

test("timeline: in/out only when it differs, clip shifts by key, and added clips", () => {
  const t = { ...NO_TIMELINE_EDITS, range: [1, 100] as [number, number] };
  assert.deepEqual(toEdits(sheet, pending({ timeline: t })), []);
  const sit = sheet.characters[0].clips[0];
  const p = pending({ timeline: { range: [10, 90], shifts: { [clipKey("CHAR • Viktor", sit)]: 6 }, adds: [{ character: "CHAR • Viktor", action: "walk", frame: 60 }] } });
  assert.deepEqual(toEdits(sheet, p), [
    { op: "set_range", start: 10, end: 90 },
    { op: "shift_clip", character: "CHAR • Viktor", clip: { kind: "nla", name: "sit", track: "body" }, offset: 6 },
    { op: "add_clip", character: "CHAR • Viktor", action: "walk", frame: 60 },
  ]);
});
