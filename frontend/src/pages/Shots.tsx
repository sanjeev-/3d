import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, blobUrl, type Job } from "../api";
import Review from "../Review";
import { ExportToResolve } from "../scene/Renders";
import type { Breakdown, CameraMark, ScriptRow, ShotRow } from "../scene/types";
import { useJobStream } from "../useJobStream";
import { stamp } from "../time";
import { download } from "../Dialogue";
import { recorded, recordingSheet, type SheetLine } from "../recording";

const SIZES = ["unspecified", "wide", "full", "medium", "close", "extreme close", "insert", "over the shoulder", "two shot"];

const OPEN_KEY = (slug: string) => `dolly.scenes.open.${slug}`;

/** Which scenes are expanded, remembered per project in this browser. */
export function useOpenScenes(slug: string, ids: string[]) {
  const [open, setOpen] = useState<Set<string>>(() => {
    try { const v = localStorage.getItem(OPEN_KEY(slug)); if (v) return new Set(JSON.parse(v)); } catch { /* private mode */ }
    return new Set<string>();
  });
  const [seeded, setSeeded] = useState(false);
  useEffect(() => {                                     // first visit: open the first scene
    if (!seeded && ids.length) { setSeeded(true); try { if (localStorage.getItem(OPEN_KEY(slug))) return; } catch { /* */ } setOpen(new Set([ids[0]])); }
  }, [ids.length]);   // eslint-disable-line react-hooks/exhaustive-deps
  const save = (n: Set<string>) => { setOpen(n); try { localStorage.setItem(OPEN_KEY(slug), JSON.stringify([...n])); } catch { /* */ } };
  return {
    isOpen: (id: string) => open.has(id),
    toggle: (id: string) => { const n = new Set(open); if (n.has(id)) n.delete(id); else n.add(id); save(n); },
    all: () => save(new Set(ids)), none: () => save(new Set()),
  };
}

const RUNNING = (st?: string) => !!st && ["queued", "running", "stuck"].includes(st);

/** One script scene on the Scenes page: a collapsible header and its shots as rows. */
export function SceneShots({ slug, row, open, onToggle }: { slug: string; row: ScriptRow; open: boolean; onToggle: () => void }) {
  const qc = useQueryClient();
  const propose = useMutation({
    mutationFn: (via: "claude" | "rules") => api(`/projects/${slug}/script-scenes/${row.id}/shots/propose/`, { json: { via } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["scenes", slug] }),
  });
  const renderScene = useMutation({
    mutationFn: (quality: string) => api<{ started: string[]; skipped: string[] }>(`/projects/${slug}/script-scenes/${row.id}/render/`, { json: { quality } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["scenes", slug] }),
  });
  const err = (propose.error as Error | null)?.message || (renderScene.error as Error | null)?.message;
  const filed = row.shots.filter((s) => s.has_file).length;
  const reviews = row.shots.reduce((n, s) => n + (s.pending_changes ?? 0), 0);
  const changed = row.shots.filter((s) => s.script_changed).length;
  return (
    <section className="scene-block">
      <div className="scene-row">
        <button className="scene-toggle" onClick={onToggle} aria-expanded={open} aria-label={`${open ? "Collapse" : "Expand"} scene ${row.order + 1}`}>
          <span className={open ? "chev open" : "chev"} aria-hidden>▸</span>
          <span className="mono" style={{ width: 64 }}>SCENE {row.order + 1}</span>
          <span className="scene-title">{row.heading}</span>
        </button>
        <span className="mono scene-meta">
          {row.shots.length ? `${row.shots.length} shots · ${filed} with files` : "no shots yet"}
          {reviews > 0 && <strong> · {reviews} to review</strong>}{changed > 0 && <strong> · {changed} script changed</strong>}
        </span>
        <span className="scene-actions">
          {row.breaking_down ? <span className="chip"><span className="dot ink pulse" />Reading the script’s cuts…</span> : <>
            {row.shots.length > 0 && <Link className="btn btn-text" to={`script/${row.id}`}>Edit shots</Link>}
            <button className="btn btn-text" onClick={() => propose.mutate("rules")} disabled={propose.isPending}
              title="Instant: cut where the script marks a cut (shot lines and camera directions); nothing is invented">{row.shots.length ? "Re-split" : "Split by script"}</button>
            <button className="btn btn-text" onClick={() => propose.mutate("claude")} disabled={propose.isPending}
              title="Claude reads the cuts the script marks, including camera directions written into action lines. It adds none of its own.">{row.shots.length ? "Re-read with Claude" : "Read with Claude"}</button>
            {filed > 0 && <select className="select" value="" onChange={(e) => e.target.value && renderScene.mutate(e.target.value)} aria-label={`Render scene ${row.order + 1}`}
              style={{ height: 36 }} disabled={renderScene.isPending}>
              <option value="">{renderScene.isPending ? "Starting…" : "Render scene…"}</option>
              <option value="preview">Preview (shots without one)</option>
              <option value="final">Final (shots without one)</option>
            </select>}
            {filed > 0 && <ExportToResolve slug={slug} sceneId={row.id} />}
          </>}
        </span>
      </div>
      {err && <p className="error">{err}</p>}
      {open && (row.shots.length === 0 ? (
        <p className="muted" style={{ fontSize: 14, margin: "4px 0 14px 32px" }}>No shots yet. Dolly lists the cuts your script marks; you add, remove and approve them.
          {row.scene_files.length > 0 && <> Linked files ({row.scene_files.join(", ")}) become its first shots.</>}</p>
      ) : (
        <table className="table shot-table">
          <thead><tr><th style={{ width: 36 }}>#</th><th style={{ width: 108 }} /><th>Shot</th><th>Size</th><th>In shot</th><th>Lines</th><th>Length</th><th>Status</th><th>Render</th><th /></tr></thead>
          <tbody>{row.shots.map((s) => <ShotRowView key={s.slug} slug={slug} s={s} />)}</tbody>
        </table>
      ))}
      {open && row.scene_files.length > 0 && row.shots.length > 0 && (
        <p className="muted" style={{ fontSize: 13, marginLeft: 32 }}>Also linked, not in a shot: {row.scene_files.map((f) => <Link key={f} to={f} style={{ marginRight: 8 }}>{f}</Link>)}</p>
      )}
    </section>
  );
}

function ShotRowView({ slug, s }: { slug: string; s: ShotRow }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [review, setReview] = useState(false);
  const create = useMutation({ mutationFn: () => api<Job>(`/projects/${slug}/shots/${s.slug}/create/`, { json: {} }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["scenes", slug] }) });
  const f = s.has_file ? s.file : null, n = s.needs, job = s.job;
  const running = RUNNING(job?.status);
  let status: React.ReactNode;
  if (f) status = f.preparing ? <span className="chip"><span className="dot ink pulse" />Preparing</span> : <span className="chip"><span className={`dot ${f.status === "ready" ? "ink" : "pencil"}`} />{f.status === "ready" ? "Ready" : f.status}</span>;
  else if (running) status = <span className="chip"><span className="dot ink pulse" />{job?.message || "Creating"}</span>;
  else if ((s.pending_changes ?? 0) > 0) status = <span className="chip"><span className="dot" />New file to review</span>;
  else if (job?.status === "failed") status = <span className="error status-short" style={{ fontSize: 13 }} title={job.error || "Failed"}>Failed{job.error ? `: ${job.error}` : ""}</span>;
  else if (n && !n.ok) status = <Needs problems={n.problems} />;
  else status = <span className="muted" style={{ fontSize: 13 }}>{s.status === "proposed" ? "Proposed · approve the shot list" : "No file yet"}</span>;
  const open = () => f && nav(f.slug);
  return (
    <>
      <tr className={f ? "clickable" : undefined} onClick={open}>
        <td className="mono">{s.order + 1}</td>
        <td>{f?.thumb ? <img src={blobUrl(slug, f.thumb)} alt="" className="shot-thumb" /> : <div className={f ? "shot-thumb" : "shot-thumb empty"} />}</td>
        <td><div style={{ color: "var(--ink)", fontWeight: 500 }}>{s.title || s.slug}{s.script_changed && <span className="chip" style={{ marginLeft: 8 }}><span className="dot" />script changed</span>}</div>
          <div className="mono" style={{ fontSize: 12 }}>{s.slug}</div></td>
        <td className="muted">{s.size === "unspecified" ? "—" : s.size}</td>
        <td>{s.characters.join(", ") || <span className="muted">—</span>}</td>
        <td className="mono">{s.start + 1}–{s.end + 1}</td>
        <td className="mono">{Math.round(s.frames / 24)} s</td>
        <td className="status-cell">{status}</td>
        <td onClick={(e) => e.stopPropagation()}>{s.render ? (["queued", "running", "stuck"].includes(s.render.status)
          ? <span className="chip"><span className="dot ink pulse" />{s.render.quality} · {Math.round((s.render.progress ?? 0) * 100)}%</span>
          : s.render.outputs.mp4 ? <a href={blobUrl(slug, s.render.outputs.mp4, "mp4")} target="_blank" rel="noreferrer" className="mono" style={{ fontSize: 12 }}>
              {s.render.quality}{s.render.stale ? " · out of date" : ""} ▶</a>
          : <span className="error" style={{ fontSize: 12 }}>failed</span>) : <span className="muted">—</span>}</td>
        <td style={{ textAlign: "right", whiteSpace: "nowrap" }} onClick={(e) => e.stopPropagation()}>
          {f ? <Link className="btn btn-text" to={f.slug}>Open</Link>
            : (s.pending_changes ?? 0) > 0 ? <button className="btn btn-text" onClick={() => setReview(!review)}>{review ? "Hide" : "Review"}</button>
            : !running && <button className="btn btn-text" disabled={!n?.ok || create.isPending || s.status !== "approved"} onClick={() => create.mutate()}
                title={s.status !== "approved" ? "Approve the shot list first (Edit shots → Approve)" : !n?.ok ? n?.problems.join("; ") : "Claude Code links the set and characters and places them from the script"}>
                Create file</button>}
          {(create.error as Error | null) && <div className="error" style={{ fontSize: 12 }}>{(create.error as Error).message}</div>}
        </td>
      </tr>
      {review && <tr><td colSpan={10} style={{ background: "var(--paper)" }}><Review slug={slug} target={`scenes/${s.slug}`} /></td></tr>}
    </>
  );
}

type Draft = { start: number; end: number; title: string; size: string; characters: string[]; description: string; slug: string | null };

/** The shot-list editor for one script scene: cut between any two lines, name each shot, then approve. */
type SceneLines = { scene: { id: string; number: number; heading: string }; imported: boolean;
  lines: (SheetLine & { character: { slug: string | null; name: string } })[];
  counts: { lines: number; recorded: number; characters: number } };

/** The scene's dialogue for a recording session with several actors: every line in it, whoever speaks it, and the
 *  ones still without a recorded take as a sheet to print or send (each character's own is on its Dialogue panel). */
function SceneRecording({ slug, sceneId }: { slug: string; sceneId: string }) {
  const q = useQuery({ queryKey: ["scene-dialogue", slug, sceneId], queryFn: () => api<SceneLines>(`/projects/${slug}/script-scenes/${sceneId}/dialogue/`) });
  const d = q.data;
  if (!d || !d.counts.lines) return null;
  const c = d.counts, done = d.lines.every(recorded);
  const who = Array.from(new Set(d.lines.map((l) => l.character.name)));
  return (
    <div className="scene-recording">
      <span className="label">DIALOGUE</span>
      <span>{c.lines} line{c.lines === 1 ? "" : "s"} from {who.join(", ")} · <span style={{ color: "var(--ink)" }}>{c.recorded} recorded</span></span>
      <button className="btn btn-text" disabled={done}
        title={done ? "Every line in the scene has a recorded take" : "The scene's lines without a recorded take, by shot, each with its speaker and the line it answers: plain text to print or send"}
        onClick={() => download(`scene-${d.scene.number}-recording-sheet.txt`, recordingSheet(`Scene ${d.scene.number} · ${d.scene.heading || "untitled"}`, d.lines))}>
        Recording sheet</button>
    </div>
  );
}

export function ShotEditor() {
  const { slug = "", sceneId = "" } = useParams();
  const qc = useQueryClient();
  useJobStream(true);
  const q = useQuery({ queryKey: ["breakdown", slug, sceneId], queryFn: () => api<Breakdown>(`/projects/${slug}/script-scenes/${sceneId}/shots/`) });
  const [shots, setShots] = useState<Draft[] | null>(null);
  useEffect(() => {
    if (q.data) setShots(q.data.shots.map((s) => ({ start: s.start, end: s.end, title: s.title, size: s.size, characters: s.characters,
      description: s.description, slug: s.slug })));
  }, [q.data]);
  const save = useMutation({
    mutationFn: (approve: boolean) => api<Breakdown>(`/projects/${slug}/script-scenes/${sceneId}/shots/`, { method: "PUT", json: { shots, approve } }),
    onSuccess: (d) => { qc.setQueryData(["breakdown", slug, sceneId], d); qc.invalidateQueries({ queryKey: ["scenes", slug] }); },
  });
  if (!q.data || !shots) return null;
  const d = q.data, els = d.elements;
  const byStart = new Map(shots.map((s, i) => [s.start, i]));
  const withFile = new Set(d.shots.filter((s) => s.has_file).map((s) => s.slug));
  const toggleCut = (line: number) => setShots((cur) => {
    const list = [...cur!];
    const i = list.findIndex((s) => line > s.start && line <= s.end);
    if (i >= 0) {                                             // split shot i before this line
      const a = list[i];
      list.splice(i, 1, { ...a, end: line - 1 }, { ...a, start: line, slug: null, title: "", description: "" });
    } else {
      const j = byStart.get(line)!;                           // merge shot j into the one before
      if (j > 0) { const prev = list[j - 1], cur2 = list[j];
        list.splice(j - 1, 2, { ...prev, end: cur2.end, slug: prev.slug ?? cur2.slug,
          characters: Array.from(new Set([...prev.characters, ...cur2.characters])) }); }
    }
    return list;
  });
  const edit = (i: number, patch: Partial<Draft>) => setShots((cur) => cur!.map((s, k) => (k === i ? { ...s, ...patch } : s)));
  const dirty = JSON.stringify(shots) !== JSON.stringify(d.shots.map((s) => ({ start: s.start, end: s.end, title: s.title, size: s.size,
    characters: s.characters, description: s.description, slug: s.slug })));
  const approved = d.shots.length > 0 && d.shots.every((s) => s.status === "approved");
  return (
    <div>
      <div className="section-head">
        <div><Link to="../.." relative="path" className="mono">← Scenes</Link>
          <h2 style={{ marginTop: 6 }}>Scene {d.order + 1} shots<span className="muted" style={{ fontSize: 22 }}> · {d.heading}</span></h2></div>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <span className="mono" title={approved && !dirty ? lastApproval(d.shots) : undefined}>{shots.length} shots{approved && !dirty ? ` · approved${approvedBy(d.shots)}` : dirty ? " · unsaved" : " · proposed"}</span>
          <button className="btn" disabled={!dirty || save.isPending} onClick={() => save.mutate(false)}>Save</button>
          <button className="btn btn-primary" disabled={save.isPending || (approved && !dirty)} onClick={() => save.mutate(true)}>Approve shot list</button>
        </div>
      </div>
      <p className="muted" style={{ fontSize: 14 }}>The script stays the source of truth: each shot is a run of its lines. Click the gap above a line to cut there, or
        click an existing cut to merge. Shots with a file keep their name. A later script edit marks the shots it touches.</p>
      {(save.error as Error | null) && <p className="error">{(save.error as Error).message}</p>}
      <SceneRecording slug={slug} sceneId={sceneId} />
      <div className="page" style={{ maxWidth: 980, padding: "28px 40px" }}>
        {els.map((e, line) => {
          const i = byStart.get(line);
          const s = i !== undefined ? shots[i] : null;
          return (
            <div key={line}>
              {line > 0 && (
                <button className={i !== undefined ? "cut on" : "cut"} onClick={() => toggleCut(line)} aria-label={i !== undefined ? `Merge shot at line ${line + 1}` : `Cut before line ${line + 1}`}>
                  <span />{i !== undefined ? "cut · click to merge" : "cut here"}</button>
              )}
              {s && i !== undefined && (
                <div className="panel" style={{ padding: 12, margin: "8px 0", display: "grid", gridTemplateColumns: "auto 1fr 160px", gap: 10, alignItems: "center" }}>
                  <span className="label" style={{ margin: 0 }}>SHOT {i + 1}{s.slug ? ` · ${s.slug}` : " · new"}{s.slug && withFile.has(s.slug) ? " · has file" : ""}</span>
                  <input className="input" value={s.title} placeholder="Title (e.g. Viktor waits)" onChange={(ev) => edit(i, { title: ev.target.value })} aria-label={`Shot ${i + 1} title`} />
                  <select className="select" value={s.size} onChange={(ev) => edit(i, { size: ev.target.value })} aria-label={`Shot ${i + 1} size`}>
                    {SIZES.map((z) => <option key={z} value={z}>{z}</option>)}
                  </select>
                  <span className="muted" style={{ fontSize: 13 }}>In shot:</span>
                  <div style={{ display: "flex", gap: 12, flexWrap: "wrap", gridColumn: "2 / 4" }}>
                    {d.cast.map((c) => (
                      <label key={c} style={{ fontSize: 14, display: "flex", gap: 6, alignItems: "center" }}>
                        <input type="checkbox" checked={s.characters.includes(c)}
                          onChange={(ev) => edit(i, { characters: ev.target.checked ? [...s.characters, c] : s.characters.filter((x) => x !== c) })} />{c}</label>
                    ))}
                  </div>
                  {s.slug && withFile.has(s.slug) && (() => {
                    const saved = d.shots.find((x) => x.slug === s.slug);
                    return saved?.camera ? <CameraFromScript slug={slug} shot={s.slug} mark={saved.camera} dirty={dirty} /> : null;
                  })()}
                </div>
              )}
              <p className={`el ${e.type}`} style={{ margin: "2px 0" }}><span className="mono" style={{ fontSize: 11, marginRight: 10, color: "var(--lead)" }}>{line + 1}</span>{e.text}</p>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** "needs Mira's .blend": a short label per thing a shot file still needs (the full sentences are in the tooltip). */
export function shortNeed(problem: string): string[] {
  const list = (x: string) => x.split(",").map((t) => t.trim()).filter(Boolean);
  let m: RegExpMatchArray | null;
  if ((m = problem.match(/^No set for “(.+)” yet/))) return ["needs a set"];
  if ((m = problem.match(/^The set (.+) has no \.blend file yet/))) return [`needs ${m[1]}'s .blend`];
  if ((m = problem.match(/^Characters not created yet: (.+)$/))) return list(m[1]).map((c) => `needs ${c}`);
  if ((m = problem.match(/^Characters without a \.blend file yet: (.+)$/))) return list(m[1]).map((c) => `needs ${c}'s .blend`);
  return [problem.length > 32 ? `${problem.slice(0, 30)}…` : problem];
}

function Needs({ problems }: { problems: string[] }) {
  const items = problems.flatMap(shortNeed);
  return (
    <span className="status-short muted" title={problems.join("\n")}>
      {items[0]}{items.length > 1 && <span className="mono"> +{items.length - 1}</span>}
    </span>
  );
}


/** A camera set-up from the shot's own mark in the script: what the words say (and Dolly's neutral guesses where
 *  they're silent), and a button that proposes it on the shot file as a change you review. Nothing moves until you
 *  approve it. */
export function CameraFromScript({ slug, shot, mark, dirty }: { slug: string; shot: string; mark: CameraMark; dirty: boolean }) {
  const qc = useQueryClient();
  type CamJob = { id: string; status: string; message: string; error: string };
  const state = useQuery({ queryKey: ["shot-camera", slug, shot], refetchInterval: (q) =>
      (["queued", "running", "stuck"].includes((q.state.data as { job?: CamJob } | undefined)?.job?.status ?? "") ? 3_000 : 30_000),
    queryFn: () => api<CameraMark & { job: CamJob | null }>(`/projects/${slug}/shots/${shot}/camera/`) });
  const propose = useMutation({ mutationFn: () => api<Job>(`/projects/${slug}/shots/${shot}/camera/`, { method: "POST" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["shot-camera", slug, shot] }); qc.invalidateQueries({ queryKey: ["changesets", slug] }); } });
  const job = state.data?.job ?? null;
  const running = job && ["queued", "running", "stuck"].includes(job.status) ? job : null;
  const failed = job && job.status === "failed" ? job : null;
  return (
    <div className="camera-mark">
      <div className="camera-mark-head">
        <span className="label" style={{ margin: 0 }}>CAMERA FROM THE SCRIPT</span>
        <span className="mono" style={{ fontSize: 12 }}>{mark.line ? `“${mark.words}”` : "no camera direction in these lines"}</span>
        <span style={{ color: "var(--ink)", fontSize: 14 }}>→ {mark.unframed ? mark.size : mark.reading}</span>
        <button className="btn" style={{ marginLeft: "auto" }} disabled={!!mark.unframed || dirty || propose.isPending || !!running}
          title={dirty ? "Save the shot list first" : mark.unframed ?? undefined} onClick={() => propose.mutate()}>
          {running ? "Proposing…" : "Propose camera from the script"}</button>
      </div>
      {mark.unframed && <p className="muted" style={{ fontSize: 13, margin: "4px 0 0" }}>Not framed from the words: {mark.unframed}. Set it up in Blender.</p>}
      {mark.guesses.length > 0 && !mark.unframed && (
        <ul className="camera-guesses">{mark.guesses.map((g) => <li key={g}><span className="issue-tag">guess</span> {g.charAt(0).toUpperCase() + g.slice(1)}</li>)}</ul>
      )}
      {running && <span className="chip" style={{ marginTop: 6 }}><span className="dot ink pulse" />{running.message || "Measuring and placing the camera"}</span>}
      {failed && <p className="error" style={{ fontSize: 13, margin: "6px 0 0" }}>{failed.error?.replace(/^BlenderError: /, "") || "Failed"}</p>}
      {(propose.error as Error | null) && <p className="error" style={{ fontSize: 13, margin: "6px 0 0" }}>{(propose.error as Error).message}</p>}
      <div style={{ marginTop: 8 }}><Review slug={slug} target={`scenes/${shot}`} compact /></div>
    </div>
  );
}

/** " by w · Dec 29" from the latest approval in the list (an approval records who made it; the time is in the tooltip). */
function approvedBy(shots: ShotRow[]): string {
  const last = shots.filter((s) => s.approved_at).sort((a, b) => b.approved_at!.localeCompare(a.approved_at!))[0];
  if (!last) return "";
  const day = new Date(last.approved_at!).toLocaleDateString([], { month: "short", day: "numeric" });
  return `${last.approved_by ? ` by ${last.approved_by}` : ""} · ${day}`;
}

const lastApproval = (shots: ShotRow[]) => {
  const at = shots.map((s) => s.approved_at).filter(Boolean).sort().pop();
  return at ? `Approved ${stamp(at)}` : undefined;
};
