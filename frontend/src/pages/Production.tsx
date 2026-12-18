import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, blobUrl, type Job, type ProdItem, type ProdList } from "../api";
import Review from "../Review";
import { useJobStream } from "../useJobStream";

type Area = "characters" | "sets";
// Blender work runs through agent harnesses only
const AGENTS = {
  claude_code: { label: "Claude Code", model: "" },
  codex: { label: "Codex (OpenAI)", model: "gpt-6.3-astra" },
};
const WORDS = {
  characters: { title: "Characters", one: "character", cross: "character cues", missing: "In the script, no character yet", unused: "Not in the script", update: "Update character" },
  sets: { title: "Sets", one: "set", cross: "scene headings", missing: "In the script, no set yet", unused: "Not in the script", update: "Update set" },
};

export function useProd(slug: string, area: Area) {
  return useQuery({ queryKey: ["prod", slug, area], queryFn: () => api<ProdList>(`/projects/${slug}/${area}/`), refetchInterval: 20_000 });
}

function Preview({ slug, item, area, large = false }: { slug: string; item: ProdItem; area: Area; large?: boolean }) {
  const qc = useQueryClient();
  const render = useMutation({
    mutationFn: () => api<Job>(`/projects/${slug}/${area}/${item.slug}/preview/`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["prod", slug, area] }),
  });
  const rendering = item.jobs.some((j) => j.type === "derive.preview") || render.isPending;
  const ratio = area === "sets" ? "16 / 9" : "4 / 5";
  if (item.preview) return <img src={blobUrl(slug, item.preview)} alt={`${item.name} preview`}
    style={{ width: "100%", aspectRatio: ratio, objectFit: "cover", borderRadius: "var(--radius-view)", border: "var(--hairline)", display: "block", background: "#3d3d3d" }} />;
  return (
    <div style={{ width: "100%", aspectRatio: ratio, borderRadius: "var(--radius-view)", border: "var(--hairline)", background: "var(--paper)",
      display: "grid", placeItems: "center", textAlign: "center", padding: 16 }}>
      {!item.blend ? <span className="muted" style={{ fontSize: 14 }}>No .blend yet: spec only</span>
        : rendering ? <span className="muted" style={{ fontSize: 14 }}>Rendering a preview…<br /><span className="mono">first render takes ~2 min</span></span>
        : <button className="btn btn-secondary btn-small" onClick={(e) => { e.preventDefault(); render.mutate(); }}>Render preview</button>}
      {large && render.error && <p className="error">{(render.error as Error).message}</p>}
    </div>
  );
}

export function ProductionList({ area }: { area: Area }) {
  const { slug = "" } = useParams();
  const w = WORDS[area];
  const qc = useQueryClient();
  const list = useProd(slug, area);
  useJobStream(true);
  const add = useMutation({
    mutationFn: (name: string) => api(`/projects/${slug}/${area}/`, { json: { name } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["prod", slug, area] }),
  });
  const d = list.data;
  return (
    <div>
      <div className="section-head"><h2>{w.title}</h2>
        <span className="mono">{d ? `${d.items.length} in this project${d.script.imported ? ` · checked against ${w.cross}` : ""}` : ""}</span></div>
      {list.isError && <p className="error">{(list.error as Error).message}</p>}
      {area === "characters" && d && (
        <section style={{ marginBottom: 48 }}>
          <span className="label">BASE MODELS</span>
          {d.base_models.length ? <p>{d.base_models.join(", ")}</p> :
            <p className="muted" style={{ fontSize: 14, marginTop: 0 }}>None yet. Base models belong to the project's style (the Style view, phase 9); "Create from base" and "Rebase" arrive with them.</p>}
        </section>
      )}
      <div className="grid-cards" style={{ gridTemplateColumns: area === "sets" ? "repeat(auto-fill, minmax(360px, 1fr))" : undefined }}>
        {d?.items.map((it) => (
          <Link key={it.slug} to={it.slug} className="panel card" style={{ padding: 16, gap: 12 }}>
            <Preview slug={slug} item={it} area={area} />
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <h3 style={{ fontSize: 20 }}>{it.name}</h3>
              {it.pending_changes > 0 && <span className="chip"><span className="dot" />{it.pending_changes} to review</span>}
            </div>
            <span className="muted" style={{ fontSize: 14 }}>
              {it.in_script ? `In scenes ${it.in_script.scenes.map((n) => n + 1).join(", ")}` : d.script.imported ? w.unused : "Import the script to cross-check"}
              {it.jobs.some((j) => j.type.startsWith("agent.") && (j.status === "running" || j.status === "queued")) ? " · agent working" : ""}
            </span>
          </Link>
        ))}
      </div>
      {d?.script.imported && !!d.script.missing?.length && (
        <section style={{ marginTop: 56 }}>
          <div className="section-head"><h3>{w.missing}</h3><span className="mono">from {d.script.source}</span></div>
          <table className="table"><tbody>
            {d.script.missing.map((m) => (
              <tr key={m.name}>
                <td style={{ color: "var(--ink)", fontWeight: 500 }}>{m.name}</td>
                <td className="mono">scene{m.scenes.length === 1 ? "" : "s"} {m.scenes.map((n) => n + 1).join(", ")}</td>
                <td style={{ textAlign: "right" }}>
                  <button className="btn btn-text" disabled={add.isPending} onClick={() => add.mutate(m.name)}>Add {w.one}</button>
                </td>
              </tr>
            ))}
          </tbody></table>
          <p className="muted" style={{ fontSize: 14 }}>Adding creates the {w.one}'s spec. Its Blender file comes later (from a base model, or added in Blender).</p>
        </section>
      )}
      {d && !d.script.imported && <p className="muted" style={{ marginTop: 40 }}>Import the screenplay (Script → Import from Scrivener) to see which {w.one}s the script needs.</p>}
    </div>
  );
}

export function ProductionDetail({ area }: { area: Area }) {
  const { slug = "", item = "" } = useParams();
  const w = WORDS[area];
  const qc = useQueryClient();
  const list = useProd(slug, area);
  useJobStream(true);
  const it = list.data?.items.find((i) => i.slug === item);
  const fields = list.data?.spec_fields ?? [];
  const [spec, setSpec] = useState<Record<string, string>>({});
  const [instructions, setInstructions] = useState("");
  const [agent, setAgent] = useState<keyof typeof AGENTS>("claude_code");
  const [model, setModel] = useState(AGENTS.claude_code.model);
  const [computerUse, setComputerUse] = useState(false);
  useEffect(() => {
    if (!it) return;
    const s: Record<string, string> = {};
    for (const f of fields) {
      const v = it.spec[f];
      s[f] = Array.isArray(v) ? v.join(", ") : typeof v === "string" ? v : "";
    }
    if (!s.name) s.name = it.name;
    setSpec(s);
  }, [it?.spec_path, it?.spec && JSON.stringify(it.spec)]);   // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => api(`/projects/${slug}/${area}/${item}/spec/`, { method: "PUT", json: { spec: {
      ...spec, aliases: (spec.aliases || "").split(",").map((a) => a.trim()).filter(Boolean) } } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["prod", slug, area] }); qc.invalidateQueries({ queryKey: ["project", slug] }); },
  });
  const update = useMutation({
    mutationFn: () => api<Job>(`/projects/${slug}/${area}/${item}/update/`, { json: { instructions, control: computerUse ? "computer_use" : "scripts", provider: { kind: agent, model: model.trim() || undefined } } }),
    onSuccess: () => { setInstructions(""); qc.invalidateQueries({ queryKey: ["prod", slug, area] }); qc.invalidateQueries({ queryKey: ["jobs", slug] }); },
  });
  const inspect = useQuery({ queryKey: ["inspect", slug, area, item, it?.blend_hash], enabled: !!it?.has_inspect,
    queryFn: () => api<{ collections: { name: string }[]; materials: unknown[]; lights: unknown[]; cameras: { name: string }[]; objects: unknown[] }>(`/projects/${slug}/${area}/${item}/inspect/`) });
  if (list.isLoading) return null;
  if (!it) return <p className="error">No {w.one} called {item}. <Link to=".." relative="path">Back</Link></p>;
  const dirty = fields.some((f) => {
    const v = it.spec[f]; const cur = Array.isArray(v) ? v.join(", ") : typeof v === "string" ? v : f === "name" ? it.name : "";
    return (spec[f] ?? "") !== cur;
  });
  const working = it.jobs.filter((j) => j.type.startsWith("agent.") && (j.status === "running" || j.status === "queued"));
  return (
    <div>
      <div className="section-head">
        <div><Link to=".." relative="path" className="mono">← {w.title}</Link><h2 style={{ marginTop: 6 }}>{it.name}</h2></div>
        <span className="mono">{it.blend ?? "spec only"}{it.in_script ? ` · scenes ${it.in_script.scenes.map((n) => n + 1).join(", ")}` : ""}</span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: area === "sets" ? "minmax(0, 1.4fr) minmax(0, 1fr)" : "minmax(0, 1fr) minmax(0, 1.2fr)", gap: 40, alignItems: "start" }}>
        <section>
          <Preview slug={slug} item={it} area={area} large />
          {inspect.data && (
            <p className="mono" style={{ marginTop: 12 }}>
              {inspect.data.objects.length} objects · {inspect.data.materials.length} materials · {inspect.data.lights.length} lights
              · collections: {inspect.data.collections.map((c) => c.name).join(", ")}
            </p>
          )}
          {it.in_script?.cues && <p className="muted" style={{ fontSize: 14 }}>Script cues: {it.in_script.cues.join(", ")}</p>}
          {it.in_script?.locations && <p className="muted" style={{ fontSize: 14 }}>Scene headings: {it.in_script.locations.join(", ")}</p>}
        </section>
        <section>
          <div className="panel" style={{ padding: 24, marginBottom: 24 }}>
            <h3 style={{ marginBottom: 6 }}>{w.update}</h3>
            <p className="muted" style={{ fontSize: 14, marginTop: 0 }}>Describe the change. An agent works on a copy of the Blender file on Modal and proposes it here for you to approve; your project isn't changed until you do.</p>
            <textarea className="notes" style={{ minHeight: 96 }} value={instructions} onChange={(e) => setInstructions(e.target.value)}
              placeholder={area === "characters" ? "e.g. Give him auburn brows and a charcoal three-piece suit." : "e.g. Late night after rain: cooler light, wet reflections on the floor."} />
            <div style={{ display: "flex", gap: 12, alignItems: "center", marginTop: 12, flexWrap: "wrap" }}>
              <span className="label" style={{ margin: 0 }}>AGENT</span>
              <select className="select" value={agent} onChange={(e) => { const k = e.target.value as keyof typeof AGENTS; setAgent(k); setModel(AGENTS[k].model); }}>
                {Object.entries(AGENTS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </select>
              <input className="select" style={{ width: 200 }} value={model} onChange={(e) => setModel(e.target.value)}
                placeholder={agent === "claude_code" ? "default model" : "model"} aria-label="Model" />
            </div>
            <label style={{ display: "flex", gap: 10, alignItems: "center", marginTop: 12, fontSize: 14 }}>
              <input type="checkbox" checked={computerUse} onChange={(e) => setComputerUse(e.target.checked)} />
              <span>Computer use <span className="muted">(adds Blender's GUI on a virtual screen; slower, for GUI-only work like node wiring)</span></span>
            </label>
            {update.error && <p className="error">{(update.error as Error).message}</p>}
            <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 12 }}>
              <button className="btn btn-primary" disabled={!it.blend || !instructions.trim() || update.isPending} onClick={() => update.mutate()}>{w.update}</button>
              {!it.blend && <span className="muted" style={{ fontSize: 14 }}>Needs a .blend file first.</span>}
              {working.length > 0 && <Link to="../../jobs" relative="path" className="chip mist">{working.length} agent job{working.length === 1 ? "" : "s"} running</Link>}
            </div>
          </div>
          <Review slug={slug} target={it.target} compact />
          <div style={{ marginTop: 32 }}>
            <div className="section-head" style={{ marginBottom: 16 }}><h3>Spec</h3>
              <button className="btn btn-secondary btn-small" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>Save spec</button></div>
            <p className="muted" style={{ fontSize: 14, marginTop: 0 }}>What this {w.one} should look like. Agents read it on every update. Saving makes a new project revision.</p>
            {fields.map((f) => (
              <label key={f} className="field" style={{ marginBottom: 12 }}>
                <span style={{ textTransform: "capitalize" }}>{f}{f === "aliases" ? " (comma-separated script names)" : ""}</span>
                {["summary", "notes", "wardrobe", "dressing", "lighting"].includes(f)
                  ? <textarea className="notes" value={spec[f] ?? ""} onChange={(e) => setSpec({ ...spec, [f]: e.target.value })} />
                  : <input value={spec[f] ?? ""} onChange={(e) => setSpec({ ...spec, [f]: e.target.value })} />}
              </label>
            ))}
            {save.error && <p className="error">{(save.error as Error).message}</p>}
          </div>
        </section>
      </div>
    </div>
  );
}
