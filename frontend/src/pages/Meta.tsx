import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api, aspectLabel, type ProjectSettings, type Revision } from "../api";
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
      <Settings slug={slug} />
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

/** Project settings. Each saves as you change it. */
function Settings({ slug }: { slug: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["settings", slug], queryFn: () => api<ProjectSettings>(`/projects/${slug}/settings/`) });
  const save = useMutation({ mutationFn: (patch: Partial<ProjectSettings>) => api<ProjectSettings>(`/projects/${slug}/settings/`, { method: "PATCH", json: patch }),
    onSuccess: (d) => qc.setQueryData(["settings", slug], d) });
  const s = q.data;
  if (!s) return null;
  return (
    <section style={{ marginBottom: 56 }}>
      <div className="section-head"><h3>Settings</h3><span className="mono">saved as you change them</span></div>
      <label style={{ display: "flex", gap: 12, alignItems: "flex-start", fontSize: 15, maxWidth: 720 }}>
        <input type="checkbox" style={{ marginTop: 4 }} checked={s.review_proposals} disabled={save.isPending}
          onChange={(e) => save.mutate({ review_proposals: e.target.checked })} />
        <span><span style={{ color: "var(--ink)", fontWeight: 500 }}>Review an agent's fixes before I look</span><br />
          <span className="muted" style={{ fontSize: 14 }}>When an agent proposes a fix from a realism review, Dolly renders and reviews the proposed
            version too, and the change shows each score before and after (a review costs about $0.15–0.25 on Modal).</span></span>
      </label>
      <Delivery s={s} saving={save.isPending} onSave={(patch) => save.mutate(patch)} />
      {(save.error as Error | null) && <p className="error">{(save.error as Error).message}</p>}
    </section>
  );
}

const FORMATS: { label: string; res: [number, number] }[] = [
  { label: "Scope 2.39:1", res: [1920, 804] },
  { label: "Flat 1.85:1", res: [1920, 1038] },
  { label: "HD 16:9", res: [1920, 1080] },
];
const FPS = [24, 25, 30, 48, 50, 60];

/** The delivery format new shot files get. Shot files that exist keep their own (change those in Blender). */
function Delivery({ s, saving, onSave }: { s: ProjectSettings; saving: boolean; onSave: (p: Partial<ProjectSettings>) => void }) {
  const [w, setW] = useState(String(s.resolution[0]));
  const [h, setH] = useState(String(s.resolution[1]));
  useEffect(() => { setW(String(s.resolution[0])); setH(String(s.resolution[1])); }, [s.resolution[0], s.resolution[1]]);   // eslint-disable-line react-hooks/exhaustive-deps
  const preset = FORMATS.find((f) => f.res[0] === s.resolution[0] && f.res[1] === s.resolution[1]);
  const typed: [number, number] = [Number(w), Number(h)];
  const changed = typed[0] !== s.resolution[0] || typed[1] !== s.resolution[1];
  return (
    <div style={{ marginTop: 28, maxWidth: 720 }}>
      <span style={{ color: "var(--ink)", fontWeight: 500 }}>Delivery format for new shots</span>
      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginTop: 8 }}>
        <select className="select" value={preset?.label ?? "custom"} disabled={saving} aria-label="Format"
          onChange={(e) => { const f = FORMATS.find((x) => x.label === e.target.value); if (f) onSave({ resolution: f.res }); }}>
          {FORMATS.map((f) => <option key={f.label} value={f.label}>{f.label} · {f.res[0]}×{f.res[1]}</option>)}
          <option value="custom" disabled>Custom</option>
        </select>
        <input className="input" style={{ width: 84 }} inputMode="numeric" value={w} onChange={(e) => setW(e.target.value)} aria-label="Width" />
        <span className="muted">×</span>
        <input className="input" style={{ width: 84 }} inputMode="numeric" value={h} onChange={(e) => setH(e.target.value)} aria-label="Height" />
        {changed && <button className="btn btn-secondary btn-small" disabled={saving} onClick={() => onSave({ resolution: typed })}>Save size</button>}
        <select className="select" value={s.fps} disabled={saving} aria-label="Frame rate" onChange={(e) => onSave({ fps: Number(e.target.value) })}>
          {FPS.map((f) => <option key={f} value={f}>{f} fps</option>)}
        </select>
        <span className="mono">{aspectLabel(s.resolution)}</span>
      </div>
      <p className="muted" style={{ fontSize: 14, margin: "6px 0 0" }}>Used when Dolly builds a new shot file. Shots that already have a file keep their own format; the shot workspace shows it.</p>
    </div>
  );
}
