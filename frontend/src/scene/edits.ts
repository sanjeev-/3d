// Pending scene-workspace edits -> the typed ops apply_scene_edits.py understands. Pure (no React), so it can be tested
// with Node alone: node --experimental-strip-types --test tests/
import type { CameraState } from "./DraftViewer";
import type { SceneSheet } from "./types";

export type TimelineEdits = {
  range: [number, number] | null;                         // pending in/out
  shifts: Record<string, number>;                         // clip key -> frames
  adds: { character: string; action: string; frame: number }[];
};
export const NO_TIMELINE_EDITS: TimelineEdits = { range: null, shifts: {}, adds: [] };
export const clipKey = (character: string, c: { kind: string; name: string; track?: string }) =>
  `${character}|${c.kind}|${c.track ?? ""}|${c.name}`;

export type Pending = { cams: Record<string, { state: CameraState; frame: number | null }>; marks: Record<string, number[]>; turns: Record<string, number>;
  timeline: TimelineEdits };
export const EMPTY_PENDING: Pending = { cams: {}, marks: {}, turns: {}, timeline: NO_TIMELINE_EDITS };
const r3 = (v: number[]) => v.map((x) => Math.round(x * 1000) / 1000);
const same = (a: number[], b: number[]) => r3(a).every((x, i) => x === r3(b)[i]);

/** Pending edits -> the ops apply_scene_edits.py understands (only what actually differs from the saved scene). */
export function toEdits(sheet: SceneSheet, p: Pending) {
  const out: Record<string, unknown>[] = [];
  for (const [name, { state, frame }] of Object.entries(p.cams)) {
    const c = sheet.cameras.find((x) => x.name === name);
    if (!c) continue;
    const e: Record<string, unknown> = { op: "set_camera", camera: name, frame: c.move === "animated" ? frame : null };
    if (!same(state.location, c.location)) e.location = r3(state.location);
    if (!same(state.rotation_euler, c.rotation_euler)) e.rotation_euler = state.rotation_euler.map((x) => Math.round(x * 1e5) / 1e5);
    if (Math.round(state.lens * 100) !== Math.round(c.lens * 100)) e.lens = Math.round(state.lens * 100) / 100;
    if (Object.keys(e).length > 3) out.push(e);
  }
  for (const coll of new Set([...Object.keys(p.marks), ...Object.keys(p.turns)])) {
    const ch = sheet.characters.find((x) => x.collection === coll);
    if (!ch?.mark) continue;
    const e: Record<string, unknown> = { op: "move_mark", character: coll };
    if (p.marks[coll] && !same(p.marks[coll], ch.mark)) e.location = r3(p.marks[coll]);
    const turn = Math.round((p.turns[coll] ?? 0) * 1e4) / 1e4;
    if (turn) e.turn = turn;
    if (Object.keys(e).length > 2) out.push(e);
  }
  const t = p.timeline;
  if (t.range && (t.range[0] !== sheet.frame_range[0] || t.range[1] !== sheet.frame_range[1]))
    out.push({ op: "set_range", start: t.range[0], end: t.range[1] });
  for (const ch of sheet.characters) {
    for (const c of ch.clips) {
      const off = t.shifts[clipKey(ch.collection, c)];
      if (off) out.push({ op: "shift_clip", character: ch.collection, clip: { kind: c.kind, name: c.name, ...(c.track ? { track: c.track } : {}) }, offset: off });
    }
  }
  for (const a of t.adds) out.push({ op: "add_clip", character: a.character, action: a.action, frame: a.frame });
  return out;
}

