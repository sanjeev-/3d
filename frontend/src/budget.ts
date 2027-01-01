import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { refusingLine, type Pace, type Refusing } from "./cost";

export type Budget = {
  month: string; since: string; budget_usd: number; compute_usd: number; gpu_hours: number; plan_usd: number; jobs: number;
  used: number; over: boolean; estimate: boolean; rates: { gpu_usd_per_hour: number; cpu_usd_per_core_hour: number };
  by_type: { type: string; jobs: number; compute_usd: number; plan_usd: number }[];
  /** Where the month is heading at the spend so far (None on the first day). */
  pace?: Pace;
  /** Modal won't start jobs: its workspace's spend limit is reached (null once a job starts again). */
  modal_refusing?: Refusing | null;
};

export function useBudget(slug: string) {
  return useQuery({ queryKey: ["budget", slug], queryFn: () => api<Budget>(`/projects/${slug}/budget/`), staleTime: 60_000, refetchInterval: 120_000 });
}

export const usd = (n: number) => `$${n.toFixed(2)}`;

/** Before starting a job that costs compute: when Modal is refusing jobs (its spend limit) or this month is over
 *  budget, ask first. Returns true to go ahead. */
export function okToSpend(b: Budget | undefined, what: string): boolean {
  const r = refusingLine(b?.modal_refusing);
  if (r.text && !window.confirm(`${r.text}, so ${what} will probably fail to start. ${r.detail}\n\nTry anyway?`)) return false;
  if (!b?.over) return true;
  return window.confirm(`This month's estimated Modal spend is ${usd(b.compute_usd)}, over the ${usd(b.budget_usd)} budget. Start ${what} anyway?`);
}

