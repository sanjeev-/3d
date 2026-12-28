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
};

/** Why a shot needs the filmmaker, most pressing first: changes to review, open notes, continuity warnings, a
 *  proposed shot not yet approved, a rendered shot not yet signed off. Empty when nothing waits on them. Continuity
 *  notes and motion issues are reports, not decisions: they don't count. */
export function needsYou(s: NeedsShot, c?: ShotContinuity): string[] {
  const n = (k: number, one: string, many = `${one}s`) => `${k} ${k === 1 ? one : many}`;
  return [
    s.pending > 0 && `${n(s.pending, "change")} to review`,
    s.notes_open > 0 && n(s.notes_open, "open note"),
    (c?.warnings ?? 0) > 0 && n(c!.warnings, "continuity warning"),
    !s.approved && "the shot is proposed, not approved",
    s.approved && s.has_file && s.status === "rendered" && !s.signed_off && "rendered, not signed off",
  ].filter((x): x is string => !!x);
}
