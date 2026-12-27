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
