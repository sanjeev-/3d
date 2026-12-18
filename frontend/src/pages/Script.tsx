import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams, useSearchParams } from "react-router-dom";
import { api, upload, type BeatSheet, type DiffOp, type Frameworks, type ScreenplayImport, type ScriptScene } from "../api";
import { TakeCircle } from "../doodles";
import { ago } from "../time";

type Tab = "screenplay" | "beats" | "notes";
const TABS: [Tab, string][] = [["screenplay", "Screenplay"], ["beats", "Beat sheet"], ["notes", "Notes"]];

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
        <ImportButton slug={slug} current={sp.data ?? null} />
      </div>
      {sp.isLoading ? null : sp.isError ? <p className="error">{(sp.error as Error).message}</p> : !sp.data ? <Empty /> :
        tab === "screenplay" ? <Reader sp={sp.data} /> :
        tab === "beats" ? <Beats slug={slug} sp={sp.data} /> : <Notes sp={sp.data} />}
    </div>
  );
}

function Empty() {
  return (
    <div style={{ maxWidth: 560 }}>
      <h3 style={{ marginBottom: 12 }}>No screenplay yet</h3>
      <p className="muted">Import from Scrivener: use the .scriv that's already in this project's files, or upload a
        .scriv folder from your Mac. Dolly only reads it; your Scrivener project isn't changed.</p>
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

function Beats({ slug, sp }: { slug: string; sp: ScreenplayImport }) {
  const qc = useQueryClient();
  const sheet = useQuery({ queryKey: ["beats", slug], queryFn: () => api<BeatSheet>(`/projects/${slug}/beats/`) });
  const fws = useQuery({ queryKey: ["frameworks"], queryFn: () => api<Frameworks>("/beat-frameworks/"), staleTime: Infinity });
  const [draft, setDraft] = useState<BeatSheet | null>(null);
  useEffect(() => { if (sheet.data) setDraft(sheet.data); }, [sheet.data]);
  const save = useMutation({
    mutationFn: (b: Partial<BeatSheet>) => api<BeatSheet>(`/projects/${slug}/beats/`, { method: "PUT", json: b }),
    onSuccess: (b) => { qc.setQueryData(["beats", slug], b); setDraft(b); },
  });
  const byId = useMemo(() => new Map(sp.scenes.map((s) => [s.id, s])), [sp]);
  if (!draft || !fws.data) return null;
  const dirty = JSON.stringify(draft) !== JSON.stringify(sheet.data);
  const setBeat = (i: number, patch: Partial<BeatSheet["beats"][number]>) =>
    setDraft({ ...draft, beats: draft.beats.map((b, j) => (j === i ? { ...b, ...patch } : b)) });
  return (
    <div style={{ maxWidth: 980 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 24 }}>
        <label style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <span className="label" style={{ margin: 0 }}>FRAMEWORK</span>
          <select className="select" value={draft.framework} onChange={(e) => {
            if (!dirty || confirm("Switch framework? Unsaved beat notes will be lost.")) save.mutate({ framework: e.target.value });
          }}>
            {Object.entries(fws.data).map(([k, f]) => <option key={k} value={k}>{f.name}</option>)}
          </select>
        </label>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          {sheet.data?.updated && <span className="mono">saved {ago(sheet.data.updated)}</span>}
          <button className="btn btn-primary" disabled={!dirty || save.isPending} onClick={() => save.mutate(draft)}>Save beats</button>
        </div>
      </div>
      {draft.beats.map((b, i) => (
        <section key={b.key + i} style={{ display: "grid", gridTemplateColumns: "220px 1fr", gap: 24, padding: "20px 0", borderTop: "var(--hairline)" }}>
          <div><h3 style={{ fontSize: 20 }}>{b.name}</h3><p className="muted" style={{ fontSize: 14, margin: "6px 0 0" }}>{b.description}</p></div>
          <div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
              {b.scenes.map((id) => (
                <span key={id} className="chip">{byId.get(id) ? sceneLabel(byId.get(id)!) : "scene no longer in the script"}
                  <button className="btn-text" style={{ border: 0, background: "none", cursor: "pointer", padding: 0 }}
                    aria-label="Remove scene" onClick={() => setBeat(i, { scenes: b.scenes.filter((x) => x !== id) })}>×</button>
                </span>
              ))}
              <select className="select" value="" onChange={(e) => e.target.value && setBeat(i, { scenes: [...b.scenes, e.target.value] })}>
                <option value="">Add a scene…</option>
                {sp.scenes.filter((s) => !b.scenes.includes(s.id)).map((s) => <option key={s.id} value={s.id}>{sceneLabel(s)}</option>)}
              </select>
            </div>
            <textarea className="notes" placeholder="Notes" value={b.notes} onChange={(e) => setBeat(i, { notes: e.target.value })} />
          </div>
        </section>
      ))}
    </div>
  );
}

function Notes({ sp }: { sp: ScreenplayImport }) {
  const lint = sp.scenes.flatMap((s) => s.elements.filter((e) => e.lint.length).map((e) => ({ s, e })));
  return (
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 48, maxWidth: 1100 }}>
      <section>
        <h3 style={{ marginBottom: 12 }}>Characters</h3>
        <p className="muted" style={{ fontSize: 14, marginTop: 0 }}>From character cues. The Characters view checks these against the project's characters.</p>
        <table className="table"><tbody>
          {sp.characters.map((c) => <tr key={c.name}><td style={{ color: "var(--ink)", fontWeight: 500 }}>{c.name}</td>
            <td className="mono" style={{ textAlign: "right" }}>{c.scenes.length} scene{c.scenes.length === 1 ? "" : "s"} · {c.scenes.map((n) => n + 1).join(", ")}</td></tr>)}
        </tbody></table>
        <h3 style={{ margin: "40px 0 12px" }}>Locations</h3>
        <table className="table"><tbody>
          {sp.locations.map((l) => <tr key={l.name}><td style={{ color: "var(--ink)", fontWeight: 500 }}>{l.name}</td>
            <td className="mono" style={{ textAlign: "right" }}>scenes {l.scenes.map((n) => n + 1).join(", ")}</td></tr>)}
        </tbody></table>
      </section>
      <section>
        <h3 style={{ marginBottom: 12 }}>Formatting to check</h3>
        <p className="muted" style={{ fontSize: 14, marginTop: 0 }}>Lines whose Scrivener formatting may not be what you meant. Fix them in Scrivener, then import again.</p>
        {lint.length === 0 && <p className="muted">Nothing to check.</p>}
        <table className="table"><tbody>
          {lint.map(({ s, e }, i) => <tr key={i}>
            <td className="mono">scene {s.order + 1}</td>
            <td style={{ whiteSpace: "normal" }}><div style={{ color: "var(--ink)" }}>{e.text}</div><div className="muted" style={{ fontSize: 13 }}>{e.lint.join("; ")}</div></td>
          </tr>)}
        </tbody></table>
        <p className="muted" style={{ fontSize: 14, marginTop: 32 }}>Theme analysis, structure and story notes come with the script doctor (phase 8).</p>
      </section>
    </div>
  );
}
