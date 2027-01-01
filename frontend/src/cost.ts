/** One job's estimated Modal spend (the API's Job.compute, from jobs/budget.py), as the Jobs page shows it. */

/** A job's estimated Modal spend, short: "~$0.08", "<$0.01", or "—" before it has run. */
export function jobCost(c: { usd: number; minutes: number } | undefined): string {
  if (!c || c.minutes <= 0) return "—";
  return c.usd < 0.005 ? "<$0.01" : `~$${c.usd.toFixed(2)}`;
}

/** What it ran on, for the tooltip and the job's detail: "6.0 min on 1 GPU (estimate)". */
export function jobMachine(c: { minutes: number; gpus: number; cores: number } | undefined): string {
  if (!c || c.minutes <= 0) return "not run yet";
  const on = c.gpus ? `${c.gpus} GPU${c.gpus === 1 ? "" : "s"}` : c.cores >= 1 ? `${c.cores} CPU core${c.cores === 1 ? "" : "s"}` : "a small CPU";
  return `${c.minutes.toFixed(1)} min on ${on} (estimate)`;
}

/** Where this month's estimated spend is heading (the budget meter's ``pace``, from jobs/budget.py). */
export type Pace = { projected_usd: number | null; days_gone: number; days: number; month_end: string; over: boolean };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "At this pace about $84 by Dec 31" (", over the $100 budget" when it would pass it), or that it's too early to
 *  say on the month's first day. Empty without a pace. */
export function paceLine(p: Pace | undefined, budget: number): string {
  if (!p) return "";
  const [, m, d] = p.month_end.split("-").map(Number);
  const by = `${MONTHS[m - 1]} ${d}`;
  if (p.projected_usd == null) return `Too early in the month to say where it's heading (by ${by})`;
  const close = Math.round(p.projected_usd) === Math.round(budget);       // whole dollars, unless that hides the gap
  const $ = (n: number) => `$${close ? n.toFixed(2) : Math.round(n)}`;
  return `At this pace about ${$(p.projected_usd)} by ${by}${p.over ? `, over the ${$(budget)} budget` : ""}`;
}

/** Modal refusing to start jobs because its workspace's spend limit is reached (backend jobs.budget.modal_refusing). */
export type Refusing = { since: string; last: string; jobs: number; error: string };

const when = (iso: string) => {
  const d = new Date(iso);
  return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

/** "Modal is refusing jobs: its spend limit is reached" and, in ``detail``, when it last happened and how many jobs it
 *  refused since the last one that started. Empty when Modal is starting jobs. */
export function refusingLine(r: Refusing | null | undefined): { text: string; detail: string } {
  if (!r) return { text: "", detail: "" };
  const n = r.jobs === 1 ? "1 job" : `${r.jobs} jobs`;
  return { text: "Modal is refusing jobs: its spend limit is reached",
           detail: `Last at ${when(r.last)}; ${n} refused since ${when(r.since)}. Raise the limit in Modal's settings; this clears once a job starts.` };
}
