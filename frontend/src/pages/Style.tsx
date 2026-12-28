import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, blobUrl, upload, VERDICT, type Verdict } from "../api";
import { useJobStream } from "../useJobStream";
import OpenInBlender from "../OpenInBlender";
import { motionSince, type MotionRow } from "../motion";

type Swatch = { name: string; hex: string };
export type StyleSettings = { animate_on_twos: boolean; variable_line_thickness: boolean };
type Rules = { look: string; lighting: string; materials: string; clutter: string };
type StyleData = {
  style: { name: string; cloned_from: { project: string; title: string; revision: number } | null; palette: Swatch[]; rules: Rules;
    settings: StyleSettings };
  guide: string;
  base_models: { type: string; path: string; hash: string; preview: string | null; previewing: boolean; characters: string[];
    review: { latest_verdict: Verdict | null; latest_review: number | null; current_verdict: Verdict | null; reviewed_current: boolean; approved_current: boolean; reviews: number; waiting?: { created: string; summary: string } | null;
              /** The current version's walk, measured in its latest review, against the previous version's. */
              walk_motion?: (MotionRow & { review: number }) | null } }[];
  refs: { name: string; path: string; hash: string }[];
  clone_sources: { slug: string; title: string }[];
};
const RULES: [keyof Rules, string, string][] = [
  ["look", "Look", "e.g. flat cel shading, thick ink outlines"],
  ["lighting", "Lighting", "e.g. low-key, one practical light per room"],
  ["materials", "Materials", "e.g. matte surfaces, no chrome"],
  ["clutter", "Level of detail and clutter", "e.g. sparse sets, a few readable props"],
];

/** The project's style: your words and your references. Agents read it; Dolly never fills it in for you. */
export default function Style() {
  const { slug = "" } = useParams();
  const qc = useQueryClient();
  useJobStream(true);
  const q = useQuery({ queryKey: ["style", slug], queryFn: () => api<StyleData>(`/projects/${slug}/style/`),
    refetchInterval: (x) => (x.state.data?.base_models.some((b) => b.previewing) ? 5000 : false) });
  const set = (d: StyleData) => { qc.setQueryData(["style", slug], d); qc.invalidateQueries({ queryKey: ["prod", slug] }); };
  const [draft, setDraft] = useState<{ name: string; guide: string; rules: Rules; palette: Swatch[] } | null>(null);
  useEffect(() => { if (q.data) setDraft({ name: q.data.style.name, guide: q.data.guide, rules: q.data.style.rules, palette: q.data.style.palette }); }, [q.data]);
  const save = useMutation({ mutationFn: () => api<StyleData>(`/projects/${slug}/style/`, { method: "PUT",
    json: { guide: draft!.guide, style: { name: draft!.name, rules: draft!.rules, palette: draft!.palette } } }), onSuccess: set });
  const [baseType, setBaseType] = useState("");
  const baseFile = useRef<HTMLInputElement>(null);
  const addBase = useMutation({ mutationFn: (f: File) => { const fd = new FormData(); fd.append("type", baseType); fd.append("file", f); return upload<StyleData>(`/projects/${slug}/style/base/`, fd); },
    onSuccess: (d) => { set(d); setBaseType(""); } });
  const refFiles = useRef<HTMLInputElement>(null);
  const addRefs = useMutation({ mutationFn: (fs: FileList) => { const fd = new FormData(); Array.from(fs).forEach((f) => fd.append("files", f)); return upload<StyleData>(`/projects/${slug}/style/refs/`, fd); }, onSuccess: set });
  const remove = useMutation({ mutationFn: (path: string) => api<StyleData>(`/projects/${slug}/style/remove/`, { json: { path } }), onSuccess: set });
  const clone = useMutation({ mutationFn: (from: string) => api<StyleData>(`/projects/${slug}/style/clone/`, { json: { from } }), onSuccess: set });
  if (!q.data || !draft) return null;
  const d = q.data;
  const dirty = JSON.stringify(draft) !== JSON.stringify({ name: d.style.name, guide: d.guide, rules: d.style.rules, palette: d.style.palette });
  const err = (m: { error: unknown }) => (m.error as Error | null)?.message;
  const edit = (patch: Partial<typeof draft>) => setDraft({ ...draft, ...patch });
  return (
    <div style={{ maxWidth: 1180 }}>
      <div className="section-head">
        <div><h2>Style</h2>
          {d.style.cloned_from && <span className="mono">cloned from {d.style.cloned_from.title} @ rev {d.style.cloned_from.revision}</span>}</div>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          {d.clone_sources.length > 0 && (
            <select className="select" value="" onChange={(e) => e.target.value && window.confirm("Replace this project's style with a copy of that project's?") && clone.mutate(e.target.value)}
              aria-label="Clone style from another project">
              <option value="">Clone from another project…</option>
              {d.clone_sources.map((s) => <option key={s.slug} value={s.slug}>{s.title}</option>)}
            </select>
          )}
          <button className="btn btn-primary" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : "Save style"}</button>
        </div>
      </div>
      {(err(save) || err(clone)) && <p className="error">{err(save) || err(clone)}</p>}
      <p className="muted" style={{ marginTop: 0 }}>How environments and people look in this film, in your words. Every agent job reads this; Dolly never writes it for you.</p>

      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.3fr) minmax(0, 1fr)", gap: 40 }}>
        <section>
          <label className="label" htmlFor="style-name">NAME</label>
          <input id="style-name" className="input" value={draft.name} placeholder="e.g. Noir cel" onChange={(e) => edit({ name: e.target.value })} />
          <label className="label" htmlFor="style-guide" style={{ marginTop: 22, display: "block" }}>STYLE GUIDE</label>
          <textarea id="style-guide" className="notes" style={{ minHeight: 200 }} value={draft.guide} placeholder="Write the guide your artists (and agents) follow."
            onChange={(e) => edit({ guide: e.target.value })} />
          {RULES.map(([k, label, ph]) => (
            <div key={k} style={{ marginTop: 18 }}>
              <label className="label" htmlFor={`rule-${k}`}>{label.toUpperCase()}</label>
              <textarea id={`rule-${k}`} className="notes" value={draft.rules[k]} placeholder={ph} onChange={(e) => edit({ rules: { ...draft.rules, [k]: e.target.value } })} />
            </div>
          ))}
        </section>
        <section>
          <span className="label">PALETTE</span>
          <div style={{ display: "grid", gap: 8 }}>
            {draft.palette.map((sw, i) => (
              <div key={i} style={{ display: "grid", gridTemplateColumns: "44px 1fr 110px auto", gap: 8, alignItems: "center" }}>
                <input type="color" value={/^#[0-9A-Fa-f]{6}$/.test(sw.hex) ? sw.hex : "#000000"} aria-label={`Colour ${i + 1}`}
                  onChange={(e) => edit({ palette: draft.palette.map((x, k) => (k === i ? { ...x, hex: e.target.value.toUpperCase() } : x)) })}
                  style={{ width: 44, height: 40, border: "var(--hairline)", borderRadius: "var(--radius-input)", padding: 2, background: "var(--sheet)" }} />
                <input className="input" value={sw.name} placeholder="Name" aria-label={`Colour ${i + 1} name`}
                  onChange={(e) => edit({ palette: draft.palette.map((x, k) => (k === i ? { ...x, name: e.target.value } : x)) })} />
                <input className="input mono" value={sw.hex} aria-label={`Colour ${i + 1} hex`}
                  onChange={(e) => edit({ palette: draft.palette.map((x, k) => (k === i ? { ...x, hex: e.target.value } : x)) })} />
                <button className="btn btn-text" onClick={() => edit({ palette: draft.palette.filter((_, k) => k !== i) })} aria-label={`Remove colour ${i + 1}`}>Remove</button>
              </div>
            ))}
            <button className="btn" style={{ justifySelf: "start" }} onClick={() => edit({ palette: [...draft.palette, { name: "", hex: "#808080" }] })}>Add colour</button>
          </div>

          <span className="label" style={{ marginTop: 36, display: "block" }}>REFERENCE IMAGES</span>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))", gap: 10 }}>
            {d.refs.map((r) => (
              <figure key={r.path} style={{ margin: 0 }}>
                <img src={blobUrl(slug, r.hash)} alt={r.name} style={{ width: "100%", aspectRatio: "1", objectFit: "cover", borderRadius: "var(--radius-view)", border: "var(--hairline)" }} />
                <figcaption style={{ display: "flex", justifyContent: "space-between", gap: 6, fontSize: 12 }}>
                  <span className="mono" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.name}</span>
                  <button className="btn btn-text" style={{ minHeight: 0, padding: 0, fontSize: 12 }} onClick={() => remove.mutate(r.path)}>Remove</button>
                </figcaption>
              </figure>
            ))}
          </div>
          <input ref={refFiles} type="file" accept="image/png,image/jpeg,image/webp" multiple hidden onChange={(e) => e.target.files?.length && addRefs.mutate(e.target.files)} />
          <button className="btn" style={{ marginTop: 10 }} disabled={addRefs.isPending} onClick={() => refFiles.current?.click()}>{addRefs.isPending ? "Uploading…" : "Add images"}</button>
          {err(addRefs) && <p className="error" style={{ fontSize: 13 }}>{err(addRefs)}</p>}
        </section>
      </div>

      <LookSettings slug={slug} settings={d.style.settings} onSaved={set} />

      <section style={{ marginTop: 48 }}>
        <div className="section-head"><h3>Base models</h3><span className="mono">characters are created from these, and copy them</span></div>
        <div className="grid-cards">
          {d.base_models.map((b) => (
            <div key={b.path} className="panel card" style={{ padding: 16, gap: 10 }}>
              {b.preview ? <img src={blobUrl(slug, b.preview)} alt={`${b.type} base model`} style={{ width: "100%", aspectRatio: "4 / 5", objectFit: "cover", borderRadius: "var(--radius-view)", border: "var(--hairline)" }} />
                : <div style={{ width: "100%", aspectRatio: "4 / 5", borderRadius: "var(--radius-view)", border: "var(--hairline)", display: "grid", placeItems: "center", background: "var(--paper)" }}>
                    <span className="muted" style={{ fontSize: 14 }}>{b.previewing ? "Rendering a preview…" : "No preview"}</span></div>}
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                <h3 style={{ fontSize: 20 }}>{b.type}</h3>
                <Link className="btn btn-text" to={`base/${b.type}`}>Review</Link>
                <OpenInBlender slug={slug} path={b.path} label="Open" />
                <button className="btn btn-text" onClick={() => window.confirm(`Remove the ${b.type} base model? Characters made from it keep their copy.`) && remove.mutate(b.path)}>Remove</button>
              </div>
              <BaseStatus r={b.review} />
              <span className="muted" style={{ fontSize: 13 }}>{b.characters.length ? `Used by ${b.characters.join(", ")}` : "No characters made from it yet"}</span>
            </div>
          ))}
          <div className="panel" style={{ padding: 16, display: "grid", gap: 10, alignContent: "start" }}>
            <span className="label" style={{ margin: 0 }}>ADD A BASE MODEL</span>
            <input className="input" value={baseType} placeholder="Name, e.g. adult" onChange={(e) => setBaseType(e.target.value)} aria-label="Base model name" />
            <input ref={baseFile} type="file" accept=".blend" hidden onChange={(e) => e.target.files?.[0] && addBase.mutate(e.target.files[0])} />
            <button className="btn" disabled={!baseType.trim() || addBase.isPending} onClick={() => baseFile.current?.click()}>{addBase.isPending ? "Uploading…" : "Choose .blend…"}</button>
            <span className="muted" style={{ fontSize: 13 }}>Uploading a new version under the same name marks the characters made from it as “base updated”, so you can rebase them.</span>
            {err(addBase) && <p className="error" style={{ fontSize: 13 }}>{err(addBase)}</p>}
          </div>
        </div>
      </section>
    </div>
  );
}

/** The base model's review state: its latest verdict, and whether the current version is reviewed and approved. */
function BaseStatus({ r }: { r: StyleData["base_models"][number]["review"] }) {
  const w = r.waiting;
  const latest = w && <span style={{ fontSize: 13, display: "block", marginTop: 4 }}><span className="dot" style={{ display: "inline-block", marginRight: 6 }} />
    Latest: {new Date(w.created).toLocaleDateString(undefined, { month: "short", day: "numeric" })} · {w.summary} <span className="muted">· waiting for you</span></span>;
  if (!r.reviews) return <span><span className="muted" style={{ fontSize: 13 }}>Not reviewed yet</span>{latest}</span>;
  return (
    <span>
    <span style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", fontSize: 13 }}>
      {r.approved_current ? <span className="chip"><span className="dot ink" />Approved</span>
        : <span className="chip mist">{r.reviewed_current ? "Not approved" : "This version not reviewed"}</span>}
      <span className="muted">{r.reviewed_current ? `Verdict: ${VERDICT[r.current_verdict!]}` : `Last review: ${VERDICT[r.latest_verdict!]}`}</span>
    </span>
    {r.walk_motion && <span className="muted" style={{ fontSize: 13, display: "block", marginTop: 4 }}
      title={[...r.walk_motion.fixed.map((t) => `Fixed: ${t}`), ...r.walk_motion.new.map((t) => `New: ${t}`)].join("\n") || r.walk_motion.headline || undefined}>
      Walk · {motionSince(r.walk_motion)}</span>}
    {latest}
    </span>
  );
}

const SWITCHES: [keyof StyleSettings, string, string][] = [
  ["animate_on_twos", "Animate on twos", "Hold each pose for two frames, like hand-drawn animation. The default for Render's checkbox; agents read it."],
  ["variable_line_thickness", "Variable line thickness", "Outlines thicken and thin like an inked line. Agents read it."],
];

/** The look's switches (VISION.md: animate on twos, variable line thickness), both off by default. Each saves as a revision. */
function LookSettings({ slug, settings, onSaved }: { slug: string; settings: StyleSettings; onSaved: (d: StyleData) => void }) {
  const m = useMutation({ mutationFn: (patch: Partial<StyleSettings>) => api<StyleData>(`/projects/${slug}/style/`, { method: "PUT", json: { style: { settings: patch } } }),
    onSuccess: onSaved });
  return (
    <section style={{ marginTop: 48 }}>
      <div className="section-head"><h3>Look settings</h3><span className="mono">saved as you change them</span></div>
      <div style={{ display: "grid", gap: 14, maxWidth: 760 }}>
        {SWITCHES.map(([k, label, help]) => (
          <label key={k} style={{ display: "flex", gap: 12, alignItems: "flex-start", fontSize: 15 }}>
            <input type="checkbox" style={{ marginTop: 4 }} checked={settings[k]} disabled={m.isPending} onChange={(e) => m.mutate({ [k]: e.target.checked })} />
            <span><span style={{ color: "var(--ink)", fontWeight: 500 }}>{label}</span><br /><span className="muted" style={{ fontSize: 14 }}>{help}</span></span>
          </label>
        ))}
      </div>
      <p className="muted" style={{ fontSize: 13, marginBottom: 0 }}>Animate on twos applies to shot renders (every other frame is rendered and held for two; the sound is untouched). Variable line thickness is recorded and agents read it, but the cel outlines don't use it yet: how much the lines should vary is a look decision still to make.</p>
      {(m.error as Error | null) && <p className="error">{(m.error as Error).message}</p>}
    </section>
  );
}
