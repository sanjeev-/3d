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

/** How long an AI issue has been there (backend ``production.review.issue_ages``): since which review, and in how
 *  many reviews in a row (1: new in this one). */
export type IssueAge = { since: string; review: number; versions: number };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "since Dec 20 · 3 versions" for an issue found in more than one review in a row ("" when it's new); ``stubborn``
 *  when it has survived two fixes or more (three versions or more), so it stands out. */
export function issueAgeLabel(a: IssueAge | null | undefined): { text: string; stubborn: boolean } {
  if (!a || a.versions < 2) return { text: "", stubborn: false };
  const d = new Date(a.since);
  return { text: `since ${MONTHS[d.getMonth()]} ${d.getDate()} · ${a.versions} versions`, stubborn: a.versions >= 3 };
}
