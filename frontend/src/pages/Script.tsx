import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, upload, type DiffOp, type ScreenplayImport, type ScriptScene } from "../api";
import { TakeCircle } from "../doodles";
import ScrivenerSync from "../ScrivenerSync";
import { ago } from "../time";

type Tab = "screenplay" | "check";
const TABS: [Tab, string][] = [["screenplay", "Screenplay"], ["check", "Check"]];

export function useScreenplay(slug: string) {
  return useQuery({ queryKey: ["screenplay", slug],
    queryFn: async () => (await api<ScreenplayImport | undefined>(`/projects/${slug}/screenplay/`)) ?? null });
}

export const sceneLabel = (s: ScriptScene) => `${s.order + 1}. ${s.location || s.heading || "Opening"}${s.time_of_day ? ` · ${s.time_of_day.toLowerCase()}` : ""}`;

export default function Script() {
  const { slug = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "screenplay";
  const sp = useScreenplay(slug);
  return (
    <div>
      <div className="section-head">
        <div style={{ display: "flex", alignItems: "baseline", gap: 28 }}>
          <h2>Script</h2>
          <div className="tabs" role="tablist">
            {TABS.map(([k, label]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""}
                onClick={() => setParams(k === "screenplay" ? {} : { tab: k })}>
                {tab === k && <TakeCircle />}<span style={{ position: "relative" }}>{label}</span>
              </button>
            ))}
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          {sp.data?.source?.endsWith(".scriv") && <ScrivenerSync slug={slug} source={sp.data.source} />}
          <ImportButton slug={slug} current={sp.data ?? null} />
        </div>
      </div>
      {sp.isLoading ? null : sp.isError ? <p className="error">{(sp.error as Error).message}</p> : !sp.data ? <Empty /> :
        tab === "screenplay" ? <Reader sp={sp.data} /> : <Check slug={slug} />}
    </div>
  );
}

function Empty() {
  return (
    <div style={{ maxWidth: 560 }}>
      <h3 style={{ marginBottom: 12 }}>No screenplay yet</h3>
      <p className="muted">Import from Scrivener: use the .scriv that's already in this project's files, or upload a
        .scriv folder from your Mac. Dolly reads it; the only thing it ever writes back is a formatting fix you approve, when
        you press Save to Scrivener.</p>
    </div>
  );
}

function ImportButton({ slug, current }: { slug: string; current: ScreenplayImport | null }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<string>("");
  const folder = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { folder.current?.setAttribute("webkitdirectory", ""); }, []);
  useEffect(() => {                                         // close the menu on an outside click or Escape
    if (!open) return;
    const click = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", click); document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", click); document.removeEventListener("keydown", key); };
  }, [open]);
  const done = (imp: ScreenplayImport) => {
    qc.setQueryData(["screenplay", slug], imp);
    qc.invalidateQueries({ queryKey: ["project", slug] });
    qc.invalidateQueries({ queryKey: ["revisions", slug] });
    const s = imp.summary;
    setResult(s.added + s.changed + s.removed + s.unchanged === 0 || imp.scenes.every((x) => x.change === "first")
      ? `Imported ${s.scenes} scenes`
      : [s.changed && `${s.changed} changed`, s.added && `${s.added} new`, s.removed && `${s.removed} removed`,
         `${s.unchanged} unchanged`].filter(Boolean).join(" · "));
    setOpen(false);
  };
  const fromProject = useMutation({ mutationFn: () => api<ScreenplayImport>(`/projects/${slug}/screenplay/import/`, { json: { source: "project" } }), onSuccess: done });
  const fromFolder = useMutation({
    mutationFn: (files: FileList) => {
      const form = new FormData();
      for (const f of Array.from(files)) {
        if (f.name === ".DS_Store") continue;
        form.append("files", f); form.append("paths", (f as File & { webkitRelativePath: string }).webkitRelativePath);
      }
      return upload<ScreenplayImport>(`/projects/${slug}/screenplay/import/`, form);
    },
    onSuccess: done,
  });
  const busy = fromProject.isPending || fromFolder.isPending;
  const error = (fromProject.error ?? fromFolder.error) as Error | null;
  return (
    <div ref={box} style={{ position: "relative", display: "flex", alignItems: "center", gap: 12 }}>
      {current && (
        <span className="mono" title={new Date(current.created).toLocaleString()}>
          {result || `from ${current.source} · ${ago(current.created)}`}
        </span>
      )}
      {current && <a className="btn btn-text" href={`/api/projects/${slug}/screenplay/fountain/`}>Fountain</a>}
      <button className="btn btn-primary" disabled={busy} onClick={() => setOpen((o) => !o)}>
        {busy ? "Importing" : "Import from Scrivener"}
      </button>
      {open && (
        <div className="panel menu">
          <button onClick={() => fromProject.mutate()}>Use the project's .scriv<small>Re-read the Scrivener project already in Dolly</small></button>
          <button onClick={() => folder.current?.click()}>Upload a .scriv folder…<small>Pick the .scriv package from your Mac</small></button>
          {error && <p className="error" style={{ margin: 12 }}>{error.message}</p>}
        </div>
      )}
      <input ref={folder} type="file" multiple hidden onChange={(e) => e.target.files?.length && fromFolder.mutate(e.target.files)} />
    </div>
  );
}

function ChangeDot({ s }: { s: ScriptScene }) {
  if (s.change === "changed") return <span className="dot" title="Changed in the last import" />;
  if (s.change === "added") return <span className="dot hollow" title="New in the last import" />;
  return <span />;
}

function Reader({ sp }: { sp: ScreenplayImport }) {
  const [sel, setSel] = useState(0);
  const [showChanges, setShowChanges] = useState(true);
  const refs = useRef<(HTMLDivElement | null)[]>([]);
  const go = (i: number) => { setSel(i); refs.current[i]?.scrollIntoView({ behavior: "smooth", block: "start" }); };
  return (
    <div className="script-layout">
      <nav className="scene-list" aria-label="Scenes">
        <span className="label">{sp.summary.scenes} SCENES · {sp.summary.elements} ELEMENTS</span>
        {sp.scenes.map((s, i) => (
          <button key={s.id} className={"scene-item" + (sel === i ? " on" : "")} onClick={() => go(i)}>
            <span className="n">{i + 1}</span>
            <span>{s.location || s.heading || "Opening"}<span className="muted" style={{ fontWeight: 400 }}>{s.time_of_day ? ` · ${s.time_of_day.toLowerCase()}` : ""}</span></span>
            <ChangeDot s={s} />
          </button>
        ))}
        {sp.removed.length > 0 && <>
          <span className="label" style={{ marginTop: 20 }}>REMOVED IN THIS IMPORT</span>
          {sp.removed.map((r) => <div key={r.id} className="scene-item del" style={{ cursor: "default" }}>
            <span className="n">{r.previous_order + 1}</span><span className="muted" style={{ textDecoration: "line-through" }}>{r.heading}</span><span />
          </div>)}
        </>}
        {sp.scenes.some((s) => s.change === "changed") && (
          <label style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 16, fontSize: 14 }}>
            <input type="checkbox" checked={showChanges} onChange={(e) => setShowChanges(e.target.checked)} /> Show what changed
          </label>
        )}
      </nav>
      <article className="page">
        {sp.scenes.map((s, i) => (
          <div key={s.id} ref={(el) => (refs.current[i] = el)} style={{ scrollMarginTop: 24 }}>
            {s.change === "changed" && showChanges ? <DiffView ops={s.diff} /> : s.elements.map((e, j) => (
              <div key={j}>
                <p className={`el ${e.type}`}>{e.text}</p>
                {e.lint.map((l) => <p key={l} className="lint-note">{l}</p>)}
              </div>
            ))}
          </div>
        ))}
      </article>
    </div>
  );
}

function DiffView({ ops }: { ops: DiffOp[] }) {
  return <>{ops.map((o, i) => (
    <div key={i}>
      {(o.op === "delete" || o.op === "replace") && o.old.map((e, j) => <p key={"d" + j} className={`el ${e.type} del`}>{e.text}</p>)}
      {o.new.map((e, j) => <p key={"n" + j} className={`el ${e.type}${o.op === "equal" ? "" : " ins"}`}>{e.text}</p>)}
    </div>
  ))}</>;
}

type Issue = { id: string; kind: string; scene: number | null; scene_id: string | null; element: number | null; message: string;
  before: { type: string; text: string } | null; fix: { type: string; text: string } | null; state: "open" | "approved" | "saved" | "info";
  group?: string };
type CheckData = { issues: Issue[]; approved: { issue_id: string; stale: boolean; before: { type: string; text: string }; after: { type: string; text: string } }[];
  saved: { issue_id: string; after: string; revision: number }[]; scrivener_path: string; source: string };
const TYPE: Record<string, string> = { scene_heading: "scene heading", action: "action", shot: "shot", character: "character cue",
  dialogue: "dialogue", parenthetical: "parenthetical", transition: "transition" };

/** The script doctor: formatting and consistency only. It never comments on or changes the writing. */
function Check({ slug }: { slug: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["check", slug], queryFn: () => api<CheckData>(`/projects/${slug}/screenplay/check/`) });
  const set = (d: CheckData) => qc.setQueryData(["check", slug], d);
  const approve = useMutation({ mutationFn: (id: string) => api<CheckData>(`/projects/${slug}/screenplay/fixes/`, { json: { issue_id: id } }), onSuccess: set });
  const undo = useMutation({ mutationFn: (id: string) => api<CheckData>(`/projects/${slug}/screenplay/fixes/${id}/`, { method: "DELETE" }), onSuccess: set });
  // "Approve all like this": one button per group of the same fix, with an undo for the whole batch
  const [batch, setBatch] = useState<{ id: string; n: number; label: string } | null>(null);
  const approveGroup = useMutation({ mutationFn: (g: { group: string; label: string }) =>
    api<CheckData & { batch: string; approved: number }>(`/projects/${slug}/screenplay/fixes/group/`, { json: { group: g.group } }),
    onSuccess: (d, g) => { set(d); setBatch({ id: d.batch, n: d.approved, label: g.label }); } });
  const undoGroup = useMutation({ mutationFn: (id: string) => api<CheckData>(`/projects/${slug}/screenplay/fixes/batch/${id}/`, { method: "DELETE" }),
    onSuccess: (d) => { set(d); setBatch(null); } });
  const [path, setPath] = useState<string | null>(null);
  const savePath = useMutation({ mutationFn: () => api(`/projects/${slug}/screenplay/scrivener-path/`, { method: "PUT", json: { path: path ?? "" } }),
    onSuccess: () => { setPath(null); qc.invalidateQueries({ queryKey: ["check", slug] }); } });
  const save = useMutation({ mutationFn: () => api<{ revision: number; fixes: number; local: string | null }>(`/projects/${slug}/screenplay/save-to-scrivener/`, { json: {} }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["check", slug] }); qc.invalidateQueries({ queryKey: ["screenplay", slug] }); } });
  if (!q.data) return null;
  const d = q.data;
  const fixes = d.issues.filter((i) => i.fix);
  const groups = Object.values(fixes.filter((i) => i.state === "open" && i.group).reduce<Record<string, { group: string; issues: Issue[] }>>((acc, i) => {
    (acc[i.group!] ??= { group: i.group!, issues: [] }).issues.push(i); return acc; }, {})).filter((g) => g.issues.length > 1);
  const groupLabel = (i: Issue) => {
    if (i.kind === "cue_spelling") return `spelling ${i.group!.split(":").pop()!.replace(">", " → ")}`;
    const what = i.message.split(".")[0].replace(/^(A|An) /, "").replace(/^Reads like /, "");
    return `${what.charAt(0).toLowerCase()}${what.slice(1)} → ${TYPE[i.fix!.type] ?? i.fix!.type}`;
  };
  const look = d.issues.filter((i) => !i.fix && i.kind === "heading");
  const missing = d.issues.filter((i) => i.kind.startsWith("missing"));
  const waiting = d.approved.length;
  const err = (m: { error: unknown }) => (m.error as Error | null)?.message;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 360px", gap: 40, maxWidth: 1240 }}>
      <div>
        <p className="muted" style={{ marginTop: 0 }}>Formatting and consistency only. Dolly never changes your words, and never comments on story,
          dialogue or structure. Approve a fix and it waits here until you press Save to Scrivener.</p>
        <h3 style={{ margin: "24px 0 8px" }}>Formatting fixes <span className="muted" style={{ fontSize: 16 }}>{fixes.length}</span></h3>
        {fixes.length === 0 && <p className="muted">Nothing to fix.</p>}
        {batch && (
          <div className="group-fix" role="status">
            <span>Approved {batch.n} more like this: {batch.label}.</span>
            <button className="btn btn-text" disabled={undoGroup.isPending} onClick={() => undoGroup.mutate(batch.id)}>Undo all {batch.n}</button>
          </div>
        )}
        {groups.map((g) => (
          <div key={g.group} className="group-fix">
            <span><span className="mono" style={{ color: "var(--ink)" }}>{g.issues.length} ×</span> {groupLabel(g.issues[0])}
              <span className="muted" style={{ fontSize: 13 }}> · scenes {Array.from(new Set(g.issues.map((i) => (i.scene ?? 0) + 1))).join(", ")}</span></span>
            <button className="btn btn-secondary btn-small" disabled={approveGroup.isPending}
              onClick={() => approveGroup.mutate({ group: g.group, label: groupLabel(g.issues[0]) })}>Approve all {g.issues.length} like this</button>
          </div>
        ))}
        <table className="table"><tbody>
          {fixes.map((i) => (
            <tr key={i.id}>
              <td className="mono" style={{ verticalAlign: "top", width: 70 }}>scene {(i.scene ?? 0) + 1}</td>
              <td style={{ whiteSpace: "normal" }}>
                <div style={{ color: "var(--ink)" }}>{i.before?.text}</div>
                <div className="muted" style={{ fontSize: 13 }}>{i.message}</div>
                <div className="mono" style={{ fontSize: 12, marginTop: 4 }}>
                  {TYPE[i.before!.type] ?? i.before!.type} → {TYPE[i.fix!.type] ?? i.fix!.type}{i.fix!.text !== i.before!.text ? ` · “${i.fix!.text}”` : ""}</div>
              </td>
              <td style={{ textAlign: "right", verticalAlign: "top", width: 150 }}>
                {i.state === "approved" ? <button className="btn" onClick={() => undo.mutate(i.id)}>Undo</button>
                  : <button className="btn" onClick={() => approve.mutate(i.id)} disabled={approve.isPending}>Approve</button>}
              </td>
            </tr>
          ))}
        </tbody></table>
        {(err(approve) || err(undo) || err(approveGroup) || err(undoGroup)) && <p className="error">{err(approve) || err(undo) || err(approveGroup) || err(undoGroup)}</p>}
        {look.length > 0 && <>
          <h3 style={{ margin: "36px 0 8px" }}>To look at in Scrivener <span className="muted" style={{ fontSize: 16 }}>{look.length}</span></h3>
          <p className="muted" style={{ fontSize: 14, marginTop: 0 }}>Dolly can't tell what you meant, so these are only listed.</p>
          <table className="table"><tbody>{look.map((i) => (
            <tr key={i.id}><td className="mono" style={{ width: 70 }}>scene {(i.scene ?? 0) + 1}</td>
              <td style={{ whiteSpace: "normal" }}><div style={{ color: "var(--ink)" }}>{i.before?.text}</div><div className="muted" style={{ fontSize: 13 }}>{i.message}</div></td></tr>
          ))}</tbody></table>
        </>}
        {missing.length > 0 && <>
          <h3 style={{ margin: "36px 0 8px" }}>Missing in Dolly <span className="muted" style={{ fontSize: 16 }}>{missing.length}</span></h3>
          <p className="muted" style={{ fontSize: 14, marginTop: 0 }}>The script needs these before their shots can be created.</p>
          <table className="table"><tbody>{missing.map((i) => (
            <tr key={i.id}><td className="mono" style={{ width: 70 }}>scene {(i.scene ?? 0) + 1}</td><td style={{ whiteSpace: "normal" }}>{i.message}</td>
              <td style={{ textAlign: "right" }}><Link to={`../${i.kind === "missing_set" ? "sets" : "characters"}`}>{i.kind === "missing_set" ? "Sets" : "Characters"} →</Link></td></tr>
          ))}</tbody></table>
        </>}
      </div>
      <aside className="panel" style={{ padding: 20, alignSelf: "start", position: "sticky", top: 24 }}>
        <span className="label">SAVE TO SCRIVENER</span>
        <p style={{ margin: "6px 0 14px" }}>{waiting ? `${waiting} approved fix${waiting === 1 ? "" : "es"}, not yet in Scrivener` : "No approved fixes waiting."}</p>
        {d.approved.some((a) => a.stale) && <p className="error" style={{ fontSize: 13 }}>Some approved fixes are on lines that changed since; import again.</p>}
        <label className="mono" style={{ display: "block", marginBottom: 6 }}>Your .scriv on this Mac</label>
        <input className="input" value={path ?? d.scrivener_path} placeholder={`/Users/…/${d.source}`} onChange={(e) => setPath(e.target.value)} aria-label="Scrivener project path" />
        {path !== null && path !== d.scrivener_path && <button className="btn" style={{ marginTop: 8 }} onClick={() => savePath.mutate()}>Use this path</button>}
        {err(savePath) && <p className="error" style={{ fontSize: 13 }}>{err(savePath)}</p>}
        <p className="muted" style={{ fontSize: 13 }}>{d.scrivener_path
          ? "Saving writes only the fixed lines into this .scriv (close it in Scrivener first). Every other byte stays as it is, and Dolly keeps the previous version."
          : "Without a path, fixes are saved to Dolly's copy of the script only."}</p>
        <button className="btn btn-primary" style={{ width: "100%" }} disabled={!waiting || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? "Saving…" : "Save to Scrivener"}</button>
        {err(save) && <p className="error" style={{ fontSize: 13 }}>{err(save)}</p>}
        {save.data && <p className="muted" style={{ fontSize: 13 }}>Saved {save.data.fixes} fix{save.data.fixes === 1 ? "" : "es"}{save.data.local ? " to your .scriv" : ""} (revision {save.data.revision}); the script was re-imported.</p>}
      </aside>
    </div>
  );
}
