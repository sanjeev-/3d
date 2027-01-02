import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, blobUrl } from "../api";
import { TakeCircle } from "../doodles";
import { motionShotSinceLine, motionSince, roundsBriefLine, type MotionRow, type MotionShotSince, type RoundsBrief } from "../motion";
import { continuitySinceLine, type ContinuitySince } from "../board";
import { dialogueSinceLine, type DialogueSince } from "../recording";
import { stamp } from "../time";

type At = { at: string };
type Activity = {
  hours: number; since: string; until: string; waiting_approval: number;
  counts: { revisions: number; approvals: number; renders: number; work: number; imports: number; reviews: number; dialogue: number; continuity: number; motion?: number };
  revisions: (At & { number: number; message: string; author: string; files: number; by_agent: boolean })[];
  approvals: (At & { kind: "change" | "look" | "script_fix" | "shot" | "shot_list" | "note"; what: string; target: string; state: string; by: string | null })[];
  renders: (At & { id: number; shot: string; quality: string; poster: string | null; status: string })[];
  work: (At & { id: string; type: string; label: string; target: string; status: string; message: string; error: string; cost_usd: string; waiting: boolean;
    /** A fix-round run (character.rounds) in brief: why it stopped, its best round against the start, its motion. */
    rounds?: RoundsBrief })[];
  imports: (At & { id: number; source: string; summary: Record<string, number>; by: string | null;
    /** Scenes it added, changed or removed, and the shots whose lines a change touched. */
    scenes?: { id: string; change: "added" | "changed" | "removed"; order: number; heading: string; moved: boolean; shots: string[] }[] })[];
  /** Finished reviews that measured motion: the walk's and each test's check against the previous version's review. */
  reviews: (At & { review: number; target: string; name: string; verdict: string | null; proposal: boolean;
                   proposal_state: string | null; motion: MotionRow[] })[];
  /** Takes added to shots in the window, by character, with their lines recorded before and after. */
  dialogue: DialogueSince[];
  /** Continuity issues new or gone over the window, by scene (the files at its start against its end). */
  continuity?: { scenes: ContinuitySince[]; new: number; gone: number };
  motion?: { shots: MotionShotSince[]; new: number; gone: number };
};
/** Everything waiting for your answer (backend production.waiting), whatever the window. */
type Waiting = { total: number; counts: Record<string, number>;
  rows: WaitingRow[] };
/** ``approve``: decide it right here (a proposed start frame, a scene's proposed shots): the same request as the
 *  Performance panel's or the shot editor's Approve, refused there when the proposal changed; ``writes`` says what it does. */
type Approve = { path: string; method: "POST" | "PUT"; json: Record<string, unknown>; label: string; writes: string };
type WaitingRow = { kind: "rounds" | "changes" | "dialogue" | "shots" | "script" | "notes"; target: string; count: number; at: string | null; text: string; what: string;
  approve?: Approve;
  review?: number | null;                                                   // rounds: the best round's review
  proposals?: { key: string; name: string; scenes: number[]; quote: string; approve: Approve }[] };   // script: each name the script needs
const WAITING_LABEL: Record<WaitingRow["kind"], string> = {
  rounds: "Fix rounds", changes: "Changes", dialogue: "Dialogue timing", shots: "Shots", script: "From the script", notes: "Notes" };
const WINDOWS: [number, string][] = [[24, "Since yesterday"], [72, "3 days"], [168, "7 days"]];
const STATE: Record<string, string> = { approved: "Approved", rejected: "Rejected", conflict: "Conflict", withdrawn: "Approved, then withdrawn", open: "Open", resolved: "Resolved" };
const COUNT_WORDS: [keyof Activity["counts"], string][] = [
  ["revisions", "revision"], ["approvals", "decision"], ["renders", "render"], ["work", "agent or review job"], ["reviews", "review"],
  ["imports", "script import"], ["dialogue", "dialogue take"], ["continuity", "continuity change"], ["motion", "motion check change"],
];

/** Where a waiting row is decided. */
function waitingLink(r: WaitingRow): string {
  if (r.kind === "script") return `../${r.target}`;                       // characters | sets
  if (r.kind === "shots") return `../${r.target}`;                        // scenes/script/<scene>
  if (r.kind === "rounds") return reviewLink(r.target) + (r.review ? `?review=${r.review}` : "");   // compare the rounds there
  return targetLink(r.target);
}

/** One row of Waiting for you: a link to where it's decided and, for a proposal that can be decided here, Approve
 *  with what it writes (for what the script needs, one per name, with the script's own words). */
function WaitingItem({ slug, r }: { slug: string; r: WaitingRow }) {
  return (
    <div className="changes-row">
      <span className="mono changes-at">{WAITING_LABEL[r.kind].toUpperCase()}</span>
      <div>
        <div className={r.approve ? "waiting-decide" : undefined}>
          <Link to={waitingLink(r)} className="changes-body">
            <span className="changes-main"><span className="dot" />{r.text}</span>
            {r.what && <span className="muted" style={{ fontSize: 13 }}>{r.what}</span>}
          </Link>
          {r.approve && <ApproveHere slug={slug} a={r.approve} />}
        </div>
        {r.proposals && r.proposals.length > 0 && <ul className="waiting-proposals">
          {r.proposals.map((x) => (
            <li key={x.key} className="waiting-decide">
              <span><span style={{ color: "var(--ink)" }}>{x.name}</span>
                {x.scenes.length > 0 && <span className="mono" style={{ fontSize: 11 }}> · scene{x.scenes.length === 1 ? "" : "s"} {x.scenes.join(", ")}</span>}
                {x.quote && <span className="muted" style={{ display: "block", fontSize: 13 }}>“{x.quote}”</span>}</span>
              <ApproveHere slug={slug} a={x.approve} />
            </li>))}
        </ul>}
      </div>
    </div>
  );
}

/** Approve, right here: the same request as the page where it's decided, refused there when the proposal changed
 *  since the list was shown (the error says so, and the list refreshes). */
function ApproveHere({ slug, a }: { slug: string; a: Approve }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api(a.path, { method: a.method, json: a.json }),
    onSettled: () => { for (const k of ["waiting", "activity", "prod", "reviews", "changesets"]) qc.invalidateQueries({ queryKey: [k, slug] }); },
  });
  return (
    <div className="waiting-approve">
      <button className="btn btn-secondary btn-small" disabled={m.isPending || m.isSuccess} onClick={() => m.mutate()}>
        {m.isPending ? "Approving…" : m.isSuccess ? "Approved" : a.label}</button>
      <span className="muted">{a.writes}</span>
      {(m.error as Error | null) && <span className="error">{(m.error as Error).message}</span>}
    </div>
  );
}

/** A review's page: the base model's or character's Review page. */
function reviewLink(t: string): string {
  if (t.startsWith("style/base/")) return `../${t}`;
  if (t.startsWith("characters/")) return `../${t}/review`;
  return targetLink(t);
}

function targetLink(t: string): string {
  if (t.startsWith("characters/") || t.startsWith("scenes/")) return `../${t}`;
  if (t.startsWith("settings/")) return `../sets/${t.split("/")[1]}`;
  if (t.startsWith("style/")) return "../style";
  if (t === "screenplay") return "../script";
  return "";
}

/** What changed in the project lately: revisions, approvals, renders, agent and review work, script imports. */
export default function Changes() {
  const { slug = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const hours = Number(params.get("hours") ?? 24);
  const q = useQuery({ queryKey: ["activity", slug, hours], queryFn: () => api<Activity>(`/projects/${slug}/activity/?hours=${hours}`), refetchInterval: 60_000 });
  const w = useQuery({ queryKey: ["waiting", slug], queryFn: () => api<Waiting>(`/projects/${slug}/waiting/`), refetchInterval: 60_000 });
  const d = q.data;
  const summary = d ? COUNT_WORDS.filter(([k]) => d.counts[k]).map(([k, w]) => `${d.counts[k]} ${w}${d.counts[k] === 1 ? "" : "s"}`).join(" · ") : "";
  return (
    <div style={{ maxWidth: 1100 }}>
      <div className="section-head">
        <div style={{ display: "flex", alignItems: "baseline", gap: 28, flexWrap: "wrap" }}>
          <h2>What changed</h2>
          <div className="tabs" role="tablist" aria-label="Window">
            {WINDOWS.map(([h, label]) => (
              <button key={h} role="tab" aria-selected={hours === h} className={hours === h ? "on" : ""}
                onClick={() => setParams(h === 24 ? {} : { hours: String(h) }, { replace: true })}>
                {hours === h && <TakeCircle />}<span style={{ position: "relative" }}>{label}</span>
              </button>
            ))}
          </div>
        </div>
        {d && <span className="mono">since {stamp(d.since)}</span>}
      </div>
      {q.isError && <p className="error">{(q.error as Error).message}</p>}
      {w.data && w.data.total > 0 && <section style={{ marginBottom: 8 }}>
        <div className="section-head" style={{ marginBottom: 8 }}><h3>Waiting for you</h3>
          <span className="mono">{w.data.total} to decide · Dolly proposes, you approve</span></div>
        {w.data.rows.map((r) => <WaitingItem key={`${r.kind}:${r.target}:${r.text}`} slug={slug} r={r} />)}
      </section>}
      {w.data && w.data.total === 0 && <p className="muted" style={{ marginTop: 0 }}>Nothing is waiting for you: no changes, proposals or open notes.</p>}
      {d && <>
        <p style={{ marginTop: w.data?.total ? 32 : 0 }}>
          {summary || <span className="muted">Nothing changed in this window.</span>}
          {d.waiting_approval > 0 && <> · <Link to="../jobs">{d.waiting_approval} job{d.waiting_approval === 1 ? "" : "s"} waiting for your approval</Link></>}
        </p>
        {d.imports.length > 0 && <Section title="Script imports">
          {d.imports.map((i) => {
            const parts = (["added", "changed", "removed"] as const).filter((k) => i.summary[k]).map((k) => `${i.summary[k]} ${k}`);
            return <div key={i.id}>
              <Row at={i.at} main={`Imported ${i.source}`} to="../script" sub={parts.join(", ") || "no scene changes"} />
              {(i.scenes ?? []).length > 0 && <ul className="changes-scenes">
                {i.scenes!.map((sc) => (
                  <li key={`${sc.change}-${sc.id}`}>
                    <span className="mono">{sc.change.toUpperCase()}</span>
                    {sc.change === "removed" ? <span>{sc.heading || "Untitled scene"}</span>
                      : <Link to={`../scenes/script/${sc.id}`}>{sc.order + 1}. {sc.heading || "Untitled scene"}</Link>}
                    {sc.shots.length > 0 && <span className="muted">{sc.change === "removed"
                      ? `its shots ${sc.shots.join(", ")} no longer have a scene` : `lines changed in ${sc.shots.join(", ")}`}</span>}
                    {sc.moved && <span className="muted">moved</span>}
                  </li>))}
              </ul>}
            </div>;
          })}
        </Section>}
        {d.approvals.length > 0 && <Section title="Decisions">
          {d.approvals.map((a, i) => <Row key={i} at={a.at} main={a.what} to={targetLink(a.target)}
            sub={`${STATE[a.state] ?? a.state}${a.by ? ` by ${a.by}` : ""}${a.kind === "shot_list" ? "" : ` · ${a.target}`}`} />)}
        </Section>}
        {d.work.length > 0 && <Section title="Agent and review work">
          {d.work.map((w) => {
            const cost = Number(w.cost_usd) ? ` · $${Number(w.cost_usd).toFixed(2)}` : "";
            if (w.rounds) {                                   // a fix-round run: its outcome, on the Review page
              const line = roundsBriefLine(w.rounds, w.status, w.error);
              return <Row key={w.id} at={w.at} main={`${w.label} · ${w.rounds.target}`} mark={w.waiting} worse={line.worse}
                to={reviewLink(w.rounds.target) + (w.rounds.best ? `?review=${w.rounds.best.review}` : "")} sub={line.text + cost} />;
            }
            return <Row key={w.id} at={w.at} main={`${w.label} · ${w.target}`} to={targetLink(w.target)} mark={w.waiting}
              sub={`${w.waiting ? "Waiting for your approval" : w.status}${w.error ? `: ${w.error}` : w.message ? ` · ${w.message}` : ""}${cost}`} />;
          })}
        </Section>}
        {d.reviews?.length > 0 && <Section title="Reviews: the motion check">
          {d.reviews.map((r) => {
            const changed = r.motion.flatMap((m) => [...m.fixed.map((t) => `fixed: ${t}`), ...m.new.map((t) => `new: ${t}`)]);
            return <Row key={r.review} at={r.at} to={reviewLink(r.target)} mark={r.motion.some((m) => (m.counts?.new ?? 0) > 0)}
              main={`${r.name}${r.proposal ? " · a proposed version" : ""} · ${r.motion.map((m) => motionSince(m, m.label)).join(" · ")}`}
              sub={(changed.length ? changed.slice(0, 3).join(" · ") + (changed.length > 3 ? ` · and ${changed.length - 3} more` : "")
                : r.motion.some((m) => m.counts) ? "no change in what the check finds" : "the first measured version: nothing to compare with")
                + (r.proposal && r.proposal_state ? ` · ${r.proposal_state === "pending" ? "waiting for you" : r.proposal_state}` : "")} />;
          })}
        </Section>}
        {d.dialogue?.length > 0 && <Section title="Dialogue recorded">
          {d.dialogue.map((x) => {
            const l = dialogueSinceLine(x);
            return <Row key={`${x.character.slug}:${x.character.name}`} at={x.at} main={l.main} sub={l.sub} to={l.to} />;
          })}
        </Section>}
        {(d.continuity?.scenes.length ?? 0) > 0 && <Section title="Continuity">
          {d.continuity!.scenes.map((sc) => {
            const l = continuitySinceLine(sc);
            return <div key={sc.id}>
              <Row at={d.until} main={l.main} sub={l.sub} worse={l.worse} mark={l.worse} to={`../board?scene=${sc.id}`} />
              <ul className="changes-scenes">
                {[...sc.new.map((i) => ["NEW", i] as const), ...sc.gone.map((i) => ["GONE", i] as const)].map(([tag, i], k) => (
                  <li key={k}><span className="mono">{tag}</span><span className={tag === "GONE" ? "muted" : undefined}>{i.message}</span>
                    <span className="muted">{i.shots.join(", ")}</span></li>))}
              </ul>
            </div>;
          })}
        </Section>}
        {(d.motion?.shots.length ?? 0) > 0 && <Section title="Motion">
          {d.motion!.shots.map((s) => {
            const l = motionShotSinceLine(s);
            return <div key={s.shot}>
              <Row at={d.until} main={l.main} sub={l.sub} worse={l.worse} mark={l.worse} to={`../scenes/${s.shot}`} />
              <ul className="changes-scenes">
                {[...s.new.map((i) => ["NEW", i] as const), ...s.gone.map((i) => ["GONE", i] as const)].map(([tag, i], k) => (
                  <li key={k}><span className="mono">{tag}</span><span className={tag === "GONE" ? "muted" : undefined}>
                    {i.text.charAt(0).toUpperCase() + i.text.slice(1)}</span><span className="muted">{i.character}</span></li>))}
              </ul>
            </div>;
          })}
        </Section>}
        {d.renders.length > 0 && <Section title="Renders">
          <div className="changes-renders">
            {d.renders.map((r) => (
              <Link key={r.id} to={`../scenes/${r.shot}`} className="changes-render">
                <div className="board-frame">{r.poster ? <img src={blobUrl(slug, r.poster, "png")} alt={`${r.shot} render`} />
                  : <span className="muted" style={{ fontSize: 12 }}>{r.status}</span>}</div>
                <span className="mono" style={{ color: "var(--ink)" }}>{r.shot}</span>
                <span className="muted" style={{ fontSize: 12 }}>{r.quality} · {stamp(r.at)}</span>
              </Link>
            ))}
          </div>
        </Section>}
        {d.revisions.length > 0 && <Section title="Revisions">
          <table className="table"><tbody>
            {d.revisions.map((r) => (
              <tr key={r.number}><td className="mono" style={{ color: "var(--ink)", width: 60 }}>{r.number}</td><td>{r.message}</td>
                <td className="muted">{r.author}</td><td className="muted" style={{ whiteSpace: "nowrap" }}>{stamp(r.at)}</td></tr>
            ))}
          </tbody></table>
        </Section>}
      </>}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section style={{ marginTop: 40 }}><div className="section-head" style={{ marginBottom: 8 }}><h3>{title}</h3></div>{children}</section>;
}

function Row({ at, main, sub, to, mark = false, worse = false }: { at: string; main: string; sub: string; to: string; mark?: boolean; worse?: boolean }) {
  const body = <><span className="changes-main">{mark && <span className="dot" />}{main}</span>
    <span className={worse ? "changes-worse" : "muted"} style={{ fontSize: 13 }}>{sub}</span></>;
  return (
    <div className="changes-row">
      <span className="mono changes-at">{stamp(at)}</span>
      {to ? <Link to={to} className="changes-body">{body}</Link> : <span className="changes-body">{body}</span>}
    </div>
  );
}
