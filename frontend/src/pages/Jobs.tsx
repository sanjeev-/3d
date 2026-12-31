import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api, type Job, type JobStatus } from "../api";
import { jobCost, jobMachine } from "../cost";
import { LoopRow } from "../doodles";
import { ago, clock, duration, stamp } from "../time";
import Review from "../Review";

const JOB_NAMES: Record<string, string> = { "agent.character": "Update character", "agent.setting": "Update set", "derive.preview": "Preview", "demo.sleep": "Demo job" };
const jobName = (t: string) => JOB_NAMES[t] ?? t;
import { useProjectJobs } from "./ProjectShell";

const STATUS: Record<JobStatus, { label: string; dot: string }> = {
  queued: { label: "Queued", dot: "pencil" },
  running: { label: "Running", dot: "loop" },
  stuck: { label: "Stuck", dot: "marigold" },
  waiting_approval: { label: "Waiting for you", dot: "marigold" },
  done: { label: "Done", dot: "ink" },
  failed: { label: "Failed", dot: "hollow" },
  cancelled: { label: "Cancelled", dot: "pencil" },
};

function StatusChip({ job, loop = false }: { job: Job; loop?: boolean }) {
  const s = STATUS[job.status];
  return (
    <span className="chip" style={{ fontWeight: job.status === "stuck" || job.status === "failed" ? 600 : 400 }}>
      {s.dot === "loop" ? (loop ? <LoopRow label="Running" /> : <span className="dot ink pulse" />) : <span className={`dot ${s.dot === "marigold" ? "" : s.dot}`} />}
      {job.cancel_requested && !["cancelled", "done", "failed"].includes(job.status) ? "Cancelling" : s.label}
    </span>
  );
}

function useNow(ms = 1000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(t); }, [ms]);
  return now;
}

export default function Jobs() {
  const { slug = "" } = useParams();
  const qc = useQueryClient();
  const jobs = useProjectJobs(slug);
  const [selected, setSelected] = useState<string | null>(null);
  const now = useNow();
  const start = useMutation({
    mutationFn: () => api<Job>("/jobs/", { json: { project: slug, type: "demo.sleep", params: { steps: 8, step_seconds: 3 } } }),
    onSuccess: (job) => { qc.invalidateQueries({ queryKey: ["jobs", slug] }); setSelected(job.id); },
  });
  const act = useMutation({
    mutationFn: ({ id, what }: { id: string; what: "cancel" | "retry" }) => api<Job>(`/jobs/${id}/${what}/`, { method: "POST" }),
    onSuccess: (job) => { qc.invalidateQueries({ queryKey: ["jobs", slug] }); setSelected(job.id); },
  });
  const detail = useQuery({ queryKey: ["job", selected], enabled: !!selected,
    queryFn: () => api<Job>(`/jobs/${selected}/`) });

  return (
    <div style={{ display: "grid", gridTemplateColumns: selected ? "minmax(0, 1fr) 360px" : "minmax(0, 1fr)", gap: 32, alignItems: "start" }}>
      <section style={{ minWidth: 0, overflowX: "auto" }}>
        <div className="section-head">
          <h2>Jobs</h2>
          <button className="btn btn-primary" onClick={() => start.mutate()} disabled={start.isPending}>Start demo job</button>
        </div>
        {jobs.data?.length === 0 && <p className="muted">No jobs yet. Agent tasks, renders and imports will appear here.</p>}
        <table className="table">
          <thead><tr><th>Status</th><th>Job</th><th>Started</th><th>Last update</th><th>Progress</th><th>Duration</th><th title="Estimated Modal spend">Cost</th><th /></tr></thead>
          <tbody>
            {jobs.data?.map((j) => {
              const open = !["done", "failed", "cancelled"].includes(j.status);
              const last = j.last_heartbeat ?? j.created;
              return (
                <tr key={j.id} className={"clickable" + (selected === j.id ? " selected" : "")} onClick={() => setSelected(j.id)}>
                  <td><StatusChip job={j} /></td>
                  <td><div style={{ color: "var(--ink)", fontWeight: 500 }}>{jobName(j.type)}</div>
                    <div className="mono">{j.id}{j.target ? ` · ${j.target}` : ""}</div></td>
                  <td className="muted">{clock(j.started ?? j.created)}</td>
                  <td><div style={{ maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis" }}>{j.last_message || "—"}</div><div className="mono" title={stamp(last)}>{ago(last, now)}</div></td>
                  <td>{j.progress != null ? <div className="bar"><i style={{ width: `${Math.round(j.progress * 100)}%` }} /></div> : <span className="muted">—</span>}</td>
                  <td className="mono">{duration(j.started, j.finished, now)}</td>
                  <td className="mono" title={jobMachine(j.compute)}>{jobCost(j.compute)}</td>
                  <td style={{ textAlign: "right" }} onClick={(e) => e.stopPropagation()}>
                    {open
                      ? <button className="btn btn-text" disabled={j.cancel_requested} onClick={() => act.mutate({ id: j.id, what: "cancel" })}>Cancel</button>
                      : j.status !== "done" && <button className="btn btn-text" onClick={() => act.mutate({ id: j.id, what: "retry" })}>Retry</button>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
      {selected && detail.data && (
        <aside className="panel" style={{ padding: 24, position: "sticky", top: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start", marginBottom: 16 }}>
            <div><h3>{jobName(detail.data.type)}</h3><span className="mono">{detail.data.id}{detail.data.target ? ` · ${detail.data.target}` : ""}</span></div>
            <button className="btn btn-text" onClick={() => setSelected(null)}>Close</button>
          </div>
          <StatusChip job={detail.data} loop />
          {detail.data.error && <p className="error" style={{ marginTop: 16 }}>{detail.data.error}</p>}
          {typeof detail.data.result?.summary === "string" && detail.data.result.summary && (
            <p style={{ whiteSpace: "pre-wrap", fontSize: 14, marginTop: 16 }}>{detail.data.result.summary as string}</p>)}
          {detail.data.provider && <p className="mono">agent: {detail.data.provider === "claude_code" ? "Claude Code" : detail.data.provider === "codex" ? "Codex" : detail.data.provider}
            {typeof detail.data.result?.model === "string" ? ` · ${detail.data.result.model as string}` : ""}
            {detail.data.params?.control === "computer_use" ? " · computer use" : ""}</p>}
          {detail.data.compute && detail.data.compute.minutes > 0 &&
            <p className="mono">Modal {jobCost(detail.data.compute)} · {jobMachine(detail.data.compute)}</p>}
          {Number(detail.data.cost_usd) > 0 && <p className="mono">model cost ${Number(detail.data.cost_usd).toFixed(2)}</p>}
          {Number(detail.data.result?.input_tokens) > 0 && Number(detail.data.cost_usd) === 0 &&
            <p className="mono">{Number(detail.data.result.input_tokens).toLocaleString()} input · {Number(detail.data.result.output_tokens).toLocaleString()} output tokens</p>}
          {detail.data.type.startsWith("agent.") && <div style={{ marginTop: 16 }}><Review slug={slug} job={detail.data.id} /></div>}
          <span className="label" style={{ marginTop: 24 }}>EVENTS</span>
          <ol style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {detail.data.events?.map((e, i) => (
              <li key={i} style={{ display: "grid", gridTemplateColumns: "88px 1fr", gap: 8, padding: "8px 0", borderBottom: "1px solid var(--divider)" }}>
                <span className="mono">{new Date(e.ts).toLocaleTimeString()}</span>
                <span><span style={{ color: "var(--ink)", fontWeight: 500 }}>{e.type.replace("_", " ")}</span>
                  {typeof e.data.message === "string" && e.data.message ? <span className="muted"> · {e.data.message}</span> : null}
                  {typeof e.data.reason === "string" ? <span className="muted"> · {e.data.reason}</span> : null}
                </span>
              </li>
            ))}
          </ol>
        </aside>
      )}
    </div>
  );
}
