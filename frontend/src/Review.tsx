import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { Link } from "react-router-dom";
import { api, blobUrl, issueCounts, reviewPage, VERDICT, type Changeset, type ChangeItem, type ProposalReview } from "./api";
import MotionCheckPanel, { IssueStrip } from "./MotionCheck";
import { checkRange, CHANGE_VIDEO_FRAMES, frameTime, timeFrame, voiceHeadline, type MotionCheck, type VideoRange, type VoiceCheck } from "./motion";
import { TakeCircle } from "./doodles";
import { ago } from "./time";

const STATE: Record<string, string> = { pending: "Waiting for you", approved: "Approved", rejected: "Rejected", conflict: "Conflict" };

/** Before/after review of what an agent proposed. Nothing reaches the project until an item is approved. */
export default function Review({ slug, target, job, compact = false }: { slug: string; target?: string; job?: string; compact?: boolean }) {
  const qc = useQueryClient();
  const q = new URLSearchParams();
  if (target) q.set("target", target);
  if (job) q.set("job", job);
  const sets = useQuery({ queryKey: ["changesets", slug, target ?? "", job ?? ""],
    queryFn: () => api<Changeset[]>(`/projects/${slug}/changesets/?${q}`), refetchInterval: 15_000 });
  const decide = useMutation({
    mutationFn: ({ id, d }: { id: number; d: "approve" | "reject" }) => api<Changeset>(`/changeset-items/${id}/${d}/`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["changesets", slug] });
      qc.invalidateQueries({ queryKey: ["prod", slug] });
      qc.invalidateQueries({ queryKey: ["jobs", slug] });
      qc.invalidateQueries({ queryKey: ["project", slug] });
    },
  });
  const list = (sets.data ?? []).filter((c) => !compact || c.status === "open" || c.items.some((i) => i.state !== "pending"));
  if (!list.length) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {list.slice(0, compact ? 3 : 10).map((cs) => cs.items.map((it) => (
        <section key={it.id} className="panel" style={{ padding: 20 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 16 }}>
            <span className="label" style={{ margin: 0 }}>PROPOSED CHANGE · {it.path}</span>
            <span className="mono">{ago(cs.created)}</span>
          </div>
          <p style={{ color: "var(--ink)", whiteSpace: "pre-wrap", margin: "10px 0 14px" }}>{it.summary || cs.summary}</p>
          {it.motion_state === "ready" ? <MotionCompare slug={slug} it={it} /> : (it.preview_before || it.preview_after) && (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 14 }}>
              {[["Before", it.preview_before], ["After", it.preview_after]].map(([label, h]) => (
                <figure key={label} style={{ margin: 0 }}>
                  <span className="label">{label!.toUpperCase()}</span>
                  {h ? <img src={blobUrl(slug, h)} alt={`${label} preview`} style={{ width: "100%", borderRadius: 12, border: "var(--hairline)", display: "block" }} />
                     : <div className="muted">no preview</div>}
                </figure>
              ))}
            </div>
          )}
          {it.motion_state === "rendering" && <p className="muted" style={{ fontSize: 14, margin: "-6px 0 14px" }}>Rendering before/after videos of the motion (a few minutes)…</p>}
          {it.motion_state === "failed" && <p className="muted" style={{ fontSize: 14, margin: "-6px 0 14px" }}>The before/after videos couldn't be rendered; the stills are above.</p>}
          {it.review && <ProposalCheck slug={slug} r={it.review} />}
          {it.checks?.motion && <MotionCheckPanel m={it.checks.motion} compact />}
          {it.checks?.sightlines && it.checks.sightlines.blocked.length > 0 && (
            <ul className="motion-issues" aria-label="In the way">
              {it.checks.sightlines.blocked.map((b, i) => <li key={i}><span className="dot hollow" aria-hidden />
                <span>In the way: {b}. The camera wasn't moved for it.</span></li>)}
            </ul>)}
          {it.checks?.lipsync?.voice && <VoicePanel v={it.checks.lipsync.voice} />}
          {it.checks?.motion_tests && it.motion_state !== "ready" && Object.values(it.checks.motion_tests).map((t) => (
            <div key={t.action}><span className="label">{t.label.toUpperCase()} · MOTION CHECK</span><MotionCheckPanel m={t.motion} compact /></div>))}
          {it.steps.length > 0 && (
            <details style={{ marginBottom: 14 }}><summary className="muted" style={{ cursor: "pointer", fontSize: 14 }}>{it.steps.length} step{it.steps.length === 1 ? "" : "s"}</summary>
              <ol style={{ margin: "8px 0 0", paddingLeft: 20, fontSize: 14 }}>{it.steps.map((s, i) => <li key={i}>{s}</li>)}</ol></details>
          )}
          {it.state === "pending" ? (
            <div style={{ display: "flex", gap: 10 }}>
              <button className="btn btn-primary" disabled={decide.isPending} onClick={() => decide.mutate({ id: it.id, d: "approve" })}>Approve</button>
              <button className="btn btn-secondary" disabled={decide.isPending} onClick={() => decide.mutate({ id: it.id, d: "reject" })}>Reject</button>
            </div>
          ) : (
            <span className="chip"><span className={`dot ${it.state === "approved" ? "ink" : it.state === "conflict" ? "" : "pencil"}`} />
              {STATE[it.state]}{it.applied_revision ? ` · revision ${it.applied_revision}` : ""}{it.decided_by ? ` · ${it.decided_by}` : ""}</span>
          )}
          {it.state === "conflict" && <p className="muted" style={{ fontSize: 14, marginBottom: 0 }}>The file changed in the project after this job started, so applying it would overwrite newer work. Run the update again.</p>}
        </section>
      )))}
    </div>
  );
}

/** A lip sync's mouth against its take's voice: a mouth shut on a loud sound, or open in silence, with the frames. */
function VoicePanel({ v }: { v: VoiceCheck }) {
  return (
    <div className="motion-check compact">
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <span className="label" style={{ margin: 0 }}>LIP SYNC · VOICE</span>
        <span style={{ color: v.skipped ? "var(--graphite)" : "var(--ink)", fontWeight: v.ok || v.skipped ? 400 : 600, fontSize: 14 }}>{voiceHeadline(v)}</span>
        <span className="muted" style={{ fontSize: 12, marginLeft: "auto" }}>measured on the keys · report only</span>
      </div>
      {v.issues.length > 0 && (
        <ul className="motion-issues">
          {v.issues.map((x, i) => <li key={i}>{x.severity === "high" ? <span className="dot" aria-label="high" /> : <span className="dot hollow" aria-hidden />}
            <span>{x.text.charAt(0).toUpperCase() + x.text.slice(1)}</span></li>)}
        </ul>)}
      {(v.followed?.length ?? 0) > 0 && (
        <ul className="motion-issues fixed" aria-label="Made to follow the audio">
          {v.followed!.map((x, i) => <li key={i} className="muted"><span className="dot hollow" style={{ opacity: 0.4 }} aria-hidden />
            <span><span className="issue-tag">followed</span> {x.text.charAt(0).toUpperCase() + x.text.slice(1)}: the jaw now follows the audio there</span></li>)}
        </ul>)}
    </div>
  );
}

/** Before and after videos of a change, played together. A change that adds motion tests (a turn, a talk) offers
 *  a choice: the file's own motion (the walk) before and after, or one test, which is new in this version. */
function MotionCompare({ slug, it }: { slug: string; it: ChangeItem }) {
  const tests = it.checks?.motion_tests ?? {};
  const keys = Object.keys(it.motion_tests ?? {}).filter((k) => tests[k]);
  const [pick, setPick] = useState(keys[0] ?? "");
  const t = pick ? tests[pick] : undefined;
  const seek = useRef<((frame: number) => void) | null>(null);
  // a test's video is filmed over the action the check measured (motion_preview.py, the first frame of its range);
  // the walk's video starts where its file's animation does, which the change doesn't record, so it gets no links
  const range = t ? checkRange(t.motion, CHANGE_VIDEO_FRAMES) : null;
  return <>
    {keys.length > 0 && (
      <div className="tabs" role="tablist" aria-label="Motion test" style={{ marginBottom: 8 }}>
        {[["", "Walk"] as const, ...keys.map((k) => [k, tests[k].label] as const)].map(([k, label]) => (
          <button key={k || "walk"} role="tab" aria-selected={pick === k} className={pick === k ? "on" : ""} onClick={() => setPick(k)}>
            {pick === k && <TakeCircle />}<span style={{ position: "relative" }}>{label}</span>
          </button>
        ))}
      </div>
    )}
    {t ? <>
      <p className="muted" style={{ fontSize: 13, margin: "0 0 8px" }}>{t.about}: the action “{t.action}”, {t.frames} frames, next to the walk.</p>
      <SyncedVideos key={pick} slug={slug} sides={[
        { label: "Before", mp4: "", empty: "not in this version" },
        { label: t.label, mp4: it.motion_tests?.[pick] ?? "", poster: it.preview_after, empty: "no video" },
      ]} marks={{ m: t.motion, range }} seekRef={seek} />
      <MotionCheckPanel m={t.motion} compact range={it.motion_tests?.[pick] ? range : null} onFrame={(f) => seek.current?.(f)} />
    </> : <SyncedVideos key="walk" slug={slug} sides={[
      { label: "Before", mp4: it.motion_before, poster: it.preview_before, empty: "new file" },
      { label: "After", mp4: it.motion_after, poster: it.preview_after, empty: "no video" },
    ]} />}
  </>;
}

export type VideoSide = { label: string; mp4: string; poster?: string | null; empty?: string };

/** Two videos played together: one play/pause, one scrubber, frame steps, so the two motions line up. The second
 *  video drives the clock (when it exists). ``marks``: the motion check of what they show, as a strip of its issues
 *  under the scrubber (and the file's own frame numbers); ``seekRef`` receives the way to show a frame (paused). */
export function SyncedVideos({ slug, sides, fps = 24, marks, seekRef }: { slug: string; sides: [VideoSide, VideoSide]; fps?: number;
  marks?: { m?: MotionCheck; range: VideoRange | null }; seekRef?: MutableRefObject<((frame: number) => void) | null> }) {
  const refs = [useRef<HTMLVideoElement>(null), useRef<HTMLVideoElement>(null)];
  const [playing, setPlaying] = useState(true);
  const [t, setT] = useState(0);
  const [dur, setDur] = useState(0);
  const vids = () => refs.map((r) => r.current).filter((v): v is HTMLVideoElement => !!v);
  const seek = (x: number) => { vids().forEach((v) => { v.currentTime = Math.min(x, v.duration || x); }); setT(x); };
  const toggle = () => {
    const next = !playing;
    vids().forEach((v) => { if (next) void v.play(); else v.pause(); });
    if (next) seek(vids()[0]?.currentTime ?? 0);
    setPlaying(next);
  };
  const step = (n: number) => { vids().forEach((v) => v.pause()); setPlaying(false); seek(Math.max(0, Math.min(dur, t + n / fps))); };
  const master = sides[1].mp4 ? 1 : 0;
  const range = marks?.range ?? null;
  const showFrame = (f: number) => {
    const x = range ? frameTime(f, range) : null;
    if (x == null) return;
    vids().forEach((v) => v.pause());
    setPlaying(false);
    seek(x);
    refs[master].current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };
  useEffect(() => {
    if (!seekRef) return;
    seekRef.current = showFrame;
    return () => { if (seekRef.current === showFrame) seekRef.current = null; };
  });
  return (
    <div style={{ marginBottom: 14 }}>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
        {sides.map(({ label, mp4: h, poster, empty }, i) => (
          <figure key={i} style={{ margin: 0 }}>
            <span className="label">{label.toUpperCase()}</span>
            {h ? <video ref={refs[i]} src={blobUrl(slug, h, "mp4")} poster={poster ? blobUrl(slug, poster) : undefined}
                        autoPlay muted loop playsInline onClick={toggle}
                        onLoadedMetadata={(e) => { if (i === master) setDur(e.currentTarget.duration); }}
                        onTimeUpdate={(e) => {
                          if (i !== master) return;
                          const x = e.currentTarget.currentTime, other = refs[1 - i].current;
                          setT(x);
                          if (other && Math.abs(other.currentTime - x) > 0.1) other.currentTime = x;   // keep the two in step
                        }}
                        style={{ width: "100%", borderRadius: 12, border: "var(--hairline)", display: "block", background: "#1d1c1a", cursor: "pointer" }} />
               : <div className="muted">{empty ?? "no video"}</div>}
          </figure>
        ))}
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 8 }}>
        <button className="btn btn-secondary" style={{ padding: "4px 12px" }} onClick={toggle}>{playing ? "Pause" : "Play"}</button>
        <button className="btn btn-secondary" style={{ padding: "4px 10px" }} title="Back one frame" onClick={() => step(-1)}>‹</button>
        <button className="btn btn-secondary" style={{ padding: "4px 10px" }} title="Forward one frame" onClick={() => step(1)}>›</button>
        <div style={{ flex: 1, minWidth: 0 }}>
          <input type="range" min={0} max={dur || 1} step={1 / fps} value={t} style={{ width: "100%", display: "block" }}
               onChange={(e) => { vids().forEach((v) => v.pause()); setPlaying(false); seek(Number(e.target.value)); }} />
          {marks && <IssueStrip m={marks.m} range={range} onFrame={showFrame} now={range ? timeFrame(t, range) : undefined} />}
        </div>
        <span className="mono" style={{ minWidth: 70, textAlign: "right" }}>frame {range ? timeFrame(t, range) : Math.floor(t * fps) + 1}</span>
      </div>
    </div>
  );
}

/** Dolly reviewed the proposed version before you look: the verdict and each aspect's score against the review that
 *  asked for the fix, so a fix that only looks right in the agent's own report shows up here. */
function ProposalCheck({ slug, r }: { slug: string; r: ProposalReview }) {
  const busy = r.state === "rendering" || r.state === "reviewing";
  return (
    <div className="proposal-check">
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <span className="label" style={{ margin: 0 }}>REVIEW OF THIS VERSION</span>
        {r.state === "reviewed" || r.state === "approved" ? (
          <span style={{ color: "var(--ink)", fontWeight: 600 }}>
            {r.verdict_before ? `${VERDICT[r.verdict_before]} → ` : ""}{r.verdict_after ? VERDICT[r.verdict_after] : "no verdict"}</span>
        ) : busy ? <span className="muted" style={{ fontSize: 14 }}>{r.state === "rendering" ? "Rendering the proposed version" : "Claude is reviewing it"}{r.message ? ` · ${r.message}` : ""}…</span>
          : <span className="muted" style={{ fontSize: 14 }}>The review couldn't run{r.error ? `: ${r.error}` : ""}.</span>}
        <Link to={reviewPage(slug, r.target, r.id)} className="btn btn-text" style={{ marginLeft: "auto", minHeight: 0 }}>Full review</Link>
      </div>
      {r.issues && (r.state === "reviewed" || r.state === "approved") && (
        <div className="issue-changes">
          <span className="mono" style={{ fontSize: 12 }}>ISSUES · {issueCounts(r.issues)}</span>
          {r.issues.fixed.length > 0 && <ul>{r.issues.fixed.map((x, i) => <li key={`f${i}`}><span className="issue-tag">fixed</span> {x.what}</li>)}</ul>}
          {r.issues.still.length > 0 && <ul>{r.issues.still.map((x, i) => <li key={`s${i}`}><span className="issue-tag still">still there</span> {x.before.what}</li>)}</ul>}
        </div>
      )}
      {r.scores.some((x) => x.after != null) && (
        <ul className="score-deltas">
          {r.scores.map((x) => {
            const d = x.before != null && x.after != null ? x.after - x.before : null;
            return (
              <li key={x.aspect} className={d != null && d < 0 ? "worse" : undefined}>
                <span>{x.aspect.replace(/_/g, " ")}</span>{" "}
                <span className="mono">{x.before ?? "–"} → {x.after ?? "–"}</span>
                {d != null && d < 0 && <span className="dot" aria-label="worse" />}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
