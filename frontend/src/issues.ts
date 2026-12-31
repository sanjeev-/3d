/** The AI reviewer's issues against the review before (backend ``production.review.issue_changes``), in a line. Pure. */
type Issue = { aspect: string; what: string };
export type IssueDelta = {
  status: ("still" | "new")[]; fixed: Issue[];
  counts: { fixed: number; still: number; new: number };
};

/** For a fix round's row: "Issues: 2 fixed · 1 still there · 1 new" (the reviewer's, against the round before), the
 *  fixed and new ones in ``title``, ``worse`` when the reviewer found something new. Empty when there's nothing to
 *  compare with. ``issues``: this review's own issues, which ``status`` indexes. */
export function roundIssues(c: IssueDelta | null | undefined, issues: Issue[]): { text: string; title: string; worse: boolean } {
  if (!c) return { text: "", title: "", worse: false };
  const { fixed, still, new: added } = c.counts;
  const parts = [fixed && `${fixed} fixed`, still && `${still} still there`, added && `${added} new`].filter(Boolean);
  const titles = [...c.fixed.map((i) => `Fixed: ${i.what}`),
                  ...c.status.flatMap((s, j) => (s === "new" && issues[j] ? [`New: ${issues[j].what}`] : []))];
  return { text: `Issues: ${parts.join(" · ") || "none either time"}`, title: titles.join("\n"), worse: added > 0 };
}
