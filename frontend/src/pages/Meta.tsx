import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api, aspectLabel, type ProjectSettings, type Revision } from "../api";
import { helper, HelperMissing } from "../helperClient";
import { stamp } from "../time";
import { useProject } from "./ProjectShell";
import { usd, useBudget } from "../budget";
import { paceLine, refusingLine } from "../cost";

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
      <ScriptLink slug={slug} s={s} saving={save.isPending} onSave={(patch) => save.mutate(patch)} />
      <Delivery s={s} saving={save.isPending} onSave={(patch) => save.mutate(patch)} />
      <BudgetSettings slug={slug} s={s} saving={save.isPending} onSave={(patch) => save.mutate(patch)} />
      {(save.error as Error | null) && <p className="error">{(save.error as Error).message}</p>}
    </section>
  );
}

type WritingScript = { id: string; name: string; folder: string; modified: number; open_in_scrivener: boolean };

/** Which Scrivener script this project is written in. The list is the scripts in writing/ on this Mac (from the
 *  Dolly helper). The link is the script's Scrivener ID, so renaming or moving it inside writing/ keeps it linked. */
function ScriptLink({ slug, s, saving, onSave }: { slug: string; s: ProjectSettings; saving: boolean; onSave: (p: Partial<ProjectSettings>) => void }) {
  const list = useQuery({ queryKey: ["writing"], retry: false, refetchInterval: 10000,
    queryFn: () => helper<{ writing: string; exists: boolean; scripts: WritingScript[] }>("/scripts") });
  const cur = s.script;
  const here = cur ? list.data?.scripts.filter((x) => x.id === cur.id) ?? [] : [];
  const screenplay = useQuery({ queryKey: ["screenplay", slug],
    queryFn: async () => (await api<{ source: string } | undefined>(`/projects/${slug}/screenplay/`)) ?? null });
  const link = (id: string) => {
    if (!id) return onSave({ script: null });
    const x = list.data?.scripts.find((y) => y.id === id);
    if (!x) return;
    const source = screenplay.data?.source;                 // a project that has a script keeps Dolly's copy of it
    onSave({ script: { id: x.id, name: x.name, path: source?.endsWith(".scriv") ? `screenplay/source/${source}` : `screenplay/source/${x.name}.scriv` } });
  };
  let note: string;
  if (list.isError) note = list.error instanceof HelperMissing ? "Start the Dolly helper on your Mac to see the scripts in writing/." : (list.error as Error).message;
  else if (!list.data) note = "";
  else if (!list.data.exists) note = `There's no writing folder at ${list.data.writing} yet.`;
  else if (cur && !here.length) note = `${cur.name} isn't in writing/ on this Mac any more. Put it back, or pick another.`;
  else if (here.length > 1) note = `Two copies of ${cur!.name} are in writing/ (${here.map((h) => h.folder).join(", ")}). Move one out so Dolly knows which you're writing in.`;
  else if (cur && here[0].name !== cur.name) note = `Renamed in Scrivener to ${here[0].name}; still linked.`;
  else note = cur ? `In writing/${here[0].folder}. Open it, and sync your changes, from the Script page.` : "Not linked. Pick the script this project is written in.";
  return (
    <div style={{ marginTop: 28, maxWidth: 720 }}>
      <span style={{ color: "var(--ink)", fontWeight: 500 }}>Script</span>
      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginTop: 8 }}>
        <select className="select" value={cur?.id ?? ""} disabled={saving || !list.data} aria-label="Script" onChange={(e) => link(e.target.value)}>
          <option value="">Not linked</option>
          {cur && !here.length && <option value={cur.id}>{cur.name} (not found)</option>}
          {list.data?.scripts.filter((x, i, a) => a.findIndex((y) => y.id === x.id) === i).map((x) => (
            <option key={x.id} value={x.id}>{x.folder.replace(/\.scriv$/, "")}</option>))}
        </select>
      </div>
      <p className="muted" style={{ fontSize: 14, margin: "6px 0 0" }}>{note} Renaming the script or moving it between folders in writing/ keeps the link.</p>
    </div>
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

const RATE_FIELDS: [keyof ProjectSettings, string][] = [["budget_usd", "Monthly budget ($)"], ["gpu_usd_per_hour", "GPU $ / hour"], ["cpu_usd_per_core_hour", "CPU core $ / hour"]];

/** This month's estimated Modal spend against the budget, and Claude plan usage (never counted as spend). */
function BudgetSettings({ slug, s, saving, onSave }: { slug: string; s: ProjectSettings; saving: boolean; onSave: (p: Partial<ProjectSettings>) => void }) {
  const qc = useQueryClient();
  const b = useBudget(slug).data;
  const [vals, setVals] = useState<Record<string, string>>({});
  useEffect(() => setVals(Object.fromEntries(RATE_FIELDS.map(([k]) => [k, String(s[k])]))), [s.budget_usd, s.gpu_usd_per_hour, s.cpu_usd_per_core_hour]);   // eslint-disable-line react-hooks/exhaustive-deps
  const changed = RATE_FIELDS.some(([k]) => Number(vals[k]) !== s[k]);
  const pct = b ? Math.min(100, Math.round(b.used * 100)) : 0;
  return (
    <div style={{ marginTop: 28, maxWidth: 720 }}>
      <span style={{ color: "var(--ink)", fontWeight: 500 }}>Budget this month{b ? ` (${b.month})` : ""}</span>
      {b && <>
        <div className="budget-meter" role="meter" aria-valuemin={0} aria-valuemax={b.budget_usd} aria-valuenow={b.compute_usd} aria-label="Estimated Modal spend this month">
          <span style={{ width: `${pct}%` }} />
        </div>
        <p style={{ margin: "6px 0 0" }}>
          <span style={{ color: "var(--ink)", fontWeight: 600 }}>{usd(b.compute_usd)}</span> of {usd(b.budget_usd)} estimated Modal spend
          {b.over && <span className="budget-over"><span className="dot" />over budget: Dolly asks before starting renders, reviews and agent jobs</span>}
        </p>
        {b.modal_refusing && (() => { const r = refusingLine(b.modal_refusing);
          return <p className="budget-refusing" role="status"><span className="dot" /><strong>{r.text}.</strong> {r.detail}</p>; })()}
        {b.pace && <p className={b.pace.over && !b.over ? "budget-pace over" : "budget-pace"}>
          {b.pace.over && !b.over && <span className="dot" />}{paceLine(b.pace, b.budget_usd)}{b.pace.projected_usd != null ? ` (${b.pace.days_gone} of ${b.pace.days} days gone)` : ""}</p>}
        <p className="muted" style={{ fontSize: 14, margin: "4px 0 0" }}>
          {b.gpu_hours} GPU hours across {b.jobs} jobs. Claude use: {usd(b.plan_usd)} API-equivalent, billed to your Claude plan (not counted here).
          Estimated from job times at the rates below; Modal's own bill is the real figure.</p>
        {b.by_type.length > 0 && (
          <table className="table" style={{ marginTop: 10 }}><tbody>
            {b.by_type.slice(0, 8).map((t) => (
              <tr key={t.type}><td className="mono" style={{ color: "var(--ink)" }}>{t.type}</td><td className="muted">{t.jobs} job{t.jobs === 1 ? "" : "s"}</td>
                <td className="mono" style={{ textAlign: "right" }}>{usd(t.compute_usd)}</td>
                <td className="mono muted" style={{ textAlign: "right" }}>{t.plan_usd ? `plan ${usd(t.plan_usd)}` : ""}</td></tr>
            ))}
          </tbody></table>
        )}
      </>}
      <div style={{ display: "flex", gap: 12, alignItems: "flex-end", flexWrap: "wrap", marginTop: 12 }}>
        {RATE_FIELDS.map(([k, label]) => (
          <label key={k} className="field" style={{ margin: 0 }}><span>{label}</span>
            <input className="input" style={{ width: 120 }} inputMode="decimal" value={vals[k] ?? ""} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} /></label>
        ))}
        {changed && <button className="btn btn-secondary btn-small" disabled={saving || RATE_FIELDS.some(([k]) => !(Number(vals[k]) >= 0) || vals[k] === "")}
          onClick={() => { onSave(Object.fromEntries(RATE_FIELDS.map(([k]) => [k, Number(vals[k])]))); setTimeout(() => qc.invalidateQueries({ queryKey: ["budget", slug] }), 300); }}>Save</button>}
      </div>
    </div>
  );
}
