/** The review board's per-shot rollups (pages/Board.tsx): continuity by shot, and what needs the filmmaker. Pure. */
export type ContinuityIssue = {
  kind: "wardrobe" | "missing" | "gap" | "time_of_day" | "screen_direction" | "eyeline" | "position" | "prop" | "dialogue_timing";
  severity: "warning" | "note"; character: string | null; shots: string[]; message: string;
};
export type ShotContinuity = { warnings: number; notes: number; issues: ContinuityIssue[] };

/** Each shot's continuity warnings and notes, by slug: an issue counts for every shot it names (a cut names both). */
export function continuityByShot(issues: ContinuityIssue[]): Record<string, ShotContinuity> {
  const out: Record<string, ShotContinuity> = {};
  for (const i of issues) {
    for (const s of new Set(i.shots)) {
      const c = (out[s] ??= { warnings: 0, notes: 0, issues: [] });
      if (i.severity === "warning") c.warnings += 1; else c.notes += 1;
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

/** What a shot is waiting on the filmmaker for. */
export type NeedsShot = {
  approved: boolean; has_file: boolean; pending: number; notes_open: number; status: string;
  signed_off: { by: string | null; at: string } | null;
  /** Its lines in the script and how many have a recorded take (null: no dialogue). */
  dialogue?: ShotDialogue | null;
};
export type ShotDialogue = { lines: number; recorded: number; by_character?: Record<string, { lines: number; recorded: number }> };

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
  return { dialogue: mine && mine.lines ? { lines: mine.lines, recorded: mine.recorded } : null,
           continuity: c && { warnings: issues.filter((i) => i.severity === "warning").length,
                              notes: issues.filter((i) => i.severity !== "warning").length, issues } };
}

/** Everyone the Board can be filtered by: each shot's characters and speakers, once each (first spelling), sorted. */
export function boardCharacters(shots: { characters: string[]; dialogue?: ShotDialogue | null }[]): string[] {
  const out = new Map<string, string>();
  for (const s of shots) for (const c of [...s.characters, ...Object.keys(s.dialogue?.by_character ?? {})])
    if (c.trim() && !out.has(c.trim().toLowerCase())) out.set(c.trim().toLowerCase(), c.trim());
  return [...out.values()].sort((a, b) => a.localeCompare(b));
}

/** "2 of 3 lines recorded" / "1 line recorded" (all of them) / "" (no dialogue). ``done`` when every line is. */
export function dialogueTag(d: ShotDialogue | null | undefined): { text: string; done: boolean } {
  if (!d || !d.lines) return { text: "", done: false };
  const lines = `line${d.lines === 1 ? "" : "s"}`;
  return d.recorded >= d.lines ? { text: `${d.lines === 1 ? "1 line" : `all ${d.lines} ${lines}`} recorded`, done: true }
    : { text: `${d.recorded} of ${d.lines} ${lines} recorded`, done: false };
}

/** Why a shot needs the filmmaker, most pressing first: changes to review, open notes, continuity warnings, lines
 *  still to record (once the shot has a file), a proposed shot not yet approved, a rendered shot not yet signed off. Empty when nothing waits on them. Continuity
 *  notes and motion issues are reports, not decisions: they don't count. */
export function needsYou(s: NeedsShot, c?: ShotContinuity): string[] {
  const n = (k: number, one: string, many = `${one}s`) => `${k} ${k === 1 ? one : many}`;
  return [
    s.pending > 0 && `${n(s.pending, "change")} to review`,
    s.notes_open > 0 && n(s.notes_open, "open note"),
    (c?.warnings ?? 0) > 0 && n(c!.warnings, "continuity warning"),
    s.has_file && s.dialogue && s.dialogue.recorded < s.dialogue.lines && `${n(s.dialogue.lines - s.dialogue.recorded, "line")} to record`,
    !s.approved && "the shot is proposed, not approved",
    s.approved && s.has_file && s.status === "rendered" && !s.signed_off && "rendered, not signed off",
  ].filter((x): x is string => !!x);
}
