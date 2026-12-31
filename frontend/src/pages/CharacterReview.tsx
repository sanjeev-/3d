import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, blobUrl, issueCounts, VERDICT, type IssueChanges, type MotionTest, type Verdict } from "../api";
import { TakeCircle } from "../doodles";
import OpenInBlender from "../OpenInBlender";
import Review from "../Review";
import Versions from "../Versions";
import LatestVersions from "../LatestVersions";
import MotionCheckPanel, { IssueStrip } from "../MotionCheck";
import { checkRange, frameTime, motionSeries, motionSince, runMotionSummary, timeFrame, type MotionCheck, type MotionNumbers, type MotionRow, type RunMotion, type VideoRange } from "../motion";
import { useJobStream } from "../useJobStream";
import { parseWhere, type Spot } from "../where";
import { issueAgeLabel, roundIssues, type IssueAge } from "../issues";
import { okToSpend, useBudget } from "../budget";

type Issue = { aspect: string; severity: "high" | "medium" | "low"; where: string; what: string; fix: string };
type ReviewRow = {
  id: number; target: string; blend_hash: string; notes: string; state: "rendering" | "reviewing" | "reviewed" | "approved" | "failed";
  current: boolean; created: string; approved_by: string | null; error: string; message: string; progress: number | null;
  item: number | null; fix_of: number | null;      // a review of an agent's proposed version (change item), and the review it fixes
  refs_used?: string[] | null;                      // the reference images (hashes) its AI review was given
  issue_changes?: IssueChanges | null;              // its issues against the previous review: still there, new, fixed
  issue_age?: IssueAge[];                           // how long each of its issues has been there, by index
  renders: { videos?: Record<string, string>; stills?: Record<string, string[]>; expressions?: Record<string, string>; report?: { skipped?: Record<string, string>; height_m?: number }; talk_line?: string;
    motion?: MotionCheck;                           // the walk, measured on the rig (foot slide, pops, flipped knees)
    tests?: Record<string, MotionTest> };           // the file's motion tests (turn, talk): videos test_<key>, each measured
  ai: { verdict?: "reads_as_human" | "close" | "not_yet"; summary?: string; scores?: Record<string, number>; issues?: Issue[]; strengths?: string[] };
};
type HistoryPoint = { review: number; blend_hash: string; created: string; verdict: Verdict; scores: Record<string, number>; approved: boolean; current: boolean;
  /** The motion check of that review's walk and tests, in brief (left out where it wasn't measured). */
  motion?: MotionNumbers };
type RoundRow = { review: number; item: number; state: "pending" | "approved" | "rejected" | "conflict"; verdict: Verdict; scores: Record<string, number>; summary: string;
  path?: string;
  /** Still pending, but the file changed since the round was made from it (another round approved, or a new version). */
  stale?: boolean;
  motion?: MotionRow[] };
type RoundsJob = { job: string; status: string; message: string; progress: number | null; created: string; review: number; focus: string[];
  cap: { rounds?: number; gpu_minutes?: number; usage_usd?: number }; stopped: string | null; stopped_text: string | null; error: string;
  cost_usd: number | null; rounds: RoundRow[]; motion?: RunMotion[]; control?: "scripts" | "computer_use";
  campaign?: { run: number; target: number; ended: string | null; next: string | null } | null };
/** An AI issue's moment to show: its ``where`` and the video ``key`` it names in this review (parseWhere); each row of
 *  the media (this review, the one compared with) finds it in its own renders. ``n`` counts clicks, so the same link
 *  clicked again seeks again. */
type Look = { where: string; key: string; n: number };
/** The moment in one video: seconds in, or a share of it; neither = just show it. ``scroll``: bring it into view. */
type VideoLook = { seconds: number | null; fraction: number | null; n: number; scroll: boolean };
type Ref = { path: string; hash: string; name: string; own: boolean };
type Data = { target: string; current: string | null; reviews: ReviewRow[]; history: HistoryPoint[]; rounds: RoundsJob[]; refs?: Ref[] };
const BUSY = ["rendering", "reviewing"];
const RUNNING = ["queued", "running", "stuck"];
const EXPR_ORDER = ["neutral", "smile", "talk", "blink", "surprise", "frown"];

/** Review a base model (or a character): renders, the AI reviewer's notes, fixes you choose, and approval. */
export default function CharacterReview() {
  const { slug = "", type, item } = useParams();
  const target = type ? `style/base/${type}` : `characters/${item}`;
  const name = (type ?? item ?? "").replace(/_/g, " ");
  const qc = useQueryClient();
  useJobStream(true);
  const q = useQuery({ queryKey: ["reviews", slug, target], queryFn: () => api<Data>(`/projects/${slug}/reviews/?target=${encodeURIComponent(target)}`),
    refetchInterval: (x) => (x.state.data?.reviews.some((r) => BUSY.includes(r.state)) || x.state.data?.rounds?.some((j) => RUNNING.includes(j.status)) ? 5000 : false) });
  const [notes, setNotes] = useState("");
  const start = useMutation({ mutationFn: () => api<Data>(`/projects/${slug}/reviews/`, { json: { target, notes } }),
    onSuccess: (d) => { qc.setQueryData(["reviews", slug, target], d); setNotes(""); setSel(null); } });
  const [params] = useSearchParams();
  const [sel, setSel] = useState<number | null>(params.get("review") ? Number(params.get("review")) : null);
  const [cmp, setCmp] = useState<number | null>(null);
  const [motion, setMotion] = useState("");         // the walk ("") or one of the motion tests, in the media and the check
  const seekMotion = useRef<((frame: number) => void) | null>(null);   // this review's motion video, to a frame
  const [look, setLook] = useState<Look | null>(null);                  // an AI issue's moment, in this review's video
  const budget = useBudget(slug).data;
  const d = q.data;
  if (!d) return null;
  const r = d.reviews.find((x) => x.id === sel) ?? d.reviews[0];
  const other = d.reviews.find((x) => x.id === cmp);
  const back = type ? "../../.." : "..";
  return (
    <div style={{ maxWidth: 1320 }}>
      <div className="section-head">
        <div><Link to={back} relative="path" className="mono">← {type ? "Style" : "Character"}</Link>
          <h2 style={{ marginTop: 6, textTransform: "capitalize" }}>{name}{type && <span className="muted" style={{ fontSize: 22 }}> · base model review</span>}</h2></div>
        <div style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
          {d.current && <OpenInBlender slug={slug} path={type ? `${target}.blend` : `${target}/${item}.blend`} />}
        </div>
      </div>
      <p className="muted" style={{ marginTop: 0 }}>Judged against the cel-shaded style, not photorealism: does it read as human, with studio polish?
        Fixes only happen if you choose them, and arrive as changes you review.</p>

      <LatestVersions slug={slug} target={target} onOpenReview={(id) => { setSel(id); setCmp(null); }} />

      <section className="panel" style={{ padding: 16, marginBottom: 20, display: "grid", gridTemplateColumns: "1fr auto", gap: 12, alignItems: "center" }}>
        <textarea className="notes" style={{ minHeight: 44, margin: 0 }} placeholder="Notes for the reviewer (optional), e.g. “check the hands and the walk's foot contact”"
          value={notes} onChange={(e) => setNotes(e.target.value)} />
        <button className="btn btn-primary" disabled={start.isPending || d.reviews.some((x) => x.current && BUSY.includes(x.state))} onClick={() => okToSpend(budget, "a review (renders on a GPU)") && start.mutate()}>
          Review this version</button>
        {(start.error as Error | null) && <p className="error" style={{ gridColumn: "1 / 3", margin: 0 }}>{(start.error as Error).message}</p>}
        <span className="muted" style={{ fontSize: 13, gridColumn: "1 / 3" }}>Turntable, expressions, a walk, a talking close-up and the turn and talk tests (when the file
          has them) are rendered in EEVEE (about 10–15 minutes, roughly $0.15–0.30 on Modal), then Claude reviews them against your references.</span>
      </section>

      {d.current && <MotionTests slug={slug} target={target} />}

      {d.history.length > 1 && <ScoreHistory points={d.history} onPick={(id) => { setSel(id); setCmp(null); }} />}
      {(d.rounds ?? []).length > 0 && <Rounds slug={slug} target={target} runs={d.rounds} reviews={d.reviews} onOpen={(id) => { setSel(id); setCmp(null); window.scrollTo({ top: 0, behavior: "smooth" }); }} />}
      {!r ? <p className="muted">No reviews yet.</p> : <>
        <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 14, flexWrap: "wrap" }}>
          <select className="select" value={r.id} onChange={(e) => setSel(+e.target.value)} aria-label="Review">
            {d.reviews.map((x) => <option key={x.id} value={x.id}>{new Date(x.created).toLocaleString()}{x.current ? " · current version" : x.item ? " · proposed version" : ""}{x.approved_by ? " · approved" : ""}</option>)}
          </select>
          {d.reviews.length > 1 && <select className="select" value={cmp ?? ""} onChange={(e) => setCmp(e.target.value ? +e.target.value : null)} aria-label="Compare with">
            <option value="">Compare with…</option>
            {d.reviews.filter((x) => x.id !== r.id).map((x) => <option key={x.id} value={x.id}>{new Date(x.created).toLocaleString()}</option>)}
          </select>}
          <span className="chip">{BUSY.includes(r.state) ? <><span className="dot ink pulse" />{r.state === "rendering" ? "Rendering" : "Claude is reviewing"}{r.message ? ` · ${r.message}` : ""}</>
            : r.state === "failed" ? <><span className="dot" />Failed</> : r.approved_by ? <><span className="dot ink" />Approved by {r.approved_by}</>
            : <><span className="dot ink" />{VERDICT[r.ai.verdict ?? "not_yet"]}</>}</span>
          {!r.current && <span className="muted" style={{ fontSize: 13 }}>{r.item ? "This review is of an agent's proposed fix, not yet approved: decide on it below."
            : "This review is of an earlier version."}</span>}
          {r.fix_of && d.reviews.some((x) => x.id === r.fix_of) && cmp !== r.fix_of &&
            <button className="btn btn-text" onClick={() => setCmp(r.fix_of)}>Compare with the review it fixes</button>}
        </div>
        {r.error && <p className="error">{r.error}</p>}
        {r.ai.summary && <Verdict r={r} />}
        <Media slug={slug} r={r} other={other} motion={motion} setMotion={setMotion} seekRef={seekMotion} look={look} />
        <References slug={slug} r={r} refs={d.refs ?? []} own={!type} />
        {(() => {
          const t = motion ? r.renders.tests?.[motion] : undefined;
          const m = t ? t.motion : r.renders.motion;
          const video = r.renders.videos?.[motion ? `test_${motion}` : "walk"];
          // against: the review you compare with, else the one its AI issues were compared with, else the last earlier version's
          const at = d.reviews.indexOf(r);
          const prev = other ?? d.reviews.find((x) => x.id === r.issue_changes?.against)
            ?? d.reviews.slice(at + 1).find((x) => x.blend_hash !== r.blend_hash && (motion ? x.renders.tests?.[motion] : x.renders.motion));
          const pm = prev && (motion ? prev.renders.tests?.[motion]?.motion : prev.renders.motion);
          return m && <MotionCheckPanel m={m} of={t ? `${t.label} test` : r.renders.tests && Object.keys(r.renders.tests).length ? "Walk" : undefined}
                                        range={video ? checkRange(m) : null} onFrame={(f) => seekMotion.current?.(f)}
                                        against={pm ? { m: pm, label: `the review of ${new Date(prev!.created).toLocaleDateString()}` } : null} />;
        })()}
        {r.ai.issues && <Issues slug={slug} r={r} target={target} onDone={() => qc.invalidateQueries({ queryKey: ["changesets"] })}
          against={other ?? d.reviews.find((x) => x.id === r.issue_changes?.against)}
          onLook={(where, s) => {
            if (s.key === "walk") setMotion("");
            else if (s.key.startsWith("test_")) setMotion(s.key.slice(5));
            setLook((x) => ({ where, key: s.key, n: (x?.n ?? 0) + 1 }));
          }} />}
        {r.ai.issues && r.ai.issues.length > 0 && r.current && <RunRounds slug={slug} r={r} target={target} busy={(d.rounds ?? []).some((j) => RUNNING.includes(j.status))} />}
        {r.ai.verdict && r.current && !r.approved_by && <Approve slug={slug} r={r} target={target} />}
      </>}
      <div style={{ marginTop: 24 }}><Review slug={slug} target={target} /></div>
      <Versions slug={slug} path={type ? `${target}.blend` : `${target}/${item}.blend`} />
    </div>
  );
}

/** Turn and talk tests next to the walk, proposed on the rig's own controls; they arrive as a change to review below. */
function MotionTests({ slug, target }: { slug: string; target: string }) {
  const qc = useQueryClient();
  const budget = useBudget(slug).data;
  const m = useMutation({ mutationFn: () => api<{ id: string }>(`/projects/${slug}/motion-tests/`, { json: { target } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["changesets"] }) });
  return (
    <section className="panel" style={{ padding: 16, marginBottom: 20, display: "grid", gridTemplateColumns: "1fr auto", gap: 12, alignItems: "center" }}>
      <div>
        <span className="label">MOTION TESTS</span>
        <p style={{ margin: "2px 0 0" }}>A turn in place (180° over about 2 s, weight shifting foot to foot) and a talk (head, brows, jaw and
          hands as it speaks a line), keyed on the rig's own controls as new actions next to the walk, which stays as it is.</p>
      </div>
      <button className="btn btn-secondary" disabled={m.isPending || m.isSuccess}
        onClick={() => okToSpend(budget, "motion tests (keyed on the CPU, then filmed on a GPU)") && m.mutate()}>Propose turn and talk tests</button>
      {(m.error as Error | null) && <p className="error" style={{ gridColumn: "1 / 3", margin: 0 }}>{(m.error as Error).message}</p>}
      <span className="muted" style={{ fontSize: 13, gridColumn: "1 / 3" }}>
        {m.isSuccess ? "Started: the change appears below with a video of each test and its motion check (a few minutes). Nothing changes until you approve it."
          : "Each test is measured by the motion check (foot slide, pops, knees) and filmed; about $0.05 on Modal."}</span>
    </section>
  );
}

function Verdict({ r }: { r: ReviewRow }) {
  return (
    <section className="panel" style={{ padding: 16, marginBottom: 20, display: "grid", gridTemplateColumns: "minmax(0, 1.2fr) minmax(0, 1fr)", gap: 24 }}>
      <div>
        <span className="label">VERDICT</span>
        <h3 style={{ margin: "2px 0 8px" }}>{VERDICT[r.ai.verdict ?? "not_yet"]}</h3>
        <p style={{ margin: 0 }}>{r.ai.summary}</p>
        {r.ai.strengths?.length ? <p className="muted" style={{ fontSize: 13 }}>Working: {r.ai.strengths.join("; ")}</p> : null}
      </div>
      <div style={{ display: "grid", gap: 6 }}>
        {Object.entries(r.ai.scores ?? {}).map(([k, v]) => (
          <div key={k} style={{ display: "grid", gridTemplateColumns: "150px 1fr 28px", gap: 8, alignItems: "center", fontSize: 13 }}>
            <span style={{ textTransform: "capitalize" }}>{k.replace(/_/g, " ")}</span>
            <span style={{ height: 6, borderRadius: 3, background: "var(--paper)", position: "relative" }}>
              <span style={{ position: "absolute", inset: 0, width: `${v * 10}%`, borderRadius: 3, background: v >= 8 ? "var(--ink)" : v >= 6 ? "var(--lead)" : "var(--marigold)" }} /></span>
            <span className="mono">{v}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

/** The motion column's choice: the walk, or one of the file's motion tests (the tabs show when any review has them). */
function MotionTabs({ rows, motion, setMotion }: { rows: ReviewRow[]; motion: string; setMotion: (k: string) => void }) {
  const tests = new Map<string, string>();
  rows.forEach((x) => Object.entries(x.renders.tests ?? {}).forEach(([k, t]) => tests.set(k, t.label)));
  if (!tests.size) return <span className="label">WALK</span>;
  return (
    <div className="tabs" role="tablist" aria-label="Motion" style={{ marginBottom: 4 }}>
      {[["", "Walk"] as const, ...Array.from(tests, ([k, label]) => [k, `${label} test`] as const)].map(([k, label]) => (
        <button key={k || "walk"} role="tab" aria-selected={motion === k} className={motion === k ? "on" : ""} onClick={() => setMotion(k)}>
          {motion === k && <TakeCircle />}<span style={{ position: "relative" }}>{label}</span>
        </button>
      ))}
    </div>
  );
}

/** Shows ``look`` in the video: paused at its moment (once the video has loaded), scrolled into view; a look with no
 *  moment only scrolls to the video. Runs again on each click (``look.n``). */
function useLook(ref: { current: HTMLVideoElement | null }, look?: VideoLook | null) {
  useEffect(() => {
    const v = ref.current;
    if (!v || !look) return;
    const go = () => {
      if (look.seconds != null || look.fraction != null) {
        v.pause();
        const t = look.seconds ?? (look.fraction ?? 0) * (v.duration || 0);
        v.currentTime = Math.max(0, Math.min(t, v.duration || t));
      }
      if (look.scroll) v.scrollIntoView({ block: "nearest", behavior: "smooth" });
    };
    if (v.readyState >= 1) { go(); return; }
    v.addEventListener("loadedmetadata", go, { once: true });
    return () => v.removeEventListener("loadedmetadata", go);
  }, [look?.n]);   // eslint-disable-line react-hooks/exhaustive-deps
}

/** A review video (the turntable, the talking close-up) that an AI issue's link can seek. */
function LookVideo({ slug, h, look }: { slug: string; h: string; look?: VideoLook | null }) {
  const ref = useRef<HTMLVideoElement>(null);
  useLook(ref, look);
  return <video ref={ref} controls loop muted autoPlay playsInline src={blobUrl(slug, h, "mp4")} style={{ width: "100%", borderRadius: "var(--radius-view)", background: "#1d1c1a", display: "block" }} />;
}

/** The walk or a motion test, with the motion check's issues on a strip under it. ``seekRef`` receives the way to show
 *  a frame (pause there), for the check's frame links below; ``look``, an AI issue's moment in it. */
function MotionVideo({ slug, h, m, seekRef, look }: { slug: string; h: string; m?: MotionCheck; seekRef?: MutableRefObject<((frame: number) => void) | null>; look?: VideoLook | null }) {
  const ref = useRef<HTMLVideoElement>(null);
  useLook(ref, look);
  const [now, setNow] = useState<number>();
  const range: VideoRange | null = checkRange(m);
  const seek = (f: number) => {
    const v = ref.current, t = range ? frameTime(f, range) : null;
    if (!v || t == null) return;
    v.pause();
    v.currentTime = t;
    setNow(f);
    v.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };
  useEffect(() => {
    if (!seekRef) return;
    seekRef.current = seek;
    return () => { if (seekRef.current === seek) seekRef.current = null; };
  });
  return <>
    <video ref={ref} controls loop muted autoPlay playsInline src={blobUrl(slug, h, "mp4")}
           onTimeUpdate={(e) => range && setNow(timeFrame(e.currentTarget.currentTime, range))}
           style={{ width: "100%", borderRadius: "var(--radius-view)", background: "#1d1c1a", display: "block" }} />
    <IssueStrip m={m} range={range} onFrame={seek} now={now} />
  </>;
}

function Media({ slug, r, other, motion, setMotion, seekRef, look }: { slug: string; r: ReviewRow; other?: ReviewRow; motion: string; setMotion: (k: string) => void;
  seekRef: MutableRefObject<((frame: number) => void) | null>; look?: Look | null }) {
  // the issue's moment in each row's own video: the compared review's frames can differ, so each parses it itself
  const lookAt = (x: ReviewRow, k: string): VideoLook | null => {
    if (!look || look.key !== k) return null;
    const s = parseWhere(look.where, x.renders);
    if (s?.kind !== "video" || s.key !== k) return null;
    return { seconds: s.seconds, fraction: s.fraction, n: look.n, scroll: x.id === r.id };
  };
  const vid = (x: ReviewRow, k: string) => x.renders.videos?.[k]
    ? <LookVideo key={x.id + k} slug={slug} h={x.renders.videos[k]} look={lookAt(x, k)} />
    : <div className="muted" style={{ fontSize: 13, padding: 20, border: "1px dashed var(--chalk)", borderRadius: "var(--radius-view)" }}>{x.renders.report?.skipped?.[k] ?? (BUSY.includes(x.state) ? "Rendering…" : "—")}</div>;
  const rows = other ? [r, other] : [r];
  // with tabs in the motion column, the other columns' labels sit on the tabs' baseline, so the videos line up
  const tabbed = rows.some((x) => Object.keys(x.renders.tests ?? {}).length > 0);
  const head = (text: string) => tabbed
    ? <div style={{ minHeight: 48, display: "flex", alignItems: "flex-end" }}><span className="label">{text}</span></div>
    : <span className="label">{text}</span>;
  return (
    <section style={{ marginBottom: 20 }}>
      {rows.map((x, i) => (
        <div key={x.id} style={{ marginBottom: 16 }}>
          {other && <span className="label">{i === 0 ? "THIS REVIEW" : "COMPARED WITH"} · {new Date(x.created).toLocaleString()}</span>}
          <div style={{ display: "grid", gridTemplateColumns: "0.75fr 1.35fr 1fr", gap: 12, alignItems: "start" }}>
            <div>{head("TURNTABLE")}{vid(x, "turntable")}</div>
            <div>{i === 0 ? <MotionTabs rows={rows} motion={motion} setMotion={setMotion} />
                : head(motion ? `${(x.renders.tests?.[motion]?.label ?? motion).toUpperCase()} TEST` : "WALK")}
              {motion && !x.renders.tests?.[motion]
                ? <div className="muted" style={{ fontSize: 13, padding: 20, border: "1px dashed var(--chalk)", borderRadius: "var(--radius-view)" }}>Not in this version</div>
                : (() => {
                  const k = motion ? `test_${motion}` : "walk";
                  const h = x.renders.videos?.[k];
                  return h ? <MotionVideo key={x.id + k} slug={slug} h={h} m={motion ? x.renders.tests?.[motion]?.motion : x.renders.motion}
                                          seekRef={i === 0 ? seekRef : undefined} look={lookAt(x, k)} /> : vid(x, k);
                })()}
              {motion && x.renders.tests?.[motion] && <p className="muted" style={{ fontSize: 12 }}>{x.renders.tests[motion].about}</p>}</div>
            <div>{head("TALKING CLOSE-UP")}{vid(x, "talk")}{x.renders.talk_line && <p className="muted" style={{ fontSize: 12 }}>“{x.renders.talk_line}”</p>}</div>
          </div>
          <span className="label" style={{ marginTop: 12, display: "block" }}>EXPRESSIONS</span>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(6, minmax(0, 1fr))", gap: 8 }}>
            {Object.entries(x.renders.expressions ?? {}).sort(([a], [b]) => EXPR_ORDER.indexOf(a) - EXPR_ORDER.indexOf(b)).map(([k, h]) => (
              <figure key={k} style={{ margin: 0 }}><img src={blobUrl(slug, h, "png")} alt={`${k} expression`} style={{ width: "100%", borderRadius: 8, border: "var(--hairline)" }} />
                <figcaption className="mono" style={{ fontSize: 11, textAlign: "center" }}>{k}</figcaption></figure>
            ))}
            {!Object.keys(x.renders.expressions ?? {}).length && <span className="muted" style={{ fontSize: 13 }}>{x.renders.report?.skipped?.expressions ?? (BUSY.includes(x.state) ? "Rendering…" : "—")}</span>}
          </div>
        </div>
      ))}
    </section>
  );
}

const ANGLE = (i: number, n: number) => `${Math.round((i * 360) / n)}°`;

/** The references beside the renders: one reference image large, next to the turntable at the angle you pick, so the
 *  likeness can be judged side by side (VISION.md: characters should look like their references). */
function References({ slug, r, refs, own }: { slug: string; r: ReviewRow; refs: Ref[]; own: boolean }) {
  const [pick, setPick] = useState(0);
  const [angle, setAngle] = useState(0);
  const turn = r.renders.stills?.turntable ?? [];
  if (!refs.length)
    return <p className="muted" style={{ fontSize: 13, margin: "-8px 0 20px" }}>No reference images yet: add them in Style{own ? " or the character's refs folder" : ""}, and the next review is judged against them.</p>;
  const ref = refs[Math.min(pick, refs.length - 1)];
  const used = r.refs_used ? new Set(r.refs_used) : null;
  const gone = used ? [...used].filter((h) => !refs.some((x) => x.hash === h)).length : 0;
  return (
    <section className="panel ref-compare" aria-label="References side by side">
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <span className="label" style={{ margin: 0 }}>REFERENCES · SIDE BY SIDE</span>
        <span className="muted" style={{ fontSize: 13 }}>
          {used ? `This review was judged against ${used.size} reference image${used.size === 1 ? "" : "s"}` : "Not reviewed against references yet"}
          {gone ? ` (${gone} since removed or replaced)` : ""}.</span>
      </div>
      <div className="ref-compare-pair">
        <figure><span className="label">{ref.own ? "CHARACTER REFERENCE" : "STYLE REFERENCE"} · {ref.name}</span>
          <img src={blobUrl(slug, ref.hash)} alt={`Reference ${ref.name}`} /></figure>
        <figure><span className="label">TURNTABLE · {turn.length ? ANGLE(angle, turn.length) : "not rendered"}</span>
          {turn.length ? <img src={blobUrl(slug, turn[Math.min(angle, turn.length - 1)], "png")} alt={`Turntable at ${ANGLE(angle, turn.length)}`} />
            : <div className="muted" style={{ fontSize: 13, padding: 20, border: "1px dashed var(--chalk)", borderRadius: "var(--radius-view)" }}>{BUSY.includes(r.state) ? "Rendering…" : "—"}</div>}</figure>
      </div>
      <div className="ref-compare-picks">
        <div role="group" aria-label="Reference image">
          {refs.map((x, i) => (
            <button key={x.hash + i} type="button" className={i === pick ? "on" : ""} aria-pressed={i === pick} title={x.path} onClick={() => setPick(i)}>
              <img src={blobUrl(slug, x.hash)} alt="" />{used?.has(x.hash) && <span className="dot ink" aria-label="given to the review" />}</button>
          ))}
        </div>
        {turn.length > 1 && <div role="group" aria-label="Turntable angle">
          {turn.map((h, i) => (
            <button key={h + i} type="button" className={i === angle ? "on" : ""} aria-pressed={i === angle} title={ANGLE(i, turn.length)} onClick={() => setAngle(i)}>
              <img src={blobUrl(slug, h, "png")} alt="" /></button>
          ))}
        </div>}
      </div>
    </section>
  );
}

/** An issue's ``where``: a link to the still or the moment in a video it names (the still opens under the issue), or
 *  plain text when it names none of the review's renders. */
function Where({ spot, text, open, onStill, onLook }: { spot: Spot | null; text: string; open: boolean; onStill: () => void;
  onLook: (where: string, s: Extract<Spot, { kind: "video" }>) => void }) {
  if (!spot) return <>{text}</>;
  return spot.kind === "still"
    ? <button type="button" className="frame-link where-link" aria-expanded={open} title={`${open ? "Hide" : "Show"} ${spot.label}`} onClick={onStill}>{text}</button>
    : <button type="button" className="frame-link where-link" title={`Show ${spot.label}${spot.seconds != null || spot.fraction != null ? ", paused" : ""}`}
              onClick={() => onLook(text, spot)}>{text}</button>;
}

/** An issue's still, and beside it the same still in ``against`` (the review compared with, else the one these issues
 *  were compared with) when it has one, so a fix can be judged against the version before. */
function IssueStill({ slug, spot, where, r, against }: { slug: string; spot: Extract<Spot, { kind: "still" }>; where: string; r: ReviewRow; against?: ReviewRow }) {
  const was = against ? parseWhere(where, against.renders) : null;
  const fig = (label: string, h: string, alt: string) => (
    <figure className="issue-still"><img src={blobUrl(slug, h, "png")} alt={alt} /><figcaption className="mono">{label}</figcaption></figure>);
  if (!against || was?.kind !== "still") return fig(spot.label, spot.hash, spot.label);
  const when = (x: ReviewRow) => new Date(x.created).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return (
    <div className="issue-stills">
      {fig(`this review · ${spot.label}`, spot.hash, `${spot.label}, this review`)}
      {fig(`${when(against)}${against.created > r.created ? " (later)" : ""} · ${was.label}`, was.hash, `${was.label}, the review of ${when(against)}`)}
    </div>
  );
}

function Issues({ slug, r, target, onDone, onLook, against }: { slug: string; r: ReviewRow; target: string; onDone: () => void;
  onLook: (where: string, s: Extract<Spot, { kind: "video" }>) => void; against?: ReviewRow }) {
  const [picked, setPicked] = useState<number[]>([]);
  const [still, setStill] = useState<number | null>(null);   // the issue whose still is open under it
  const [extra, setExtra] = useState("");
  const fix = useMutation({ mutationFn: () => api(`/projects/${slug}/reviews/${r.id}/fix/`, { json: { issues: picked, extra } }),
    onSuccess: () => { setPicked([]); onDone(); } });
  const issues = r.ai.issues ?? [];
  const order = { high: 0, medium: 1, low: 2 };
  const ch = r.issue_changes;
  const earlier = (i: number) => ch?.still.find((x) => x.after === i)?.before;
  return (
    <section className="panel" style={{ padding: 16, marginBottom: 20 }}>
      <span className="label">ISSUES · {issues.length}{ch ? ` · against the review of ${new Date(ch.against_created).toLocaleString()}: ${issueCounts(ch)}` : ""}</span>
      {issues.length === 0 && <p className="muted">None found.</p>}
      <table className="table"><tbody>
        {issues.map((it, i) => ({ it, i, spot: parseWhere(it.where, r.renders), age: issueAgeLabel(r.issue_age?.[i]) }))
          // most severe first; within a severity, the ones there longest
          .sort((a, b) => order[a.it.severity] - order[b.it.severity] || (r.issue_age?.[b.i]?.versions ?? 1) - (r.issue_age?.[a.i]?.versions ?? 1))
          .map(({ it, i, spot, age }) => (
          <tr key={i}>
            <td style={{ width: 28, verticalAlign: "top" }}><input type="checkbox" checked={picked.includes(i)} aria-label={`Fix: ${it.what}`}
              onChange={(e) => setPicked(e.target.checked ? [...picked, i] : picked.filter((x) => x !== i))} /></td>
            <td style={{ width: 90, verticalAlign: "top" }}><span className="chip"><span className={`dot ${it.severity === "high" ? "" : it.severity === "medium" ? "pencil" : "ink"}`} />{it.severity}</span></td>
            <td style={{ whiteSpace: "normal" }}>
              <div style={{ color: "var(--ink)" }}>{it.what}</div>
              <div className="muted" style={{ fontSize: 13 }}>{it.aspect.replace(/_/g, " ")} · <Where spot={spot} text={it.where} open={still === i}
                onStill={() => setStill(still === i ? null : i)} onLook={onLook} />
                {ch && <> · <span className={`issue-tag${ch.status[i] === "still" ? " still" : ""}`} title={(age.stubborn ? `Found in ${r.issue_age![i].versions} reviews in a row: the fixes so far haven't reached it. ` : "")
                    + (earlier(i) ? `Earlier: “${earlier(i)!.what}”` : "Not in the previous review")}>
                  {ch.status[i] === "still" && age.stubborn && <span className="dot" aria-hidden />}
                  {ch.status[i] === "still" ? `still there${age.text ? ` · ${age.text}` : ""}` : "new"}</span></>}</div>
              {spot?.kind === "still" && still === i && <IssueStill slug={slug} spot={spot} where={it.where} r={r} against={against} />}
              <div style={{ fontSize: 13, marginTop: 4 }}>Fix: {it.fix}</div>
            </td>
          </tr>
        ))}
      </tbody></table>
      {ch && ch.fixed.length > 0 && (
        <div style={{ marginTop: 10 }}>
          <span className="mono" style={{ fontSize: 12 }}>FIXED SINCE THE PREVIOUS REVIEW · {ch.fixed.length}</span>
          <ul className="fixed-issues">{ch.fixed.map((x, k) => <li key={k}><span className="issue-tag">fixed</span> {x.what} <span className="muted">· {x.aspect.replace(/_/g, " ")} · {x.where}</span></li>)}</ul>
          <p className="muted" style={{ fontSize: 12, margin: 0 }}>Matched by aspect and wording, not by what the agent reported.</p>
        </div>
      )}
      {issues.length > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: 10, marginTop: 10 }}>
          <input className="input" value={extra} onChange={(e) => setExtra(e.target.value)} placeholder="Anything to add for the agent (optional)" />
          <button className="btn" disabled={!picked.length || fix.isPending || !r.current} onClick={() => fix.mutate()}
            title={r.current ? "Claude Code makes the chosen fixes on this file; you review the result" : "This review is of an earlier version"}>
            Fix {picked.length || ""} with agent</button>
        </div>
      )}
      {(fix.error as Error | null) && <p className="error">{(fix.error as Error).message}</p>}
      {fix.isSuccess && <p className="muted" style={{ fontSize: 13 }}>The agent is working; its change appears below for review. Then review the new version.</p>}
      <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>Target: {target}</p>
    </section>
  );
}

const STATE_LABEL: Record<RoundRow["state"], string> = { pending: "waiting for you", approved: "approved", rejected: "rejected", conflict: "conflict (another round was approved)" };
const mean = (s: Record<string, number>, focus: string[]) => {
  const v = (focus.length ? focus : Object.keys(s)).map((a) => s[a]).filter((x): x is number => typeof x === "number");
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
};

/** Fix rounds overnight: on Modal, with nothing needed from the Mac. Each round, an agent fixes this review's issues
 *  in the focus (then the last round's), the result is rendered and reviewed; every round is a change to decide on. */
function RunRounds({ slug, r, target, busy }: { slug: string; r: ReviewRow; target: string; busy: boolean }) {
  const qc = useQueryClient();
  const budget = useBudget(slug).data;
  const aspects = Array.from(new Set((r.ai.issues ?? []).map((i) => i.aspect)));
  const [focus, setFocus] = useState<string[]>(aspects);
  const [rounds, setRounds] = useState(3);
  const [gpu, setGpu] = useState(60);
  const [usage, setUsage] = useState(20);
  const m = useMutation({ mutationFn: () => api(`/projects/${slug}/reviews/${r.id}/rounds/`, { json: { focus, rounds, cap: { gpu_minutes: gpu, usage_usd: usage } } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reviews", slug, target] }) });
  const num = (v: number, set: (n: number) => void, min: number, max: number, label: string, step = 1) =>
    <input className="input" type="number" min={min} max={max} step={step} value={v} aria-label={label} style={{ width: 84 }}
      onChange={(e) => set(Math.max(min, Math.min(max, +e.target.value || min)))} />;
  return (
    <section className="panel" style={{ padding: 16, marginBottom: 20 }}>
      <span className="label">FIX ROUNDS OVERNIGHT</span>
      <p className="muted" style={{ fontSize: 13, margin: "2px 0 12px" }}>Runs on Modal with the Mac closed. Each round, Claude Code fixes the issues in the focus (round 1 from this
        review, then from the last round's), and the result is rendered and reviewed. It stops early when the reviewer says it reads as human, when the
        focus scores stop improving, or at a cap. Every round arrives as a change with its review: approve at most one.</p>
      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "center", marginBottom: 12 }}>
        <span className="mono" style={{ fontSize: 12 }}>FOCUS</span>
        {aspects.map((a) => (
          <label key={a} style={{ fontSize: 13, display: "flex", gap: 4, alignItems: "center", textTransform: "capitalize" }}>
            <input type="checkbox" checked={focus.includes(a)} onChange={(e) => setFocus(e.target.checked ? [...focus, a] : focus.filter((x) => x !== a))} />
            {a.replace(/_/g, " ")}</label>
        ))}
      </div>
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "center" }}>
        <label className="mono" style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>ROUNDS {num(rounds, setRounds, 1, 10, "Rounds")}</label>
        <label className="mono" style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>GPU MINUTES AT MOST {num(gpu, setGpu, 5, 600, "GPU minutes cap", 5)}</label>
        <label className="mono" style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>PLAN USAGE AT MOST ${num(usage, setUsage, 1, 200, "Plan usage cap (dollars)")}</label>
        <span style={{ flex: 1 }} />
        <button className="btn btn-primary" disabled={!focus.length || m.isPending || busy}
          title={busy ? "Fix rounds are already running on this file" : undefined}
          onClick={() => okToSpend(budget, "fix rounds (an agent, and review renders on a GPU, each round)") && m.mutate()}>
          {m.isPending ? "Starting…" : `Run ${rounds} fix round${rounds === 1 ? "" : "s"}`}</button>
      </div>
      <p className="muted" style={{ fontSize: 12, margin: "10px 0 0" }}>About $0.15–0.25 of GPU per round for the review renders, plus the agent's and the reviewer's plan usage.</p>
      {(m.error as Error | null) && <p className="error" style={{ margin: "8px 0 0" }}>{(m.error as Error).message}</p>}
    </section>
  );
}

function Rounds({ slug, target, runs, reviews, onOpen }: { slug: string; target: string; runs: RoundsJob[]; reviews: ReviewRow[]; onOpen: (review: number) => void }) {
  const qc = useQueryClient();
  const start = (j: RoundsJob) => reviews.find((x) => x.id === j.review);
  // the change card's own decision: approve writes the round's file as a new revision; reject drops it
  const decide = useMutation({
    mutationFn: ({ item, d }: { item: number; d: "approve" | "reject" }) => api(`/changeset-items/${item}/${d}/`, { method: "POST" }),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["reviews", slug, target] });
      qc.invalidateQueries({ queryKey: ["changesets", slug] });
      qc.invalidateQueries({ queryKey: ["prod", slug] });
      qc.invalidateQueries({ queryKey: ["jobs", slug] });
      qc.invalidateQueries({ queryKey: ["project", slug] });
    } });
  return (
    <section className="panel" style={{ padding: 16, marginBottom: 20 }}>
      <span className="label">FIX ROUNDS</span>
      {runs.map((j) => {
        const s0 = start(j) ? mean(start(j)!.ai.scores ?? {}, j.focus) : null;
        const running = RUNNING.includes(j.status);
        return (
          <div key={j.job} style={{ borderTop: "var(--hairline)", paddingTop: 10, marginTop: 10 }}>
            <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
              <span className="mono" style={{ fontSize: 12 }}>{new Date(j.created).toLocaleString()} · focus {j.focus.length ? j.focus.map((a) => a.replace(/_/g, " ")).join(", ") : "all"}
                {j.cap.rounds ? ` · up to ${j.cap.rounds} rounds` : ""}{j.control === "computer_use" ? " · computer use" : " · scripts"}
                {j.campaign ? ` · run ${j.campaign.run} until every score is ${j.campaign.target}+${j.campaign.ended ? ` (ended: ${j.campaign.ended.replace(/_/g, " ")})` : ""}` : ""}</span>
              {running ? <span className="chip"><span className="dot ink pulse" />{j.message || "Queued"}</span>
                : j.status === "failed" ? <span className="chip"><span className="dot" />Failed</span>
                : <span className="chip"><span className="dot ink" />Stopped: {j.stopped_text ?? j.stopped ?? "done"}</span>}
              {j.cost_usd != null && !running && <span className="muted" style={{ fontSize: 12 }}>plan usage ${j.cost_usd.toFixed(2)}</span>}
            </div>
            {j.error && <p className="error" style={{ fontSize: 13 }}>{j.error}</p>}
            {j.rounds.length > 0 && <table className="table rounds-table" style={{ marginTop: 8 }}><tbody>
              {j.rounds.map((x, i) => {
                const s = mean(x.scores, j.focus), prev = i ? mean(j.rounds[i - 1].scores, j.focus) : s0;
                const delta = s != null && prev != null ? s - prev : null;
                return (
                  <tr key={x.review}>
                    <td className="mono" style={{ width: 80 }}>Round {i + 1}</td>
                    <td style={{ width: 150 }}>{VERDICT[x.verdict] ?? "—"}</td>
                    <td className="mono" style={{ width: 150 }}>focus {s != null ? s.toFixed(1) : "—"}{delta ? <span className={delta < 0 ? "worse" : undefined}> ({delta > 0 ? "+" : "−"}{Math.abs(delta).toFixed(1)})</span> : null}</td>
                    <td style={{ whiteSpace: "normal" }}>{x.summary}
                      {(() => { const rv = reviews.find((o) => o.id === x.review);
                        const li = roundIssues(rv?.issue_changes, rv?.ai.issues ?? []);
                        return li.text ? <div className="round-motion"><span className={li.worse ? "worse" : undefined} title={li.title || undefined}>
                          {li.text} since {i ? `round ${i}` : "the start"}</span></div> : null; })()}
                      {(x.motion ?? []).length > 0 && <div className="round-motion">
                        {x.motion!.map((m) => <span key={m.key} className={m.counts?.new ? "worse" : undefined}
                          title={[...m.fixed.map((t) => `Fixed: ${t}`), ...m.new.map((t) => `New: ${t}`)].join("\n") || undefined}>
                          {motionSince(m, m.label, i ? `round ${i}` : "the start")}</span>)}</div>}</td>
                    <td style={{ width: 200 }} className="muted">{x.state === "pending" && x.stale
                      ? (j.rounds.some((o) => o.state === "approved") ? "another round was approved" : "the file has changed since")
                      : STATE_LABEL[x.state]}</td>
                    <td style={{ width: 110 }}><button className="btn btn-text" onClick={() => onOpen(x.review)}>Open review</button></td>
                    <td className="round-decide">{x.state === "pending" && <>
                      <button className="btn btn-primary btn-small" disabled={decide.isPending || x.stale}
                        title={x.stale ? "This round was made from an earlier version of the file: approving it would conflict"
                          : `${x.path ?? "The file"} becomes round ${i + 1}'s version (a new revision); the other rounds of this run conflict`}
                        onClick={() => decide.mutate({ item: x.item, d: "approve" })}>Approve</button>
                      <button className="btn btn-secondary btn-small" disabled={decide.isPending}
                        onClick={() => decide.mutate({ item: x.item, d: "reject" })}>Reject</button></>}</td>
                  </tr>
                );
              })}
            </tbody></table>}
            {(() => { const sm = runMotionSummary(j.motion ?? []);
              return sm.text ? <p className={`round-motion-summary${sm.trend === "worse" ? " worse" : ""}`}>{sm.text}</p> : null; })()}
            {(decide.error as Error | null) && <p className="error" style={{ fontSize: 13 }}>{(decide.error as Error).message}</p>}
            {j.rounds.some((x) => x.state === "pending" && !x.stale) && <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>
              Approve makes {j.rounds.find((x) => x.path)?.path ?? "the file"} that round's version, as a new revision; the other rounds of this run then conflict.
              Open a round's review first to see its renders and motion check; the same decision is on its change card below.</p>}
          </div>
        );
      })}
    </section>
  );
}

function Approve({ slug, r, target }: { slug: string; r: ReviewRow; target: string }) {
  const qc = useQueryClient();
  const m = useMutation({ mutationFn: () => api(`/projects/${slug}/reviews/${r.id}/approve/`, { json: {} }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reviews", slug, target] }) });
  return (
    <section className="panel" style={{ padding: 16, display: "flex", gap: 14, alignItems: "center" }}>
      <span style={{ flex: 1 }}>Happy with this version? Approving records it as the approved look{target.startsWith("style/") ? " of this base model, the starting point for new characters" : ""}.</span>
      <button className="btn btn-primary" disabled={m.isPending} onClick={() => m.mutate()}>Approve this version</button>
      {(m.error as Error | null) && <span className="error">{(m.error as Error).message}</span>}
    </section>
  );
}

const ASPECT_ORDER = ["proportions", "silhouette", "face", "expressions", "eyes", "hands", "motion", "feet_contact", "materials_and_line"];

/** Each aspect's score across the reviewed versions, oldest to newest: one small line per aspect (small multiples,
 *  all on the same 0–10 scale), so iteration shows progress. Click a point to open that version's review. */
function ScoreHistory({ points, onPick }: { points: HistoryPoint[]; onPick: (review: number) => void }) {
  const aspects = Array.from(new Set(points.flatMap((p) => Object.keys(p.scores))))
    .sort((a, b) => (ASPECT_ORDER.indexOf(a) + 1 || 99) - (ASPECT_ORDER.indexOf(b) + 1 || 99) || a.localeCompare(b));
  const W = 220, H = 60, PAD = 7;
  const x = (i: number) => PAD + (points.length === 1 ? (W - 2 * PAD) / 2 : (i * (W - 2 * PAD)) / (points.length - 1));
  const y = (v: number) => H - PAD - (v / 10) * (H - 2 * PAD);
  const when = (p: HistoryPoint) => new Date(p.created).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const motion = motionSeries(points);
  return (
    <section className="panel score-history">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 16, flexWrap: "wrap" }}>
        <span className="label" style={{ margin: 0 }}>SCORES ACROSS {points.length} REVIEWED VERSIONS · OLDEST → NEWEST</span>
        <span className="mono">{points.map((p, i) => `v${i + 1} ${VERDICT[p.verdict] ?? "—"}`).join("  ·  ")}</span>
      </div>
      <div className="score-history-grid">
        {aspects.map((a) => {
          const vals = points.map((p) => p.scores[a]);
          const known = vals.map((v, i) => ({ v, i })).filter((d): d is { v: number; i: number } => typeof d.v === "number");
          const first = known[0]?.v, last = known[known.length - 1]?.v;
          const delta = first != null && last != null && known.length > 1 ? last - first : null;
          return (
            <div key={a} className="score-history-row">
              <span className="score-history-name">{a.replace(/_/g, " ")}</span>
              <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${a}: ${known.map((d) => `v${d.i + 1} ${d.v}`).join(", ")}`}>
                <line x1={PAD} x2={W - PAD} y1={y(0)} y2={y(0)} stroke="var(--chalk)" strokeWidth={1} />
                <polyline fill="none" stroke="var(--ink)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
                  points={known.map((d) => `${x(d.i)},${y(d.v)}`).join(" ")} />
                {known.map((d) => {
                  const p = points[d.i];
                  return (
                    <g key={d.i} style={{ cursor: "pointer" }} onClick={() => onPick(p.review)}>
                      <title>{`v${d.i + 1} · ${when(p)} · ${a.replace(/_/g, " ")} ${d.v}/10 · ${VERDICT[p.verdict] ?? ""}${p.approved ? " · approved" : ""}${p.current ? " · current version" : ""}`}</title>
                      <circle cx={x(d.i)} cy={y(d.v)} r={12} fill="transparent" />
                      <circle cx={x(d.i)} cy={y(d.v)} r={4} fill={p.current ? "var(--ink)" : "var(--sheet)"} stroke="var(--ink)" strokeWidth={2} />
                      {p.approved && <circle cx={x(d.i)} cy={y(d.v)} r={8} fill="none" stroke="var(--ink)" strokeWidth={1.2} />}
                    </g>
                  );
                })}
              </svg>
              <span className="mono score-history-value">{last ?? "–"}{delta ? <span className={delta < 0 ? "worse" : undefined}> ({delta > 0 ? "+" : "−"}{Math.abs(delta)})</span> : null}</span>
            </div>
          );
        })}
      </div>
      <p className="muted" style={{ fontSize: 12, margin: "8px 0 0" }}>Each line is 0–10. Filled point: the current version; ringed: an approved version. Click a point to open its review.</p>
      {motion.length > 0 && <>
        <span className="label" style={{ margin: "18px 0 0", display: "block" }}>MOTION CHECK ACROSS THE SAME VERSIONS · MEASURED ON THE RIG · LOWER IS BETTER</span>
        <div className="score-history-grid">
          {motion.map((m) => {
            const known = m.values.map((v, i) => ({ v, i })).filter((d): d is { v: number; i: number } => d.v != null);
            const first = known[0]?.v, last = known[known.length - 1]?.v;
            const delta = first != null && last != null && known.length > 1 ? Math.round(last - first) : null;
            const ym = (v: number) => H - PAD - (v / m.max) * (H - 2 * PAD);
            const fmt = (v: number) => m.unit === "mm" ? `${Math.round(v)} mm` : `${v}`;
            return (
              <div key={m.key} className="score-history-row">
                <span className="score-history-name">{m.label}</span>
                <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${m.label}: ${known.map((d) => `v${d.i + 1} ${fmt(d.v)}`).join(", ")}`}>
                  <line x1={PAD} x2={W - PAD} y1={ym(0)} y2={ym(0)} stroke="var(--chalk)" strokeWidth={1} />
                  <polyline fill="none" stroke="var(--ink)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
                    points={known.map((d) => `${x(d.i)},${ym(d.v)}`).join(" ")} />
                  {known.map((d) => {
                    const p = points[d.i];
                    return (
                      <g key={d.i} style={{ cursor: "pointer" }} onClick={() => onPick(p.review)}>
                        <title>{`v${d.i + 1} · ${when(p)} · ${m.label} ${fmt(d.v)}${p.current ? " · current version" : ""}`}</title>
                        <circle cx={x(d.i)} cy={ym(d.v)} r={12} fill="transparent" />
                        <circle cx={x(d.i)} cy={ym(d.v)} r={4} fill={p.current ? "var(--ink)" : "var(--sheet)"} stroke="var(--ink)" strokeWidth={2} />
                        {p.approved && <circle cx={x(d.i)} cy={ym(d.v)} r={8} fill="none" stroke="var(--ink)" strokeWidth={1.2} />}
                      </g>
                    );
                  })}
                </svg>
                <span className="mono score-history-value">{last != null ? fmt(last) : "–"}{delta ? <span className={delta > 0 ? "worse" : undefined}> ({delta > 0 ? "+" : "−"}{Math.abs(delta)})</span> : null}</span>
              </div>
            );
          })}
        </div>
        <p className="muted" style={{ fontSize: 12, margin: "8px 0 0" }}>Each line on its own scale, from 0. A version whose review didn&apos;t measure it has no point.</p>
      </>}
    </section>
  );
}
