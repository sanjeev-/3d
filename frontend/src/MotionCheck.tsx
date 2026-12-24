import { footRows, jointRows, motionHeadline, type MotionCheck } from "./motion";

/** The motion check of a walk or a body take: what slid, popped or flipped, and at which frame. Measured on the rig,
 *  report only; nothing is changed. ``compact`` (the change card) shows the headline and the issues, numbers folded. */
export default function MotionCheckPanel({ m, compact = false, of }: { m: MotionCheck; compact?: boolean; of?: string }) {
  const issues = m.issues ?? [];
  const more = (m.issue_count ?? issues.length) - issues.length;
  const numbers = !m.skipped && (
    <div className="motion-numbers">
      <table>
        <thead><tr><th>Foot</th><th>Plants</th><th>Most a plant moved</th></tr></thead>
        <tbody>{footRows(m).map((r) => (
          <tr key={r.label}><td>{r.label}</td><td className="mono">{r.contacts}</td>
            <td className="mono">{r.slide.toFixed(0)} mm{r.frame ? <> · <span className="frame-no">f{r.frame}</span></> : null}</td></tr>
        ))}</tbody>
      </table>
      <table>
        <thead><tr><th>Joint</th><th>Range</th><th>Biggest jump</th><th>Pops</th></tr></thead>
        <tbody>{jointRows(m).map((r) => (
          <tr key={r.label}><td>{r.label}</td><td className="mono">{r.range}</td>
            <td className="mono">{r.jump.toFixed(0)}° · <span className="frame-no">f{r.frame}</span></td><td className="mono">{r.pops}</td></tr>
        ))}</tbody>
      </table>
      {m.hips && <p className="muted" style={{ fontSize: 13, margin: "6px 0 0" }}>
        Hips travel {m.hips.path_m.toFixed(2)} m ({m.hips.speed_m_s.toFixed(2)} m/s), bob {m.hips.bob_cm.toFixed(1)} cm
        {m.frames ? ` · frames ${m.frames[0]}–${m.frames[1]}` : ""}</p>}
      {m.eyes && <p className="muted" style={{ fontSize: 13, margin: "6px 0 0" }}>
        Eyes: {m.eyes.blinks} full blink{m.eyes.blinks === 1 ? "" : "s"} in {m.eyes.seconds.toFixed(0)} s
        {m.eyes.closes_fully ? "" : " · the lids never close fully"}</p>}
    </div>
  );
  return (
    <div className={compact ? "motion-check compact" : "motion-check panel"}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <span className="label" style={{ margin: 0 }}>MOTION CHECK{of ? ` · ${of.toUpperCase()}` : ""}</span>
        <span style={{ color: m.skipped ? "var(--graphite)" : "var(--ink)", fontWeight: m.ok || m.skipped ? 400 : 600, fontSize: 14 }}>
          {m.skipped ? motionHeadline(m) : m.ok ? motionHeadline(m) : `${m.issue_count ?? issues.length} to look at`}</span>
        <span className="muted" style={{ fontSize: 12, marginLeft: "auto" }}>measured on the rig · report only</span>
      </div>
      {issues.length > 0 && (
        <ul className="motion-issues">
          {issues.map((x, i) => (
            <li key={i}>{x.severity === "high" ? <span className="dot" aria-label="high" /> : <span className="dot hollow" aria-hidden />}
              <span>{x.text.charAt(0).toUpperCase() + x.text.slice(1)}</span></li>
          ))}
          {more > 0 && <li className="muted"><span className="dot hollow" aria-hidden />and {more} more like these</li>}
        </ul>
      )}
      {numbers && (compact
        ? <details><summary className="muted" style={{ cursor: "pointer", fontSize: 13 }}>The numbers</summary>{numbers}</details>
        : numbers)}
    </div>
  );
}
