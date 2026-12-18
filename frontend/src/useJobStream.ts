import { useEffect, useState } from "react";
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import type { Job } from "./api";

// One EventSource per tab, shared by every component that calls useJobStream (the project shell and the pages inside
// it), so a tab holds a single server connection instead of one per view.
let es: EventSource | null = null;
let users = 0;
let connected = false;
const listeners = new Set<(c: boolean) => void>();
const setConnected = (c: boolean) => { connected = c; listeners.forEach((l) => l(c)); };

function open(qc: QueryClient) {
  es = new EventSource("/api/stream/");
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
}

/** Live job updates over server-sent events. Each 'job' message patches every cached job list and job detail. */
export function useJobStream(enabled: boolean) {
  const qc = useQueryClient();
  const [isConnected, setIsConnected] = useState(connected);
  useEffect(() => {
    if (!enabled) return;
    listeners.add(setIsConnected);
    if (users++ === 0) open(qc);
    setIsConnected(connected);
    return () => {
      listeners.delete(setIsConnected);
      if (--users === 0) { es?.close(); es = null; setConnected(false); }
    };
  }, [enabled, qc]);
  return isConnected;
}
