import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, aspectLabel, blobStreamUrl, blobUrl, type Job, type ProjectSettings } from "../api";
import DraftViewer, { cameraState, type CameraState, type CharOffset } from "../scene/DraftViewer";
import Plan from "../scene/Plan";
import Timeline, { clipKey, NO_TIMELINE_EDITS, type TimelineEdits } from "../scene/Timeline";
import OpenInBlender from "../OpenInBlender";
import Versions from "../Versions";
import Renders from "../scene/Renders";
import Performance, { dialogueTracks, faceClips, usePerformance } from "../scene/Performance";
import type { SceneDetail, SceneItem, SceneSheet, ScriptRow } from "../scene/types";
import { SceneShots, useOpenScenes } from "./Shots";
import { useJobStream } from "../useJobStream";

const STATUS: Record<SceneItem["status"], string> = {
  ready: "Ready", preparing: "Preparing…", "not prepared": "Not prepared", "no .blend": "No .blend",
};


function SceneCard({ slug, s }: { slug: string; s: SceneItem }) {
  return (
    <Link to={s.slug} className="panel card" style={{ padding: 12, gap: 8, minHeight: 0 }}>
      {s.thumb ? <img src={blobUrl(slug, s.thumb)} alt={`${s.name} thumbnail`} style={{ width: "100%", aspectRatio: "16 / 9", objectFit: "cover",
        borderRadius: "var(--radius-view)", border: "var(--hairline)", display: "block", background: "#1d1c1a" }} />
        : <div style={{ width: "100%", aspectRatio: "16 / 9", borderRadius: "var(--radius-view)", border: "var(--hairline)",
            display: "grid", placeItems: "center", background: "var(--paper)" }}>
            <span className="muted" style={{ fontSize: 14 }}>{s.preparing ? "Preparing… (about 2 min)" : STATUS[s.status]}</span></div>}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span style={{ color: "var(--ink)", fontWeight: 600 }}>{s.name}</span>
        <span className="chip">{s.preparing ? <span className="dot ink pulse" /> : <span className={`dot ${s.status === "ready" ? "ink" : "pencil"}`} />}{STATUS[s.status]}</span>
      </div>
    </Link>
  );
}

export function ScenesList() {
  const { slug = "" } = useParams();
  useJobStream(true);
  const list = useQuery({ queryKey: ["scenes", slug],
    queryFn: () => api<{ items: SceneItem[]; script_imported: boolean; script: ScriptRow[]; unlinked: string[] }>(`/projects/${slug}/scenes/`),
    refetchInterval: (q) => (q.state.data?.items.some((i) => i.preparing) || q.state.data?.script.some((r) => r.breaking_down
      || r.shots.some((s) => s.job && ["queued", "running", "stuck"].includes(s.job.status))) ? 5000 : 30000) });
  const d = list.data;
  const bySlug = new Map((d?.items ?? []).map((i) => [i.slug, i]));
  const shots = d?.script.reduce((n, r) => n + r.shots.length, 0) ?? 0;
  const openScenes = useOpenScenes(slug, d?.script.map((r) => r.id) ?? []);
  return (
    <div>
      <div className="section-head"><h2>Scenes</h2>
        <span className="mono">{d ? `${d.script.length} scenes in the script · ${shots} shots · ${d.items.length} shot files` : ""}</span></div>
      {list.isError && <p className="error">{(list.error as Error).message}</p>}
      {d && !d.script_imported && (
        <p className="muted">The script is the source of truth: import it first (Script → Import from Scrivener). Each of its scenes is then
          broken into shots here, and each shot gets its own .blend file.</p>
      )}
      {d && d.script.length > 0 && (
        <div style={{ display: "flex", gap: 4, justifyContent: "flex-end", marginBottom: 4 }}>
          <button className="btn btn-text" onClick={openScenes.all}>Expand all</button>
          <button className="btn btn-text" onClick={openScenes.none}>Collapse all</button>
        </div>
      )}
      {d?.script.map((row) => <SceneShots key={row.id} slug={slug} row={row} open={openScenes.isOpen(row.id)} onToggle={() => openScenes.toggle(row.id)} />)}
      {d && d.unlinked.length > 0 && (
        <section style={{ marginTop: 40 }}>
          <div className="section-head"><h3>Shot files not linked to the script</h3><span className="mono">open one to link it</span></div>
          <div className="grid-cards" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))" }}>
            {d.unlinked.map((f) => bySlug.get(f) && <SceneCard key={f} slug={slug} s={bySlug.get(f)!} />)}
          </div>
        </section>
      )}
    </div>
  );
}

type Pending = { cams: Record<string, { state: CameraState; frame: number | null }>; marks: Record<string, number[]>; turns: Record<string, number>;
  timeline: TimelineEdits };
const EMPTY: Pending = { cams: {}, marks: {}, turns: {}, timeline: NO_TIMELINE_EDITS };
const r3 = (v: number[]) => v.map((x) => Math.round(x * 1000) / 1000);
const same = (a: number[], b: number[]) => r3(a).every((x, i) => x === r3(b)[i]);

/** Pending edits -> the ops apply_scene_edits.py understands (only what actually differs from the saved scene). */
function toEdits(sheet: SceneSheet, p: Pending) {
  const out: Record<string, unknown>[] = [];
  for (const [name, { state, frame }] of Object.entries(p.cams)) {
    const c = sheet.cameras.find((x) => x.name === name);
    if (!c) continue;
    const e: Record<string, unknown> = { op: "set_camera", camera: name, frame: c.move === "animated" ? frame : null };
    if (!same(state.location, c.location)) e.location = r3(state.location);
    if (!same(state.rotation_euler, c.rotation_euler)) e.rotation_euler = state.rotation_euler.map((x) => Math.round(x * 1e5) / 1e5);
    if (Math.round(state.lens * 100) !== Math.round(c.lens * 100)) e.lens = Math.round(state.lens * 100) / 100;
    if (Object.keys(e).length > 3) out.push(e);
  }
  for (const coll of new Set([...Object.keys(p.marks), ...Object.keys(p.turns)])) {
    const ch = sheet.characters.find((x) => x.collection === coll);
    if (!ch?.mark) continue;
    const e: Record<string, unknown> = { op: "move_mark", character: coll };
    if (p.marks[coll] && !same(p.marks[coll], ch.mark)) e.location = r3(p.marks[coll]);
    const turn = Math.round((p.turns[coll] ?? 0) * 1e4) / 1e4;
    if (turn) e.turn = turn;
    if (Object.keys(e).length > 2) out.push(e);
  }
  const t = p.timeline;
  if (t.range && (t.range[0] !== sheet.frame_range[0] || t.range[1] !== sheet.frame_range[1]))
    out.push({ op: "set_range", start: t.range[0], end: t.range[1] });
  for (const ch of sheet.characters) {
    for (const c of ch.clips) {
      const off = t.shifts[clipKey(ch.collection, c)];
      if (off) out.push({ op: "shift_clip", character: ch.collection, clip: { kind: c.kind, name: c.name, ...(c.track ? { track: c.track } : {}) }, offset: off });
    }
  }
  for (const a of t.adds) out.push({ op: "add_clip", character: a.character, action: a.action, frame: a.frame });
  return out;
}

function describe(e: Record<string, unknown>, sheet: SceneSheet) {
  const who = (c: unknown) => sheet.characters.find((x) => x.collection === c)?.name ?? String(c);
  if (e.op === "set_range") return `In/out ${e.start}–${e.end}`;
  if (e.op === "shift_clip") return `${who(e.character)}: ${(e.clip as { name: string }).name} ${(e.offset as number) > 0 ? "+" : ""}${e.offset} f`;
  if (e.op === "add_clip") return `${who(e.character)}: add ${e.action} at ${e.frame}`;
  if (e.op === "move_mark") {
    const who = sheet.characters.find((c) => c.collection === e.character)?.name ?? e.character;
    return [e.location && `Move ${who}`, e.turn !== undefined && `turn ${who} ${Math.round((e.turn as number) * 180 / Math.PI)}°`].filter(Boolean).join(", ");
  }
  const parts = [e.location && "move", e.rotation_euler && "aim", e.lens !== undefined && `${e.lens} mm`].filter(Boolean);
  return `${e.camera}: ${parts.join(", ")}${e.frame != null ? ` (key at ${e.frame})` : ""}`;
}

function useJob(id: string | null) {
  return useQuery({ queryKey: ["job", id], enabled: !!id, queryFn: () => api<Job>(`/jobs/${id}/`),
    refetchInterval: (q) => (q.state.data && ["done", "failed", "cancelled"].includes(q.state.data.status) ? false : 2500) });
}

export function SceneWorkspace() {
  const { slug = "", item = "" } = useParams();
  const qc = useQueryClient();
  useJobStream(true);
  const q = useQuery({ queryKey: ["scene", slug, item], queryFn: () => api<SceneDetail>(`/projects/${slug}/scenes/${item}/`),
    refetchInterval: (x) => (x.state.data && !x.state.data.sheet_data ? 8000 : false) });
  const d = q.data, sheet = d?.sheet_data;
  const perf = usePerformance(slug, item);
  // a shot that isn't prepared (e.g. just changed) starts preparing when you open it
  const asked = useRef(false);
  useEffect(() => {
    if (d && d.blend && !d.sheet_data && !d.preparing && !asked.current) {
      asked.current = true;
      api(`/projects/${slug}/scenes/${item}/prepare/`, { json: {} }).then(() => q.refetch()).catch(() => {});
    }
  }, [d?.source, d?.preparing]);   // eslint-disable-line react-hooks/exhaustive-deps
  const [frame, setFrame] = useState(1);
  const [camName, setCamName] = useState<string | null>(null);
  // pending edits with undo/redo; a drag (or a burst of lens changes) is one undo step
  const [hist, setHist] = useState<{ past: Pending[]; now: Pending; future: Pending[]; key: string; at: number }>(
    { past: [], now: EMPTY, future: [], key: "", at: 0 });
  const pending = hist.now;
  const change = (key: string, fn: (p: Pending) => Pending) => setHist((h) => {
    const t = Date.now(), coalesce = key === h.key && t - h.at < 1500;
    return { past: coalesce ? h.past : [...h.past, h.now], now: fn(h.now), future: [], key, at: t };
  });
  const undo = () => setHist((h) => h.past.length ? { past: h.past.slice(0, -1), now: h.past[h.past.length - 1], future: [h.now, ...h.future], key: "", at: 0 } : h);
  const redo = () => setHist((h) => h.future.length ? { past: [...h.past, h.now], now: h.future[0], future: h.future.slice(1), key: "", at: 0 } : h);
  const discard = () => setHist({ past: [], now: EMPTY, future: [], key: "", at: 0 });
  useEffect(() => { if (sheet) { setFrame(Math.round((sheet.frame_range[0] + sheet.frame_range[1]) / 4)); } }, [sheet?.scene]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "z" || (e.target as HTMLElement).tagName === "INPUT") return;
      e.preventDefault(); if (e.shiftKey) redo(); else undo();
    };
    addEventListener("keydown", k); return () => removeEventListener("keydown", k);
  }, []);
  // which camera: the one you picked, else the shot under the playhead, else the scene camera
  const shotCam = sheet?.shots.find((s) => frame >= s.start && frame <= s.end)?.camera;
  const cam = useMemo(() => sheet?.cameras.find((c) => c.name === (camName ?? shotCam)) ?? sheet?.cameras.find((c) => c.active) ?? sheet?.cameras[0],
    [sheet, camName, shotCam]);
  const camState: CameraState | null = cam ? (pending.cams[cam.name]?.state ?? cameraState(cam)) : null;
  const edits = useMemo(() => (sheet ? toEdits(sheet, pending) : []), [sheet, pending]);
  const offsets = useMemo(() => Object.fromEntries((sheet?.characters ?? [])
    .filter((c) => c.rig && c.mark && (pending.marks[c.collection] || pending.turns[c.collection]))
    .map((c) => [c.rig!, { d: (pending.marks[c.collection] ?? c.mark!).map((v, i) => v - c.mark![i]), turn: pending.turns[c.collection] ?? 0 }])),
    [sheet, pending]);
  const onCharacter = (rig: string, o: CharOffset) => {
    const ch = sheet?.characters.find((c) => c.rig === rig);
    if (!ch?.mark) return;
    change(`mark:${ch.collection}`, (p) => ({ ...p, marks: { ...p.marks, [ch.collection]: ch.mark!.map((v, i) => v + o.d[i]) },
      turns: { ...p.turns, [ch.collection]: o.turn } }));
  };
  const setCam = (c: CameraState) => cam && change(`cam:${cam.name}`, (p) => ({ ...p, cams: { ...p.cams, [cam.name]: { state: c, frame: p.cams[cam.name]?.frame ?? frame } } }));
  const link = useMutation({
    mutationFn: (ids: string[]) => api(`/projects/${slug}/scenes/${item}/links/`, { method: "PUT", json: { script_scenes: ids } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["scene", slug, item] }); qc.invalidateQueries({ queryKey: ["scenes", slug] }); },
  });
  // Apply: write the edits into the .blend (a new revision) and refresh the scene
  const [applyId, setApplyId] = useState<string | null>(null);
  const applyJob = useJob(applyId);
  const apply = useMutation({ mutationFn: () => api<Job>(`/projects/${slug}/scenes/${item}/apply/`, { json: { edits, source: d?.source } }),
    onSuccess: (j) => setApplyId(j.id) });
  useEffect(() => {
    if (applyJob.data?.status === "done") { discard(); qc.invalidateQueries({ queryKey: ["scene", slug, item] }); qc.invalidateQueries({ queryKey: ["scenes", slug] }); }
  }, [applyJob.data?.status]);   // eslint-disable-line react-hooks/exhaustive-deps
  const applying = !!applyId && !!applyJob.data && !["done", "failed", "cancelled"].includes(applyJob.data.status);
  // Look: an EEVEE frame at the playhead, with the pending edits
  const [view, setView] = useState<"draft" | "free" | "look">("draft");
  const [look, setLook] = useState<{ id: string; frame: number; camera: string; n: number } | null>(null);
  const lookJob = useJob(look?.id ?? null);
  const lookReq = useMutation({
    mutationFn: () => api<Job>(`/projects/${slug}/scenes/${item}/look/`, { json: { camera: cam!.name, frame, edits, source: d?.source } }),
    onSuccess: (j) => { setLook({ id: j.id, frame, camera: cam!.name, n: edits.length }); setView("look"); },
  });
  const lookPng = lookJob.data?.status === "done" ? (lookJob.data.result as { png?: string }).png : undefined;
  const lookStale = look && (look.frame !== frame || look.camera !== cam?.name || look.n !== edits.length);

  if (q.isLoading) return null;
  if (!d) return <p className="error">{(q.error as Error)?.message ?? "Scene not found"}</p>;
  const err = (m: { error: unknown }) => (m.error as Error | null)?.message;
  return (
    <div>
      <div className="section-head">
        <div><Link to=".." relative="path" className="mono">← Scenes</Link>
          <h2 style={{ marginTop: 6 }}>{d.name}{d.script_scenes[0] ? <span className="muted" style={{ fontSize: 22 }}> · {d.script_scenes[0].heading}</span> : null}</h2></div>
        <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 6 }}>
          <span className="mono">{d.blend}{sheet ? ` · ${sheet.frame_range[1] - sheet.frame_range[0] + 1} f · ${sheet.fps} fps · ${sheet.resolution[0]}×${sheet.resolution[1]} (${aspectLabel(sheet.resolution)})` : ""}</span>
          {sheet && <FormatNote slug={slug} sheet={sheet} />}
          {d.blend && <OpenInBlender slug={slug} path={d.blend} />}
        </div>
      </div>
      {!sheet ? <p className="muted">{d.preparing ? "Preparing the scene (scene sheet, Draft and thumbnail). This takes about two minutes the first time." : "This scene isn't prepared yet."}</p> : (
        <>
          <div className="panel" style={{ padding: "10px 16px", marginBottom: 20, display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <span className="label" style={{ margin: 0 }}>EDITS</span>
            {applying ? <span className="chip"><span className="dot ink pulse" />Applying · {applyJob.data?.last_message || "starting"}</span>
              : edits.length ? <span title={edits.map((e) => describe(e, sheet)).join("\n")}>{edits.length} pending: {edits.map((e) => describe(e, sheet)).join(" · ")}</span>
              : <span className="muted">None. Move the camera or a character in 3D or on the plan, or change the lens.</span>}
            <span style={{ flex: 1 }} />
            <button className="btn" onClick={undo} disabled={!hist.past.length || applying}>Undo</button>
            <button className="btn" onClick={redo} disabled={!hist.future.length || applying}>Redo</button>
            <button className="btn" onClick={discard} disabled={!edits.length || applying}>Discard</button>
            <button className="btn btn-primary" onClick={() => apply.mutate()} disabled={!edits.length || applying || apply.isPending}>Apply to the scene</button>
          </div>
          {(err(apply) || applyJob.data?.status === "failed") && <p className="error">{err(apply) || applyJob.data?.error}</p>}
          {applyJob.data?.status === "done" && <p className="muted">Applied: saved as revision {String((applyJob.data.result as { revision?: number }).revision ?? "")}.</p>}
          <div className="workspace-grid">
            <section className="panel" style={{ padding: 16 }}>
              <span className="label">SCRIPT</span>
              {d.script.length ? (
                <div className="script-col">
                  {d.shot && <p className="mono" style={{ margin: "0 0 10px" }}>Shot {d.shot.order + 1} · {d.shot.title} · lines {d.shot.start + 1}–{d.shot.end + 1}</p>}
                  {d.script.flatMap((sc) => sc.elements.map((e, i) => {
                    const mine = !d.shot || (d.shot.scene_id === sc.id && i >= d.shot.start && i <= d.shot.end);
                    return <p key={sc.id + i} ref={mine && d.shot && i === d.shot.start ? (el) => el?.scrollIntoView({ block: "nearest" }) : undefined}
                      className={`el ${e.type}${mine ? "" : " dim"}`}>{e.text}</p>;
                  }))}
                </div>
              ) : (
                <div>
                  <p className="muted" style={{ fontSize: 14 }}>Which screenplay scene is this?</p>
                  {d.script_choices.length ? (
                    <select className="select" style={{ width: "100%" }} value="" onChange={(e) => e.target.value && link.mutate([e.target.value])}>
                      <option value="">Link a script scene…</option>
                      {d.script_choices.map((c) => <option key={c.id} value={c.id}>{c.order + 1}. {c.heading}</option>)}
                    </select>
                  ) : <p className="muted" style={{ fontSize: 14 }}>Import the screenplay first (Script → Import from Scrivener).</p>}
                </div>
              )}
            </section>
            <section className="panel" style={{ padding: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, gap: 12 }}>
                <div className="tabs" role="tablist">
                  <button role="tab" aria-selected={view === "draft"} className={view === "draft" ? "on" : ""} onClick={() => setView("draft")}>Draft</button>
                  <button role="tab" aria-selected={view === "free"} className={view === "free" ? "on" : ""} onClick={() => setView("free")}>3D</button>
                  <button role="tab" aria-selected={view === "look"} className={view === "look" ? "on" : ""} onClick={() => setView("look")}>Look</button>
                </div>
                <select className="select" value={camName ?? ""} onChange={(e) => setCamName(e.target.value || null)}>
                  <option value="">Follow the shot ({cam?.name})</option>
                  {sheet.cameras.map((c) => <option key={c.name} value={c.name}>{c.name} · {c.lens} mm</option>)}
                </select>
              </div>
              <div style={{ display: view !== "look" ? "block" : "none" }}>
                {d.glb && camState && <DraftViewer glbUrl={blobStreamUrl(slug, d.glb)} sheet={sheet} camera={camState} sensor={cam!.sensor_width}
                  frame={frame} offsets={offsets} mode={view === "free" ? "free" : "camera"} editable={!applying}
                  cameraEditable={cam!.web_editable && !applying} onCamera={setCam} onCharacter={onCharacter} />}
              </div>
              {view === "look" && (
                <div>
                  <div style={{ width: "100%", aspectRatio: `${sheet.resolution[0]} / ${sheet.resolution[1]}`, borderRadius: "var(--radius-view)",
                    background: "#1d1c1a", display: "grid", placeItems: "center", overflow: "hidden" }}>
                    {lookPng ? <img src={blobUrl(slug, lookPng)} alt={`Look at frame ${look?.frame}`} style={{ width: "100%", height: "100%", objectFit: "cover" }} />
                      : <span style={{ color: "#bbb", fontSize: 14 }}>{lookJob.data?.status === "failed" ? lookJob.data.error
                        : look ? "Rendering in EEVEE… (a few seconds once the GPU is warm, about a minute when cold)" : "Render the true look at the playhead."}</span>}
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 8 }}>
                    <span className="mono" style={{ flex: 1 }}>{look ? `Look · frame ${look.frame} · ${look.camera}${look.n ? ` · with ${look.n} pending edit(s)` : ""}${lookStale ? " · out of date" : ""}` : "Look · EEVEE"}</span>
                    <button className="btn" onClick={() => lookReq.mutate()} disabled={lookReq.isPending || !cam}>{look ? "Render again here" : "Render this frame"}</button>
                  </div>
                  {err(lookReq) && <p className="error">{err(lookReq)}</p>}
                </div>
              )}
              <p className="muted" style={{ fontSize: 13, marginBottom: 0 }}>Draft is for blocking and framing: shapes and flat colours. Look renders the real frame.</p>
            </section>
            <section className="panel" style={{ padding: 16 }}>
              <span className="label">PLAN</span>
              {camState && cam && <Plan sheet={sheet} camera={camState} sensor={cam.sensor_width} cameraName={cam.name} marks={pending.marks}
                cameraEditable={cam.web_editable && !applying} onCamera={setCam}
                onMark={applying ? undefined : (coll, m) => change(`mark:${coll}`, (p) => ({ ...p, marks: { ...p.marks, [coll]: m } }))} />}
              {cam && camState && (
                <div style={{ marginTop: 10, display: "grid", gap: 6 }}>
                  <label className="mono" style={{ display: "flex", alignItems: "center", gap: 10 }}>Lens
                    <input type="range" min={12} max={200} step={1} value={camState.lens} disabled={!cam.web_editable || applying}
                      onChange={(e) => setCam({ ...camState, lens: +e.target.value })} style={{ flex: 1, margin: 0 }} aria-label="Lens" />
                    <span style={{ width: 52, textAlign: "right" }}>{Math.round(camState.lens)} mm</span></label>
                  <span className="mono">{cam.name}{cam.dof.enabled ? ` · f/${cam.dof.f_stop}` : ""}{cam.dof.focus_bone ? ` · focus ${cam.dof.focus_bone}` : ""}{cam.move === "animated" ? ` · animated: edits key frame ${pending.cams[cam.name]?.frame ?? frame}` : ""}</span>
                </div>
              )}
              {cam && !cam.web_editable && <p className="muted" style={{ fontSize: 13 }}>Edit this camera in Blender ({cam.edit_in_blender_reasons.join(", ")}).</p>}
            </section>
          </div>
          <section className="panel" style={{ padding: 16, marginTop: 24 }}>
            <span className="label">TIMELINE</span>
            <Timeline sheet={sheet} frame={frame} setFrame={setFrame} extra={dialogueTracks(perf.data)} faces={faceClips(perf.data)} editable={!applying}
              edits={pending.timeline} onEdit={(key, t) => change(key, (p) => ({ ...p, timeline: t }))} />
          </section>
        </>
      )}
      {d.blend && <Versions slug={slug} path={d.blend} previews={false} />}
      {d.blend && sheet && (
        <section className="panel" style={{ padding: 16, marginTop: 24 }}>
          <span className="label">RENDER</span>
          <Renders slug={slug} shot={item} />
        </section>
      )}
      {d.blend && (
        <section className="panel" style={{ padding: 16, marginTop: 24 }}>
          <span className="label">PERFORMANCE</span>
          <Performance slug={slug} shot={item} />
        </section>
      )}
    </div>
  );
}

/** When the shot file's format isn't the project's delivery format (Meta), say so; Dolly doesn't change the file. */
function FormatNote({ slug, sheet }: { slug: string; sheet: { resolution: [number, number]; fps: number } }) {
  const q = useQuery({ queryKey: ["settings", slug], queryFn: () => api<ProjectSettings>(`/projects/${slug}/settings/`), staleTime: 60_000 });
  const s = q.data;
  if (!s || (s.resolution[0] === sheet.resolution[0] && s.resolution[1] === sheet.resolution[1] && s.fps === Math.round(sheet.fps))) return null;
  return <span className="muted" style={{ fontSize: 13 }} title="Change it in Blender (Output Properties), or change the project's format in Meta">
    The project delivers {s.resolution[0]}×{s.resolution[1]} at {s.fps} fps</span>;
}
