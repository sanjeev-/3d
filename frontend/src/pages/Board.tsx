import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { blobUrl, api } from "../api";
import { TakeCircle } from "../doodles";
import { useJobStream } from "../useJobStream";

type Status = "no_file" | "needs_review" | "ready" | "rendered";
type BoardShot = {
  slug: string; scene: string; scene_order: number; order: number; title: string; size: string; characters: string[]; frames: number;
  approved: boolean; has_file: boolean; script_changed: boolean; thumb: string | null; rendering: boolean; pending: number; status: Status;
  notes_open: number; signed_off: { by: string | null; at: string } | null;
  motion_issues: number | null;      // the motion check of the shot's characters (null: not measured yet)
  render: { id: number; quality: "preview" | "final"; poster: string | null; mp4: string | null; stale: boolean; created: string } | null;
};
type Issue = { kind: "wardrobe" | "missing" | "gap" | "time_of_day" | "screen_direction" | "position" | "prop" | "dialogue_timing"; severity: "warning" | "note"; character: string | null; shots: string[]; message: string };
type Continuity = { scenes: { id: string; issues: Issue[]; unchecked: { shot: string; why: string }[] }[]; issues: number };
type BoardData = { script_imported: boolean; scenes: { id: string; order: number; heading: string; shots: number }[]; shots: BoardShot[];
  counts: Record<Status, number> & { notes_open?: number; signed_off?: number; motion_issues?: number } };
const STATUS: [Status | "all", string][] = [["all", "All"], ["needs_review", "Needs review"], ["ready", "Ready to render"], ["rendered", "Rendered"], ["no_file", "No file"]];
const LABEL: Record<Status, string> = { no_file: "No file", needs_review: "Needs review", ready: "Ready", rendered: "Rendered" };

/** Every shot of every scene, in script order: its latest render, its status and what's waiting for you. */
export default function Board() {
  const { slug = "" } = useParams();
  const [params, setParams] = useSearchParams();
  useJobStream(true);
  const q = useQuery({ queryKey: ["board", slug], queryFn: () => api<BoardData>(`/projects/${slug}/board/`), refetchInterval: 30_000 });
  const cont = useQuery({ queryKey: ["continuity", slug], queryFn: () => api<Continuity>(`/projects/${slug}/continuity/`), staleTime: 60_000 });
  const issuesOf = (id: string) => cont.data?.scenes.find((x) => x.id === id)?.issues ?? [];
  const status = (params.get("status") ?? "all") as Status | "all";
  const scene = params.get("scene") ?? "";
  const set = (k: string, v: string) => { const n = new URLSearchParams(params); if (v) n.set(k, v); else n.delete(k); setParams(n, { replace: true }); };
  const d = q.data;
  if (q.isError) return <p className="error">{(q.error as Error).message}</p>;
  if (!d) return null;
  const inScene = d.shots.filter((s) => !scene || s.scene === scene);
  const count = (k: Status | "all") => (k === "all" ? inScene.length : inScene.filter((s) => s.status === k).length);
  const shown = inScene.filter((s) => status === "all" || s.status === status);
  const groups = d.scenes.filter((sc) => !scene || sc.id === scene).map((sc) => ({ sc, shots: shown.filter((s) => s.scene === sc.id) })).filter((g) => g.shots.length);
  return (
    <div>
      <div className="section-head">
        <h2>Review board</h2>
        <span className="mono">{d.shots.length} shots · {d.counts.rendered} rendered · {d.counts.needs_review} need review
          {d.counts.signed_off ? ` · ${d.counts.signed_off} approved` : ""}{d.counts.notes_open ? ` · ${d.counts.notes_open} open note${d.counts.notes_open === 1 ? "" : "s"}` : ""}
          {cont.data ? ` · ${cont.data.issues} continuity note${cont.data.issues === 1 ? "" : "s"}` : ""}</span>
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
        </div>
        {!groups.length && <p className="muted">{d.shots.length ? "No shots match." : "No shots yet. Open a scene in Scenes and split it into shots."}</p>}
        {groups.map(({ sc, shots }) => (
          <section key={sc.id} style={{ marginBottom: 40 }}>
            <div className="board-scene"><span className="mono">SCENE {sc.order + 1}</span><h3>{sc.heading || "Untitled scene"}</h3>
              <Link to={`../scenes/script/${sc.id}`} className="btn btn-text" style={{ marginLeft: "auto" }}>Shots →</Link></div>
            <ContinuityNotes issues={issuesOf(sc.id)} />
            <div className="board-grid">{shots.map((s) => <ShotCard key={s.slug} slug={slug} s={s} />)}</div>
          </section>
        ))}
      </>}
    </div>
  );
}

function ShotCard({ slug, s }: { slug: string; s: BoardShot }) {
  const img = s.render?.poster ?? s.thumb;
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
      {(s.signed_off || s.notes_open > 0 || !!s.motion_issues) && <span className="board-flags">
        {s.signed_off && <span className="issue-tag still" title={`Approved by ${s.signed_off.by ?? "someone"}, ${new Date(s.signed_off.at).toLocaleString()}`}>approved</span>}
        {s.notes_open > 0 && <span className="issue-tag">{s.notes_open} open note{s.notes_open === 1 ? "" : "s"}</span>}
        {!!s.motion_issues && <span className="issue-tag" title="Motion check of the shot's characters (foot slide, pops, flipped knees, a dead stare): marked on their timeline lanes">
          {s.motion_issues} motion issue{s.motion_issues === 1 ? "" : "s"}</span>}</span>}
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
          <span className="label" style={{ margin: 0 }}>{i.kind.replace(/_/g, " ").toUpperCase()}</span><span>{i.message}</span></li>
      ))}
    </ul>
  );
}
