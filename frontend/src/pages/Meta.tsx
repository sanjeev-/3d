import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api, type Revision } from "../api";
import { stamp } from "../time";
import { useProject } from "./ProjectShell";

export default function Meta() {
  const { slug = "" } = useParams();
  const project = useProject(slug);
  const summary = useQuery({ queryKey: ["summary", slug],
    queryFn: () => api<{ revision: number; areas: Record<string, number> }>(`/projects/${slug}/summary/`) });
  const revisions = useQuery({ queryKey: ["revisions", slug], queryFn: () => api<Revision[]>(`/projects/${slug}/revisions/`) });
  const p = project.data;
  return (
    <div style={{ maxWidth: 960 }}>
      <div className="section-head"><h2>{p?.title ?? slug}</h2><span className="mono">project details</span></div>
      <dl className="kv" style={{ marginBottom: 56 }}>
        <dt>Project id</dt><dd className="mono" style={{ color: "var(--ink)" }}>{p?.slug}</dd>
        <dt>Org</dt><dd>{p?.org}</dd>
        <dt>Current revision</dt><dd>{p?.head_revision ?? "—"}</dd>
        <dt>Created</dt><dd>{stamp(p?.created ?? null)}</dd>
        <dt>Files</dt>
        <dd>{summary.data && Object.entries(summary.data.areas).map(([a, n]) => `${n} ${a}`).join(" · ")}</dd>
        <dt>Log-line</dt><dd className="muted">Not set yet. Editing project details arrives with the Meta editor.</dd>
      </dl>
      <div className="section-head"><h3>History</h3><span className="mono">{revisions.data?.length ?? 0} revisions</span></div>
      <table className="table">
        <thead><tr><th>Revision</th><th>Change</th><th>By</th><th>When</th><th>Files</th></tr></thead>
        <tbody>
          {revisions.data?.map((r) => (
            <tr key={r.number}>
              <td className="mono" style={{ color: "var(--ink)" }}>{r.number}</td>
              <td>{r.message}</td><td className="muted">{r.author}</td>
              <td className="muted">{stamp(r.created)}</td><td className="mono">{r.file_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
