import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { Job } from "./api";

/** Live job updates over server-sent events. Each 'job' message patches every cached job list and job detail. */
export function useJobStream(enabled: boolean) {
  const qc = useQueryClient();
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    if (!enabled) return;
    const es = new EventSource("/api/stream/");
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);           // EventSource reconnects by itself
    es.addEventListener("job", (e) => {
      const job = JSON.parse((e as MessageEvent).data) as Job;
      qc.setQueriesData<Job[]>({ queryKey: ["jobs"] }, (old) => {
        if (!old) return old;
        const i = old.findIndex((j) => j.id === job.id);
        if (i === -1) return [job, ...old];
        const next = old.slice(); next[i] = { ...old[i], ...job }; return next;
      });
      qc.invalidateQueries({ queryKey: ["job", job.id] });
    });
    return () => { es.close(); setConnected(false); };
  }, [enabled, qc]);
  return connected;
}
