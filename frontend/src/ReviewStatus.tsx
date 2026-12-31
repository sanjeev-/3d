import { VERDICT, type ReviewStatus } from "./api";
import { motionSince } from "./motion";

/** A base model's or character's review at a glance: approved or not, its verdict (this version's, else the last
 *  review's), its walk's motion issues against the previous version, and the newest version waiting for you.
 *  ``waiting``: show that last line (the Characters list says it with its own "to review" chip). */
export default function ReviewLine({ r, waiting = true }: { r: ReviewStatus; waiting?: boolean }) {
  const w = waiting ? r.waiting : null;
  const latest = w && <span style={{ fontSize: 13, display: "block", marginTop: 4 }}><span className="dot" style={{ display: "inline-block", marginRight: 6 }} />
    Latest: {new Date(w.created).toLocaleDateString(undefined, { month: "short", day: "numeric" })} · {w.summary} <span className="muted">· waiting for you</span></span>;
  if (!r.reviews) return <span><span className="muted" style={{ fontSize: 13 }}>Not reviewed yet</span>{latest}</span>;
  return (
    <span>
      <span style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", fontSize: 13 }}>
        {r.approved_current ? <span className="chip"><span className="dot ink" />Approved</span>
          : <span className="chip mist">{r.reviewed_current ? "Not approved" : "This version not reviewed"}</span>}
        <span className="muted">{r.reviewed_current ? `Verdict: ${VERDICT[r.current_verdict!]}` : `Last review: ${VERDICT[r.latest_verdict!]}`}</span>
      </span>
      {r.walk_motion && <span className="muted" style={{ fontSize: 13, display: "block", marginTop: 4 }}
        title={[...r.walk_motion.fixed.map((t) => `Fixed: ${t}`), ...r.walk_motion.new.map((t) => `New: ${t}`)].join("\n") || r.walk_motion.headline || undefined}>
        Walk · {motionSince(r.walk_motion)}</span>}
      {latest}
    </span>
  );
}
