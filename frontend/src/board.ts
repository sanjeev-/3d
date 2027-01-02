/** The review board's per-shot rollups (pages/Board.tsx): continuity by shot, and what needs the filmmaker. Pure. */
export type ContinuityIssue = {
  kind: "wardrobe" | "missing" | "gap" | "time_of_day" | "screen_direction" | "eyeline" | "position" | "prop" | "dialogue_timing";
  severity: "warning" | "note"; character: string | null; shots: string[]; message: string;
  /** Came in over the last day (backend production.continuity.mark_new). */
  new?: boolean;
};
/** ``fresh``: how many of the warnings are new in the last day. */
export type ShotContinuity = { warnings: number; notes: number; fresh?: number; issues: ContinuityIssue[] };

/** Each shot's continuity warnings and notes, by slug: an issue counts for every shot it names (a cut names both). */
export function continuityByShot(issues: ContinuityIssue[]): Record<string, ShotContinuity> {
  const out: Record<string, ShotContinuity> = {};
  for (const i of issues) {
    for (const s of new Set(i.shots)) {
      const c = (out[s] ??= { warnings: 0, notes: 0, fresh: 0, issues: [] });
      if (i.severity === "warning") { c.warnings += 1; if (i.new) c.fresh! += 1; } else c.notes += 1;
      c.issues.push(i);
    }
  }
  return out;
}

/** "2 continuity warnings · 1 note" / "1 continuity note" / "" */
export function continuityLabel(c: ShotContinuity | undefined): string {
  if (!c || !(c.warnings + c.notes)) return "";
  const w = c.warnings ? `${c.warnings} continuity warning${c.warnings === 1 ? "" : "s"}` : "";
  const n = c.notes ? `${c.notes} ${w ? "" : "continuity "}note${c.notes === 1 ? "" : "s"}` : "";
  return [w, n].filter(Boolean).join(" · ");
}

/** "1 new continuity warning" when warnings came in over the last day, with them in ``title``; "" otherwise. */
export function newContinuityLabel(c: ShotContinuity | undefined): { text: string; title: string } {
  const n = c?.fresh ?? 0;
  if (!n) return { text: "", title: "" };
  return { text: `${n} new continuity warning${n === 1 ? "" : "s"}`,
           title: "New since yesterday:\n" + c!.issues.filter((i) => i.new && i.severity === "warning").map((i) => i.message).join("\n") };
}

/** What a shot is waiting on the filmmaker for. */
export type NeedsShot = {
  approved: boolean; has_file: boolean; pending: number; notes_open: number; status: string;
  signed_off: { by: string | null; at: string } | null;
  /** Its lines in the script and how many have a recorded take (null: no dialogue). */
  dialogue?: ShotDialogue | null;
};
/** ``lip_synced``: recorded lines whose take has its lip sync approved; ``to_lip_sync``: recorded lines with no lip
 *  sync approved or on its way (backend production.dialogue.dialogue_by_shot). */
export type LineCounts = { lines: number; recorded: number; lip_synced?: number; to_lip_sync?: number;
  /** Recorded lines whose lip sync (approved or waiting) doesn't follow the take's voice (dolly_core.lipcheck). */
  off_voice?: number };
export type ShotDialogue = LineCounts & { by_character?: Record<string, LineCounts> };

const same = (a: string | null | undefined, b: string) => !!a && a.trim().toLowerCase() === b.trim().toLowerCase();

/** The Board's character filter: the shots ``name`` is in (the shot's characters, or lines it speaks there). */
export function inShot(s: { characters: string[]; dialogue?: ShotDialogue | null }, name: string): boolean {
  return s.characters.some((c) => same(c, name)) || Object.keys(s.dialogue?.by_character ?? {}).some((c) => same(c, name));
}

/** A shot seen for one character: their own lines in it (null when they don't speak there) and only the continuity
 *  issues that name them. */
export function forCharacter(s: { dialogue?: ShotDialogue | null }, c: ShotContinuity | undefined, name: string):
    { dialogue: ShotDialogue | null; continuity: ShotContinuity | undefined } {
  const mine = Object.entries(s.dialogue?.by_character ?? {}).find(([k]) => same(k, name))?.[1];
  const issues = (c?.issues ?? []).filter((i) => same(i.character, name));
  return { dialogue: mine && mine.lines ? { ...mine } : null,
           continuity: c && { warnings: issues.filter((i) => i.severity === "warning").length,
                              fresh: issues.filter((i) => i.severity === "warning" && i.new).length,
                              notes: issues.filter((i) => i.severity !== "warning").length, issues } };
}

/** Everyone the Board can be filtered by: each shot's characters and speakers, once each (first spelling), sorted. */
export function boardCharacters(shots: { characters: string[]; dialogue?: ShotDialogue | null }[]): string[] {
  const out = new Map<string, string>();
  for (const s of shots) for (const c of [...s.characters, ...Object.keys(s.dialogue?.by_character ?? {})])
    if (c.trim() && !out.has(c.trim().toLowerCase())) out.set(c.trim().toLowerCase(), c.trim());
  return [...out.values()].sort((a, b) => a.localeCompare(b));
}

/** "2 of 3 lines recorded · 1 lip synced" / "1 line recorded · lip synced" (all of them) / "" (no dialogue).
 *  ``done`` when every line is recorded and lip synced. */
export function dialogueTag(d: ShotDialogue | null | undefined): { text: string; done: boolean } {
  if (!d || !d.lines) return { text: "", done: false };
  const lines = `line${d.lines === 1 ? "" : "s"}`;
  const all = d.recorded >= d.lines;
  const rec = all ? `${d.lines === 1 ? "1 line" : `all ${d.lines} ${lines}`} recorded` : `${d.recorded} of ${d.lines} ${lines} recorded`;
  if (d.lip_synced == null || !d.recorded) return { text: rec, done: all };
  const synced = d.lip_synced >= d.recorded;
  const off = d.off_voice ? ` · ${d.off_voice} off the voice` : "";
  return { text: `${rec} · ${synced ? (d.recorded === 1 ? "lip synced" : "all lip synced") : `${d.lip_synced} lip synced`}${off}`,
           done: all && synced && !d.off_voice };
}

/** Why a shot needs the filmmaker, most pressing first: continuity warnings new since yesterday, changes to review,
 *  open notes, the older continuity warnings, lines
 *  still to record (once the shot has a file), recorded lines with no lip sync approved or on its way, lip syncs
 *  whose mouth doesn't follow the voice, a proposed shot not yet approved, a rendered shot not yet signed off. Empty when nothing waits on them. Continuity
 *  notes and motion issues are reports, not decisions: they don't count. */
export function needsYou(s: NeedsShot, c?: ShotContinuity): string[] {
  const n = (k: number, one: string, many = `${one}s`) => `${k} ${k === 1 ? one : many}`;
  const fresh = c?.fresh ?? 0, older = (c?.warnings ?? 0) - fresh;
  return [
    fresh > 0 && n(fresh, "new continuity warning"),
    s.pending > 0 && `${n(s.pending, "change")} to review`,
    s.notes_open > 0 && n(s.notes_open, "open note"),
    older > 0 && n(older, fresh ? "older continuity warning" : "continuity warning"),
    s.has_file && s.dialogue && s.dialogue.recorded < s.dialogue.lines && `${n(s.dialogue.lines - s.dialogue.recorded, "line")} to record`,
    s.has_file && (s.dialogue?.to_lip_sync ?? 0) > 0 && `${n(s.dialogue!.to_lip_sync!, "line")} to lip sync`,
    s.has_file && (s.dialogue?.off_voice ?? 0) > 0 && `${n(s.dialogue!.off_voice!, "lip sync", "lip syncs")} off the voice`,
    !s.approved && "the shot is proposed, not approved",
    s.approved && s.has_file && s.status === "rendered" && !s.signed_off && "rendered, not signed off",
  ].filter((x): x is string => !!x);
}

/** What changed: one scene's continuity issues new and gone over the window (backend production.continuity.since). */
export type ContinuitySince = { id: string; order: number; heading: string;
  new: (ContinuityIssue & { first_check?: boolean })[]; gone: ContinuityIssue[] };

/** "1. INT. LOUNGE - NIGHT" and "2 new (1 warning) · 1 gone"; ``worse`` when a new warning came in. */
export function continuitySinceLine(s: ContinuitySince): { main: string; sub: string; worse: boolean } {
  const warn = s.new.filter((i) => i.severity === "warning").length;
  const parts = [s.new.length && `${s.new.length} new${warn ? ` (${warn} warning${warn === 1 ? "" : "s"})` : ""}`,
                 s.gone.length && `${s.gone.length} gone`].filter(Boolean);
  const first = s.new.filter((i) => i.first_check).length;
  return { main: `${s.order + 1}. ${s.heading || "Untitled scene"}`,
           sub: parts.join(" · ") + (first ? ` · ${first} in shots checked for the first time` : ""), worse: warn > 0 };
}

/** The motion check's issue kinds in words: [one, many]. */
const MOTION_KIND: Record<string, [string, string]> = {
  foot_slide: ["foot slide", "foot slides"], foot_slap: ["foot slap", "foot slaps"], toe_drag: ["toe drag", "toe drags"],
  joint_pop: ["joint pop", "joint pops"], position_pop: ["position pop", "position pops"], ik_flip: ["flipped knee", "flipped knees"],
  hand_in_body: ["hand in the body", "hands in the body"], stiff_joint: ["stiff joint", "stiff joints"],
  arm_with_leg: ["arm swinging with its leg", "arms swinging with their legs"],
  dead_stare: ["dead stare", "dead stares"], fixed_eyes: ["fixed gaze", "fixed gazes"],
  mouth_shut_loud: ["mouth shut on a loud sound", "mouth shut on loud sounds"], mouth_open_silent: ["mouth open in silence", "mouth open in silences"],
};

/** A shot's motion issues for its card: by kind, most first ("2 foot slaps · 1 toe drag", three kinds at most, then
 *  "+ N more"), or the total when the sheet predates the kinds ("3 motion issues"); ``all`` lists every kind. */
export function motionKindsTag(total: number | null | undefined, kinds?: Record<string, number> | null): { text: string; all: string } {
  const n = total ?? 0;
  const plain = `${n} motion issue${n === 1 ? "" : "s"}`;
  const rows = Object.entries(kinds ?? {}).filter(([, c]) => c > 0).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (!rows.length) return { text: n ? plain : "", all: n ? plain : "" };
  const word = ([k, c]: [string, number]) => `${c} ${(MOTION_KIND[k] ?? [k.replace(/_/g, " "), k.replace(/_/g, " ")])[c === 1 ? 0 : 1]}`;
  const other = Math.max(0, n - rows.reduce((s, [, c]) => s + c, 0));     // from sheets made before the kinds
  const rest = rows.slice(3).reduce((s, [, c]) => s + c, 0) + other;
  const tail = other ? [`${other} other${other === 1 ? "" : "s"}`] : [];
  return { text: rows.slice(0, 3).map(word).join(" · ") + (rest ? ` · + ${rest} more` : ""), all: [...rows.map(word), ...tail].join(", ") };
}
