import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, blobUrl, upload } from "../api";
import Review from "../Review";
import { PlanPreviewView, TuneControls } from "./BodyTune";
import { DEFAULT_TUNING, tuningBody, tuningLabel, type Tuning } from "./stick";

type PerfJob = { id: string; type: string; status: string; message: string; error: string };
export type PerfItem = {
  id: string; kind: "audio" | "face" | "reference"; name: string; character: string; character_name: string; start_frame: number;
  files: Record<string, string>; blobs: Record<string, string | null>; info: Record<string, unknown>; jobs: PerfJob[];
  applied?: { job: string; start_frame: number; frames: number; head: boolean; state: "pending" | "approved" | "rejected" | "conflict" }[];
  transcript: { words: { text: string; start: number; end: number; element: number | null }[];
    lines: { element: number; speaker: string | null; text: string; start: number | null; end: number | null; matched: number }[];
    duration: number } | null;
  /** How the take's speech sits in the shot (backend timing.py; audio only). Seconds from the shot's first frame. */
  fit?: { state: "fits" | "too_long" | "before_cut" | "past_cut" | "near_cut" | "untimed" | "no_sheet"; message: string | null;
    speech?: [number, number]; shot_seconds?: number };
  /** A start frame that clears both cuts (timing.propose_start): a proposal, written only when you approve it. */
  start_proposal?: { start_frame: number; from: number; shift: number; message: string } | null;
  /** The take's start frame moved after its lip sync was applied: apply it again to move the keys and sound. */
  reapply?: { applied: number; start_frame: number } | null;
};
export type PerfData = { items: PerfItem[]; characters: { collection: string; name: string }[]; fps: number };

const RUN = ["queued", "running", "stuck"];
const LABEL: Record<string, string> = { "perf.transcribe": "Transcribing", "perf.prepare": "Preparing the video",
  "perf.capture": "Tracking the performer", "perf.retarget": "Making keyframes", "perf.apply": "Applying" };

export function usePerformance(slug: string, shot: string) {
  return useQuery({ queryKey: ["perf", slug, shot], queryFn: () => api<PerfData>(`/projects/${slug}/shots/${shot}/performance/`),
    refetchInterval: (q) => (q.state.data?.items.some((i) => i.jobs.some((j) => RUN.includes(j.status))) ? 4000 : false) });
}

/** Dialogue in each audio item as timeline clips (frames): the script lines it matched, or, if the shot has no
 * script lines, its words grouped into phrases at pauses. */
export function dialogueTracks(d: PerfData | undefined) {
  return (d?.items ?? []).filter((i) => i.kind === "audio" && i.transcript).map((i) => {
    const f = (t: number) => Math.round(i.start_frame + t * d!.fps);
    const lines = i.transcript!.lines.filter((l) => l.start != null);
    if (lines.length) return { name: `Dialogue · ${i.character_name}`, clips: lines.map((l) => ({ a: f(l.start!), b: f(l.end!), text: l.text })) };
    const phrases: { a: number; b: number; text: string }[] = [];
    for (const w of i.transcript!.words) {
      const last = phrases[phrases.length - 1];
      if (last && f(w.start) - last.b < d!.fps * 0.35) { last.b = f(w.end); last.text += " " + w.text; }
      else phrases.push({ a: f(w.start), b: f(w.end), text: w.text });
    }
    return { name: `Dialogue · ${i.character_name}`, clips: phrases };
  });
}

/** Applied Live Link Face takes (or body keyframes) as clips under their character's lane: where the keys landed
 * (start frame and length), marked while the change waits for approval. Rejected or conflicting applies aren't shown. */
function appliedClips(d: PerfData | undefined, kind: "face" | "reference", label: string) {
  const out: Record<string, { a: number; b: number; text: string; waiting: boolean }[]> = {};
  for (const i of d?.items ?? []) {
    if (i.kind !== kind) continue;
    for (const a of i.applied ?? []) {
      if (a.state !== "approved" && a.state !== "pending") continue;
      (out[i.character] ??= []).push({ a: a.start_frame, b: a.start_frame + a.frames - 1, text: `${label} · ${i.name.replace(/\.[a-z0-9]+$/i, "")}`, waiting: a.state === "pending" });
    }
  }
  return out;
}

export const faceClips = (d: PerfData | undefined) => appliedClips(d, "face", "Face");
export const bodyClips = (d: PerfData | undefined) => appliedClips(d, "reference", "Body");

/** A shot's performance: dialogue audio (transcript + lip sync), Live Link Face takes, and body reference videos. */
export default function Performance({ slug, shot }: { slug: string; shot: string }) {
  const q = usePerformance(slug, shot);
  const d = q.data;
  if (!d) return null;
  if (!d.characters.length) return <p className="muted" style={{ fontSize: 14 }}>No characters in this shot yet.</p>;
  const of = (k: PerfItem["kind"]) => d.items.filter((i) => i.kind === k);
  return (
    <div>
      <div className="perf-grid">
        <Section slug={slug} shot={shot} d={d} kind="audio" title="Dialogue audio" accept="audio/*,.wav,.mp3,.m4a,.aif,.aiff"
          hint="Whisper times the words and lines them up with this shot's script. Lip sync then keys the character's mouth from them, and adds the audio to the shot."
          items={of("audio")} />
        <Section slug={slug} shot={shot} d={d} kind="face" title="Face takes" accept=".csv,.mov,.mp4,.json" multiple
          hint="From Live Link Face: the take's .csv (the face data), plus its .mov to watch it here and take.json for its frame rate. Applying keys all 52 face shapes, the head if it was tracked, and the take's audio."
          items={of("face")} />
        <Section slug={slug} shot={shot} d={d} kind="reference" title="Body reference" accept="video/*,.mov,.mp4"
          hint="Any video of the performance. Dolly tracks the body and makes a capture and a skeleton overlay to watch beside the shot. Make keyframes fits it to the rig's controls (hips, spine, head, hands and feet; planted feet stay put); Apply puts them on the character as a change you review."
          items={of("reference")} />
      </div>
      <Eyes slug={slug} shot={shot} d={d} />
      <div style={{ marginTop: 16 }}><Review slug={slug} target={`scenes/${shot}`} /></div>
    </div>
  );
}

/** Blinks and eye movement for a character, layered over its face (its own NLA track; the face's keys stay as they
 *  are). Arrives as a change to review, with the stare check before and after. */
function Eyes({ slug, shot, d }: { slug: string; shot: string; d: PerfData }) {
  const qc = useQueryClient();
  const [character, setCharacter] = useState(d.characters[0].collection);
  const go = useMutation({ mutationFn: () => api(`/projects/${slug}/shots/${shot}/eyes/`, { json: { character } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["changesets", slug] }) });
  return (
    <section className="panel" style={{ padding: 16, marginTop: 16, display: "grid", gridTemplateColumns: "1fr auto auto", gap: 12, alignItems: "center" }}>
      <div>
        <span className="label">EYES</span>
        <p className="muted" style={{ fontSize: 13, margin: "2px 0 0" }}>Blinks that close fully and come every few seconds, and small eye movements if
          the take's eyes are still, on a layer over the face (mute it in Blender to see the take alone). The take's own keys aren't touched.</p>
      </div>
      {d.characters.length > 1
        ? <select className="select" value={character} onChange={(e) => setCharacter(e.target.value)} aria-label="Character">
            {d.characters.map((c) => <option key={c.collection} value={c.collection}>{c.name}</option>)}</select>
        : <span>{d.characters[0].name}</span>}
      <button className="btn btn-secondary" disabled={go.isPending} onClick={() => go.mutate()}>Propose blinks and eye movement</button>
      {(go.error as Error | null) && <p className="error" style={{ gridColumn: "1 / 4", margin: 0 }}>{(go.error as Error).message}</p>}
      {go.isSuccess && <p className="muted" style={{ gridColumn: "1 / 4", margin: 0, fontSize: 13 }}>Started: the change appears below with before/after frames at a blink (a few minutes).</p>}
    </section>
  );
}

function Section({ slug, shot, d, kind, title, hint, accept, items, multiple = false }: {
  slug: string; shot: string; d: PerfData; kind: PerfItem["kind"]; title: string; hint: string; accept: string; items: PerfItem[]; multiple?: boolean;
}) {
  const qc = useQueryClient();
  const file = useRef<HTMLInputElement>(null);
  const [character, setCharacter] = useState(d.characters[0].collection);
  const [start, setStart] = useState(1);
  const up = useMutation({
    mutationFn: (fs: FileList) => {
      const fd = new FormData();
      Array.from(fs).forEach((f) => fd.append("files", f));
      fd.append("character", character); fd.append("start_frame", String(start));
      return upload<PerfData>(`/projects/${slug}/shots/${shot}/performance/${kind}/upload/`, fd);
    },
    onSuccess: (x) => qc.setQueryData(["perf", slug, shot], x),
  });
  return (
    <section className="perf-section">
      <h4>{title}</h4>
      <p className="muted" style={{ fontSize: 13, margin: "0 0 10px" }}>{hint}</p>
      {items.map((i) => <Row key={i.id} slug={slug} shot={shot} i={i} fps={d.fps} />)}
      <div className="perf-upload">
        <select className="select" value={character} onChange={(e) => setCharacter(e.target.value)} aria-label={`${title}: character`}>
          {d.characters.map((c) => <option key={c.collection} value={c.collection}>{c.name}</option>)}
        </select>
        <label className="mono" style={{ display: "flex", gap: 6, alignItems: "center" }}>from frame
          <input className="input" type="number" min={1} value={start} onChange={(e) => setStart(+e.target.value || 1)} style={{ width: 80 }} aria-label={`${title}: start frame`} /></label>
        <input ref={file} type="file" accept={accept} multiple={multiple} hidden onChange={(e) => e.target.files?.length && up.mutate(e.target.files)} />
        <button className="btn" disabled={up.isPending} onClick={() => file.current?.click()}>{up.isPending ? "Uploading…" : "Upload…"}</button>
      </div>
      {(up.error as Error | null) && <p className="error" style={{ fontSize: 13 }}>{(up.error as Error).message}</p>}
    </section>
  );
}

function Row({ slug, shot, i, fps }: { slug: string; shot: string; i: PerfItem; fps: number }) {
  const qc = useQueryClient();
  const [head, setHead] = useState(true);
  const [withAudio, setWithAudio] = useState(true);
  const refresh = () => qc.invalidateQueries({ queryKey: ["perf", slug, shot] });
  const apply = useMutation({ mutationFn: () => api(`/projects/${slug}/shots/${shot}/performance/${i.id}/apply/`, { json: { head, include_audio: withAudio } }),
    onSuccess: () => { refresh(); qc.invalidateQueries({ queryKey: ["changesets"] }); } });
  const made = (i.info.retarget_options as Tuning | undefined) ?? null;
  const [tune, setTune] = useState<Tuning>(made ?? DEFAULT_TUNING);
  const keys = useMutation({ mutationFn: () => api(`/projects/${slug}/shots/${shot}/performance/${i.id}/retarget/`, { json: tuningBody(tune) }),
    onSuccess: refresh });
  const changed = !!i.files.keys && tuningLabel(tune) !== tuningLabel(made ?? DEFAULT_TUNING);
  const remove = useMutation({ mutationFn: () => api(`/projects/${slug}/shots/${shot}/performance/${i.id}/`, { method: "DELETE" }), onSuccess: refresh });
  const running = i.jobs.filter((j) => RUN.includes(j.status));
  const failed = i.jobs.filter((j) => j.status === "failed").slice(-1)[0];
  const t = i.transcript;
  return (
    <div className="perf-row">
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "baseline" }}>
        <span style={{ color: "var(--ink)", fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis" }}>{i.name}</span>
        <span className="mono" style={{ fontSize: 12, whiteSpace: "nowrap" }}>{i.character_name} · frame {i.start_frame}</span>
      </div>
      {running.map((j) => <span key={j.id} className="chip" style={{ marginTop: 6 }}><span className="dot ink pulse" />{LABEL[j.type] ?? j.type}{j.message ? ` · ${j.message}` : ""}</span>)}
      {failed && !running.length && !(failed.type === "perf.transcribe" && t) && <p className="error" style={{ fontSize: 13, margin: "6px 0 0" }}>{failed.error || "Failed"}</p>}
      {i.fit?.speech && i.fit.shot_seconds != null && <TakeFit fit={i.fit} />}
      {i.start_proposal && <StartProposal slug={slug} shot={shot} i={i} p={i.start_proposal} />}
      {i.reapply && <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>
        Now starts at frame {i.reapply.start_frame}; its {i.kind === "audio" ? "lip sync" : "take"} is still at frame {i.reapply.applied} in the shot. {i.kind === "audio" ? `Lip sync ${i.character_name}` : "Apply"} again to move it.</p>}
      {i.kind === "audio" && i.blobs.source && <audio controls src={blobUrl(slug, i.blobs.source, i.name.split(".").pop())} style={{ width: "100%", marginTop: 8 }} />}
      {i.kind !== "audio" && (i.blobs.overlay || i.blobs.web) && (
        <div style={{ display: "grid", gridTemplateColumns: i.blobs.overlay && i.blobs.web ? "1fr 1fr" : "1fr", gap: 6, marginTop: 8 }}>
          {i.blobs.web && <video controls preload="metadata" src={blobUrl(slug, i.blobs.web, "mp4")} style={{ width: "100%", borderRadius: 8, background: "#000" }} />}
          {i.blobs.overlay && <video controls preload="metadata" src={blobUrl(slug, i.blobs.overlay, "mp4")} style={{ width: "100%", borderRadius: 8, background: "#000" }} />}
        </div>
      )}
      {i.kind === "reference" && typeof i.info.retarget_summary === "string" && i.info.retarget_summary &&
        <p style={{ fontSize: 13, margin: "8px 0 0" }}><span className="mono" style={{ fontSize: 11 }}>KEYFRAMES </span>{i.info.retarget_summary}</p>}
      {i.kind === "reference" && i.blobs.keys && <PlanPreviewView slug={slug} keysBlob={i.blobs.keys} />}
      {i.kind === "reference" && i.files.capture && (
        <details className="body-tune-box" open={!!made && tuningLabel(made) !== tuningLabel(DEFAULT_TUNING)}>
          <summary className="muted">Tune before Apply · {tuningLabel(tune)}</summary>
          <TuneControls t={tune} set={setTune} frames={typeof i.info.capture_frames === "number" ? i.info.capture_frames : null} disabled={!!running.length} />
          {changed && <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>Changed since these keyframes were made: make them again to use the new settings.</p>}
        </details>
      )}
      {t && (
        <div style={{ marginTop: 8 }}>
          <span className="mono" style={{ fontSize: 12 }}>{t.words.length} words · {t.duration.toFixed(1)} s</span>
          {t.lines.map((l) => (
            <div key={l.element} style={{ fontSize: 13, marginTop: 4 }}>
              <span className="mono" style={{ fontSize: 11 }}>{l.speaker ?? ""} </span>{l.text}
              <span className="muted" style={{ fontSize: 12 }}> · {l.start != null ? `frame ${Math.round(i.start_frame + l.start * fps)} · heard ${Math.round(l.matched * 100)}%` : "not heard"}</span>
            </div>
          ))}
          {t.lines.length === 0 && <p className="muted" style={{ fontSize: 13, margin: "4px 0 0" }}>“{t.words.map((w) => w.text).join(" ")}”</p>}
        </div>
      )}
      <div style={{ display: "flex", gap: 10, alignItems: "center", marginTop: 8, flexWrap: "wrap" }}>
        {i.kind === "face" && <label style={{ fontSize: 13, display: "flex", gap: 4, alignItems: "center" }}><input type="checkbox" checked={head} onChange={(e) => setHead(e.target.checked)} />head</label>}
        {i.kind !== "reference" && <label style={{ fontSize: 13, display: "flex", gap: 4, alignItems: "center" }}><input type="checkbox" checked={withAudio} onChange={(e) => setWithAudio(e.target.checked)} />audio</label>}
        {i.kind === "reference" && i.files.capture && <button className="btn btn-text" disabled={keys.isPending || !!running.length} onClick={() => keys.mutate()}>
          {i.files.keys ? (changed ? "Make keyframes with these settings" : "Make keyframes again") : "Make keyframes"}</button>}
        {(i.kind !== "reference" || i.files.keys) && <button className="btn btn-text" disabled={apply.isPending || !!running.length || (i.kind === "audio" && !t)} onClick={() => apply.mutate()}>
          {i.kind === "audio" ? `Lip sync ${i.character_name}` : `Apply to ${i.character_name}`}</button>}
        {i.files.capture && i.blobs.capture && <a className="btn btn-text" href={blobUrl(slug, i.blobs.capture, "json")} download>Capture file</a>}
        <span style={{ flex: 1 }} />
        <button className="btn btn-text" onClick={() => window.confirm(`Remove ${i.name}? Keys already applied to the shot stay.`) && remove.mutate()}>Remove</button>
      </div>
      {(apply.error as Error | null) && <p className="error" style={{ fontSize: 13 }}>{(apply.error as Error).message}</p>}
      {(keys.error as Error | null) && <p className="error" style={{ fontSize: 13 }}>{(keys.error as Error).message}</p>}
    </div>
  );
}

/** A proposed start frame for a take that crosses or crowds a cut: the smallest shift that clears both cuts. Nothing
 *  moves until you approve it; Approve writes the take's start frame as a revision. */
export function StartProposal({ slug, shot, i, p, refresh = [] }: { slug: string; shot: string; i: Pick<PerfItem, "id">;
  p: NonNullable<PerfItem["start_proposal"]>; refresh?: unknown[][] }) {
  const qc = useQueryClient();
  const approve = useMutation({
    mutationFn: () => api<PerfData & { note?: string }>(`/projects/${slug}/shots/${shot}/performance/${i.id}/start/`, { json: { start_frame: p.start_frame } }),
    onSuccess: (d) => qc.setQueryData(["perf", slug, shot], d),
    onSettled: () => { for (const k of [["perf", slug, shot], ["waiting", slug], ...refresh]) qc.invalidateQueries({ queryKey: k }); },
  });
  const by = Math.abs(p.shift);
  return (
    <div className="take-proposal">
      <span style={{ fontSize: 13 }}><span className="mono" style={{ fontSize: 11 }}>PROPOSED </span>{p.message}
        <span className="muted"> · {by} frame{by === 1 ? "" : "s"} {p.shift > 0 ? "later" : "earlier"}</span></span>
      <button className="btn btn-text" disabled={approve.isPending} onClick={() => approve.mutate()}>{approve.isPending ? "Approving…" : "Approve"}</button>
      {(approve.error as Error | null) && <p className="error" style={{ fontSize: 13, margin: 0, flexBasis: "100%" }}>{(approve.error as Error).message}</p>}
    </div>
  );
}

/** The take's speech against the shot: the shot as a line between its two cuts, the speech as a bar over it, and what
 *  doesn't fit named ("Viktor's take runs 4.2 s; sh010 is 3.0 s"). Report only: where the line sits is yours. */
export function TakeFit({ fit }: { fit: NonNullable<PerfItem["fit"]> }) {
  const [s, e] = fit.speech!, len = fit.shot_seconds!;
  const lo = Math.min(0, s), hi = Math.max(len, e), span = hi - lo || 1;
  const pct = (t: number) => `${((t - lo) / span) * 100}%`;
  const off = fit.state !== "fits";
  return (
    <div className="take-fit">
      <div className="take-fit-bar" aria-hidden>
        <span className="take-fit-shot" style={{ left: pct(0), width: `${(len / span) * 100}%` }} />
        <span className="take-fit-speech" style={{ left: pct(s), width: `${((e - s) / span) * 100}%` }} />
        <span className="take-fit-cut" style={{ left: pct(0) }} /><span className="take-fit-cut" style={{ left: pct(len) }} />
      </div>
      <span className="muted" style={{ fontSize: 12, display: "flex", gap: 6, alignItems: "center" }}>
        {off && fit.state !== "near_cut" ? <span className="dot" aria-label="doesn't fit" /> : null}
        {fit.message ?? `Speech ${s.toFixed(1)}–${e.toFixed(1)} s of the shot's ${len.toFixed(1)} s`}</span>
    </div>
  );
}
