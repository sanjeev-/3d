import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, blobUrl, type Job } from "../api";
import Review from "../Review";
import type { Breakdown, ScriptRow, ShotRow } from "../scene/types";
import { useJobStream } from "../useJobStream";

const SIZES = ["unspecified", "wide", "full", "medium", "close", "extreme close", "insert", "over the shoulder", "two shot"];

/** One script scene on the Scenes page: its shots in order, each with its file (or what's needed to create it). */
export function SceneShots({ slug, row }: { slug: string; row: ScriptRow }) {
  const qc = useQueryClient();
  const propose = useMutation({
    mutationFn: (via: "claude" | "rules") => api(`/projects/${slug}/script-scenes/${row.id}/shots/propose/`, { json: { via } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["scenes", slug] }),
  });
  const err = (propose.error as Error | null)?.message;
  return (
    <section style={{ padding: "22px 0", borderTop: "var(--hairline)" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 16, flexWrap: "wrap" }}>
        <span className="label" style={{ margin: 0 }}>SCENE {row.order + 1}</span>
        <h3 style={{ fontSize: 20, margin: 0 }}>{row.heading}</h3>
        <span className="muted" style={{ fontSize: 14 }}>{row.lines} lines{row.shots.length ? ` · ${row.shots.length} shots` : ""}</span>
        <span style={{ flex: 1 }} />
        {row.breaking_down ? <span className="chip"><span className="dot ink pulse" />Claude is breaking it into shots…</span> : <>
          {row.shots.length > 0 && <Link className="btn" to={`script/${row.id}`}>Edit shots</Link>}
          <button className="btn" onClick={() => propose.mutate("rules")} disabled={propose.isPending}
            title="Instant: cut where the script marks a cut (shot lines and camera directions); nothing is invented">{row.shots.length ? "Re-split by script" : "Split by script"}</button>
          <button className="btn btn-primary" onClick={() => propose.mutate("claude")} disabled={propose.isPending}
            title="Claude reads the cuts the script marks, including camera directions written into action lines. It adds none of its own.">{row.shots.length ? "Propose again" : "Propose shots"}</button>
        </>}
      </div>
      {err && <p className="error">{err}</p>}
      {row.shots.length === 0 && !row.breaking_down && (
        <p className="muted" style={{ fontSize: 14 }}>No shots yet. Dolly lists the cuts your script marks; you add, remove and approve them.
          {row.scene_files.length > 0 && <> Linked files ({row.scene_files.join(", ")}) become its first shots.</>}</p>
      )}
      {row.shots.length > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: 16, marginTop: 14 }}>
          {row.shots.map((s) => <ShotCard key={s.slug} slug={slug} s={s} />)}
        </div>
      )}
      {row.scene_files.length > 0 && row.shots.length > 0 && (
        <p className="muted" style={{ fontSize: 13 }}>Also linked, not in a shot: {row.scene_files.map((f) => <Link key={f} to={f} style={{ marginRight: 8 }}>{f}</Link>)}</p>
      )}
    </section>
  );
}

function ShotCard({ slug, s }: { slug: string; s: ShotRow }) {
  const qc = useQueryClient();
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useQuery({ queryKey: ["job", jobId], enabled: !!jobId, queryFn: () => api<Job>(`/jobs/${jobId}/`),
    refetchInterval: (q) => (q.state.data && ["done", "failed", "cancelled", "waiting_approval"].includes(q.state.data.status) ? false : 3000) });
  const create = useMutation({ mutationFn: () => api<Job>(`/projects/${slug}/shots/${s.slug}/create/`, { json: {} }),
    onSuccess: (j) => setJobId(j.id) });
  useEffect(() => { if (job.data?.status === "done") qc.invalidateQueries({ queryKey: ["scenes", slug] }); }, [job.data?.status]);   // eslint-disable-line react-hooks/exhaustive-deps
  const f = s.file;
  const head = (
    <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "baseline" }}>
      <span style={{ color: "var(--ink)", fontWeight: 600 }}>{s.order + 1}. {s.title || s.slug}</span>
      <span className="mono" style={{ fontSize: 12 }}>{s.slug}</span>
    </div>
  );
  const meta = (
    <span className="muted" style={{ fontSize: 13 }}>
      {s.size}{s.characters.length ? ` · ${s.characters.join(", ")}` : ""} · lines {s.start + 1}–{s.end + 1} · ~{Math.round(s.frames / 24)} s
      {s.status === "proposed" && " · proposed"}{s.script_changed && <strong style={{ color: "var(--ink)" }}> · script changed</strong>}
    </span>
  );
  if (s.has_file && f) {
    return (
      <Link to={f.slug} className="panel card" style={{ padding: 12, gap: 8, minHeight: 0 }}>
        {f.thumb ? <img src={blobUrl(slug, f.thumb)} alt={`${s.slug} thumbnail`} style={{ width: "100%", aspectRatio: "16 / 9", objectFit: "cover",
          borderRadius: "var(--radius-view)", border: "var(--hairline)", display: "block", background: "#1d1c1a" }} />
          : <div style={{ width: "100%", aspectRatio: "16 / 9", borderRadius: "var(--radius-view)", border: "var(--hairline)", display: "grid",
              placeItems: "center", background: "var(--paper)" }}><span className="muted" style={{ fontSize: 14 }}>{f.preparing ? "Preparing… (about 2 min)" : f.status}</span></div>}
        {head}{meta}
      </Link>
    );
  }
  const running = job.data && !["done", "failed", "cancelled", "waiting_approval"].includes(job.data.status);
  const n = s.needs;
  return (
    <div className="panel" style={{ padding: 12, display: "grid", gap: 8, alignContent: "start" }}>
      <div style={{ width: "100%", aspectRatio: "16 / 9", borderRadius: "var(--radius-view)", border: "1px dashed var(--chalk)",
        display: "grid", placeItems: "center", background: "var(--paper)", padding: 12, textAlign: "center" }}>
        {running ? <span className="chip"><span className="dot ink pulse" />{job.data?.last_message || "Starting"}</span>
          : n && !n.ok ? <span className="muted" style={{ fontSize: 13 }}>{n.problems.join(". ")}.</span>
          : <span className="muted" style={{ fontSize: 13 }}>No shot file yet{n?.set ? ` · set: ${n.set.name}` : ""}</span>}
      </div>
      {head}{meta}
      {!running && (
        <button className="btn" disabled={!n?.ok || create.isPending || s.status !== "approved"} onClick={() => create.mutate()}
          title={s.status !== "approved" ? "Approve the shot list first (Edit shots → Approve)" : !n?.ok ? n?.problems.join("; ") : "Claude Code links the set and characters and places them from the script"}>
          Create shot file</button>
      )}
      {(create.error as Error | null) && <p className="error" style={{ margin: 0 }}>{(create.error as Error).message}</p>}
      {job.data?.status === "failed" && <p className="error" style={{ margin: 0 }}>{job.data.error}</p>}
      <Review slug={slug} target={`scenes/${s.slug}`} compact />
    </div>
  );
}

type Draft = { start: number; end: number; title: string; size: string; characters: string[]; description: string; slug: string | null };

/** The shot-list editor for one script scene: cut between any two lines, name each shot, then approve. */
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
          <span className="mono">{shots.length} shots{approved && !dirty ? " · approved" : dirty ? " · unsaved" : " · proposed"}</span>
          <button className="btn" disabled={!dirty || save.isPending} onClick={() => save.mutate(false)}>Save</button>
          <button className="btn btn-primary" disabled={save.isPending || (approved && !dirty)} onClick={() => save.mutate(true)}>Approve shot list</button>
        </div>
      </div>
      <p className="muted" style={{ fontSize: 14 }}>The script stays the source of truth: each shot is a run of its lines. Click the gap above a line to cut there, or
        click an existing cut to merge. Shots with a file keep their name. A later script edit marks the shots it touches.</p>
      {(save.error as Error | null) && <p className="error">{(save.error as Error).message}</p>}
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
