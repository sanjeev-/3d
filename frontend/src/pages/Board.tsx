import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { blobUrl, api } from "../api";
import { TakeCircle } from "../doodles";
import { useJobStream } from "../useJobStream";
import { boardCharacters, continuityByShot, continuityLabel, dialogueTag, forCharacter, inShot, needsYou, motionKindsTag, newContinuityLabel, type ContinuityIssue, type ShotContinuity, type ShotDialogue } from "../board";

type Status = "no_file" | "needs_review" | "ready" | "rendered";
type BoardShot = {
  slug: string; scene: string; scene_order: number; order: number; title: string; size: string; characters: string[]; frames: number;
  approved: boolean; has_file: boolean; script_changed: boolean; thumb: string | null; rendering: boolean; pending: number; status: Status;
  notes_open: number; signed_off: { by: string | null; at: string } | null;
  motion_issues: number | null;      // the motion check of the shot's characters (null: not measured yet)
  motion_kinds?: Record<string, number> | null;   // the same by kind (null: a sheet from before the kinds)
  dialogue?: ShotDialogue | null;    // its lines and how many have a recorded take (null: no dialogue)
  render: { id: number; quality: "preview" | "final"; poster: string | null; mp4: string | null; stale: boolean; created: string } | null;
};
type Issue = ContinuityIssue;
type Continuity = { scenes: { id: string; issues: Issue[]; unchecked: { shot: string; why: string }[] }[]; issues: number; new?: number; new_warnings?: number };
type BoardData = { script_imported: boolean; scenes: { id: string; order: number; heading: string; shots: number }[]; shots: BoardShot[];
  counts: Record<Status, number> & { notes_open?: number; signed_off?: number; motion_issues?: number; motion_kinds?: Record<string, number>; lines?: number; lines_recorded?: number; lines_lip_synced?: number; lines_off_voice?: number } };
type Filter = Status | "all" | "needs_you";
const STATUS: [Filter, string][] = [["all", "All"], ["needs_you", "Needs you"], ["needs_review", "Needs review"], ["ready", "Ready to render"], ["rendered", "Rendered"], ["no_file", "No file"]];
const LABEL: Record<Status, string> = { no_file: "No file", needs_review: "Needs review", ready: "Ready", rendered: "Rendered" };

/** Every shot of every scene, in script order: its latest render, its status and what's waiting for you. */
export default function Board() {
  const { slug = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const who = params.get("character") ?? "";                // one character's shots, or everyone
  useJobStream(true);
  const q = useQuery({ queryKey: ["board", slug], queryFn: () => api<BoardData>(`/projects/${slug}/board/`), refetchInterval: 30_000 });
  const cont = useQuery({ queryKey: ["continuity", slug], queryFn: () => api<Continuity>(`/projects/${slug}/continuity/`), staleTime: 60_000 });
  const issuesOf = (id: string) => (cont.data?.scenes.find((x) => x.id === id)?.issues ?? [])
    .filter((i) => !who || (i.character ?? "").toLowerCase() === who.toLowerCase());     // one character: theirs only
  const allByShot = continuityByShot((cont.data?.scenes ?? []).flatMap((x) => x.issues));
  const status = (params.get("status") ?? "all") as Filter;
  const scene = params.get("scene") ?? "";
  const set = (k: string, v: string) => { const n = new URLSearchParams(params); if (v) n.set(k, v); else n.delete(k); setParams(n, { replace: true }); };
  const d = q.data;
  if (q.isError) return <p className="error">{(q.error as Error).message}</p>;
  if (!d) return null;
  // one character's shots (?character=): each card with their own lines and the continuity issues that name them
  const shots = !who ? d.shots : d.shots.filter((s) => inShot(s, who)).map((s) => ({ ...s, dialogue: forCharacter(s, allByShot[s.slug], who).dialogue }));
  const byShot = !who ? allByShot : Object.fromEntries(d.shots.map((s) => [s.slug, forCharacter(s, allByShot[s.slug], who).continuity])
    .filter(([, c]) => c)) as Record<string, ShotContinuity>;
  const people = boardCharacters(d.shots);
  const inScene = shots.filter((s) => !scene || s.scene === scene);
  const mineLines = inScene.reduce((a, s) => [a[0] + (s.dialogue?.lines ?? 0), a[1] + (s.dialogue?.recorded ?? 0)], [0, 0]);
  const matches = (s: BoardShot, k: Filter) => k === "all" || (k === "needs_you" ? needsYou(s, byShot[s.slug]).length > 0 : s.status === k);
  const count = (k: Filter) => inScene.filter((s) => matches(s, k)).length;
  const shown = inScene.filter((s) => matches(s, status));
  const groups = d.scenes.filter((sc) => !scene || sc.id === scene).map((sc) => ({ sc, shots: shown.filter((s) => s.scene === sc.id) })).filter((g) => g.shots.length);
  return (
    <div>
      <div className="section-head">
        <h2>Review board</h2>
        <span className="mono">{d.shots.length} shots · {d.counts.rendered} rendered · {d.counts.needs_review} need review
          {d.counts.signed_off ? ` · ${d.counts.signed_off} approved` : ""}{d.counts.lines ? ` · ${d.counts.lines_recorded ?? 0} of ${d.counts.lines} lines recorded` : ""}{d.counts.lines_recorded ? ` · ${d.counts.lines_lip_synced ?? 0} lip synced` : ""}{d.counts.lines_off_voice ? ` · ${d.counts.lines_off_voice} off the voice` : ""}{d.counts.notes_open ? ` · ${d.counts.notes_open} open note${d.counts.notes_open === 1 ? "" : "s"}` : ""}{d.counts.motion_issues ? ` · ${d.counts.motion_issues} motion issue${d.counts.motion_issues === 1 ? "" : "s"}${Object.keys(d.counts.motion_kinds ?? {}).length ? ` (${motionKindsTag(d.counts.motion_issues, d.counts.motion_kinds).all})` : ""}` : ""}
          {cont.data ? ` · ${cont.data.issues} continuity note${cont.data.issues === 1 ? "" : "s"}` : ""}
          {cont.data?.new_warnings ? ` (${cont.data.new_warnings} new warning${cont.data.new_warnings === 1 ? "" : "s"} since yesterday)` : ""}</span>
      </div>
      {!d.script_imported ? <p className="muted">Import the screenplay (Script → Import from Scrivener) and split its scenes into shots to see them here.</p> : <>
        <div className="board-filters">
          <div className="tabs" role="tablist" aria-label="Status">
            {STATUS.map(([k, label]) => (
              <button key={k} role="tab" aria-selected={status === k} className={status === k ? "on" : ""} onClick={() => set("status", k === "all" ? "" : k)}>
                {status === k && <TakeCircle />}<span style={{ position: "relative" }}>{label} <span className="mono">{count(k)}</span></span>
              </button>
            ))}
          </div>
          <select className="select" style={{ maxWidth: 380 }} value={scene} onChange={(e) => set("scene", e.target.value)} aria-label="Scene">
            <option value="">All scenes</option>
            {d.scenes.map((sc) => <option key={sc.id} value={sc.id}>{sc.order + 1}. {sc.heading || "Untitled scene"} ({sc.shots})</option>)}
          </select>
          {people.length > 0 && <select className="select" style={{ maxWidth: 220 }} value={who} onChange={(e) => set("character", e.target.value)} aria-label="Character">
            <option value="">Everyone</option>
            {people.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>}
        </div>
        {who && <p className="board-who">{who}: in {inScene.length} shot{inScene.length === 1 ? "" : "s"}{mineLines[0] ? ` · ${mineLines[1]} of ${mineLines[0]} of their lines recorded` : " · no lines"}
          {" · "}continuity issues that name them only</p>}
        {!groups.length && <p className="muted">{!d.shots.length ? "No shots yet. Open a scene in Scenes and split it into shots."
          : status === "needs_you" ? "Nothing is waiting for you: no changes to review, open notes, continuity warnings or unapproved shots." : "No shots match."}</p>}
        {groups.map(({ sc, shots }) => (
          <section key={sc.id} style={{ marginBottom: 40 }}>
            <div className="board-scene"><span className="mono">SCENE {sc.order + 1}</span><h3>{sc.heading || "Untitled scene"}</h3>
              <Link to={`../scenes/script/${sc.id}`} className="btn btn-text" style={{ marginLeft: "auto" }}>Shots →</Link></div>
            <ContinuityNotes issues={issuesOf(sc.id)} />
            <div className="board-grid">{shots.map((s) => <ShotCard key={s.slug} slug={slug} s={s} c={byShot[s.slug]} needs={status === "needs_you"} />)}</div>
          </section>
        ))}
      </>}
    </div>
  );
}

function ShotCard({ slug, s, c, needs }: { slug: string; s: BoardShot; c?: ShotContinuity; needs: boolean }) {
  const img = s.render?.poster ?? s.thumb;
  const why = needsYou(s, c);
  const fresh = newContinuityLabel(c);
  const older = c && { ...c, warnings: c.warnings - (c.fresh ?? 0) };      // the new ones have their own tag
  const cl = continuityLabel(older);
  const dl = dialogueTag(s.dialogue);
  const to = s.has_file ? `../scenes/${s.slug}` : `../scenes/script/${s.scene}`;
  return (
    <Link to={to} className="board-card">
      <div className="board-frame">
        {img ? <img src={blobUrl(slug, img, "png")} alt={`${s.slug} ${s.render ? "render" : "thumbnail"}`} />
          : <span className="muted" style={{ fontSize: 13 }}>{s.has_file ? "No render yet" : "No shot file yet"}</span>}
      </div>
      <div className="board-meta">
        <span className="mono" style={{ color: "var(--ink)" }}>{s.slug}</span>
        <span className={`chip${s.status === "rendered" ? "" : " mist"}`}>{s.status === "needs_review" && <span className="dot" />}
          {s.status === "rendered" && <span className="dot ink" />}{LABEL[s.status]}{s.pending > 1 ? ` · ${s.pending}` : ""}</span>
      </div>
      {(s.signed_off || s.notes_open > 0 || !!s.motion_issues || !!fresh.text || !!cl || !!dl.text) && <span className="board-flags">
        {s.signed_off && <span className="issue-tag still" title={`Approved by ${s.signed_off.by ?? "someone"}, ${new Date(s.signed_off.at).toLocaleString()}`}>approved</span>}
        {s.notes_open > 0 && <span className="issue-tag">{s.notes_open} open note{s.notes_open === 1 ? "" : "s"}</span>}
        {!!s.motion_issues && (() => {
          const m = motionKindsTag(s.motion_issues, s.motion_kinds);
          return <span className="issue-tag" title={`Motion check of the shot's characters: ${m.all}. Marked on their timeline lanes in the shot.`}>
            {m.text}</span>;
        })()}
        {dl.text && <span className={`issue-tag${dl.done ? " still" : ""}`} title="Lines in the shot with a recorded take (the character's Dialogue panel has each line)">
          {dl.text}</span>}
        {fresh.text && <span className="issue-tag fresh" title={fresh.title}><span className="dot" aria-label="new warning" />{fresh.text}</span>}
        {cl && <span className="issue-tag" title={c!.issues.filter((i) => !(i.new && i.severity === "warning")).map((i) => `${i.severity === "warning" ? "Warning" : "Note"}: ${i.message}`).join("\n")}>
          {older!.warnings > 0 && <span className="dot" aria-label="warning" />}{cl}</span>}</span>}
      {needs && why.length > 0 && <span className="board-needs">Needs you: {why.join(" · ")}</span>}
      {s.title && <span className="board-title">{s.title}</span>}
      <span className="muted" style={{ fontSize: 13 }}>
        {[s.size, s.characters.join(", ")].filter(Boolean).join(" · ") || "\u00a0"}
      </span>
      <span className="mono">
        {s.rendering ? "rendering now" : s.render ? `${s.render.quality}${s.render.stale ? " · out of date" : ""}` : `${s.frames} f`}
        {s.script_changed ? " · script changed" : ""}{!s.approved ? " · shot not approved" : ""}
      </span>
    </Link>
  );
}

/** Continuity across the scene's shots, from their files and the script: what differs and where. Report only. */
function ContinuityNotes({ issues }: { issues: Issue[] }) {
  if (!issues.length) return null;
  return (
    <ul className="continuity">
      {issues.map((i, n) => (
        <li key={n} className={i.severity}>{i.severity === "warning" && <span className="dot" aria-label="warning" />}
          <span className="label" style={{ margin: 0 }}>{i.kind.replace(/_/g, " ").toUpperCase()}</span>
          <span>{i.message}{i.new && <> <span className="issue-tag fresh" title="Came in since yesterday">new</span></>}</span></li>
      ))}
    </ul>
  );
}
