import { footRows, frameTime, issueMarkers, jointRows, motionChanges, motionHeadline, type MotionCheck, type VideoRange } from "./motion";

/** A frame number; with ``onFrame`` and a video that holds it, a link that seeks the video there and pauses. */
function FrameNo({ f, range, onFrame }: { f: number; range?: VideoRange | null; onFrame?: (f: number) => void }) {
  if (onFrame && range && frameTime(f, range) != null)
    return <button type="button" className="frame-no frame-link" title={`Show frame ${f} in the video`} onClick={() => onFrame(f)}>f{f}</button>;
  return <span className="frame-no">f{f}</span>;
}

/** The motion check of a walk or a body take: what slid, popped or flipped, and at which frame. Measured on the rig,
 *  report only; nothing is changed. ``compact`` (the change card) shows the headline and the issues, numbers folded. */
export default function MotionCheckPanel({ m, compact = false, of, range, onFrame, against }: {
  m: MotionCheck; compact?: boolean; of?: string;
  /** The video showing this motion and a way to seek it: then each issue's frame is a link to it. */
  range?: VideoRange | null; onFrame?: (frame: number) => void;
  /** An earlier check of the same motion (the previous version's review): issues tagged still there / new, the ones
   *  fixed listed, and the numbers it had. */
  against?: { m: MotionCheck; label: string } | null;
}) {
  const issues = m.issues ?? [];
  const ch = against ? motionChanges(against.m, m) : null;
  const was = (now: number, before: number | undefined, unit: string) =>
    before != null && Math.round(before) !== Math.round(now) ? <span className="muted"> (was {before.toFixed(0)}{unit})</span> : null;
  const more = (m.issue_count ?? issues.length) - issues.length;
  const numbers = !m.skipped && (
    <div className="motion-numbers">
      <table>
        <thead><tr><th>Foot</th><th>Plants</th><th>Most a plant moved</th></tr></thead>
        <tbody>{footRows(m).map((r) => (
          <tr key={r.label}><td>{r.label}</td><td className="mono">{r.contacts}</td>
            <td className="mono">{r.slide.toFixed(0)} mm{was(r.slide, ch?.slide[r.side], " mm")}{r.frame ? <> · <FrameNo f={r.frame} range={range} onFrame={onFrame} /></> : null}</td></tr>
        ))}</tbody>
      </table>
      <table>
        <thead><tr><th>Joint</th><th>Range</th><th>Biggest jump</th><th>Pops</th></tr></thead>
        <tbody>{jointRows(m).map((r) => (
          <tr key={r.label}><td>{r.label}</td><td className="mono">{r.range}</td>
            <td className="mono">{r.jump.toFixed(0)}°{was(r.jump, ch?.jump[r.joint], "°")} · <FrameNo f={r.frame} range={range} onFrame={onFrame} /></td><td className="mono">{r.pops}</td></tr>
        ))}</tbody>
      </table>
      {m.hips && <p className="muted" style={{ fontSize: 13, margin: "6px 0 0" }}>
        Hips travel {m.hips.path_m.toFixed(2)} m ({m.hips.speed_m_s.toFixed(2)} m/s), bob {m.hips.bob_cm.toFixed(1)} cm
        {m.frames ? ` · frames ${m.frames[0]}–${m.frames[1]}` : ""}</p>}
      {m.eyes && <p className="muted" style={{ fontSize: 13, margin: "6px 0 0" }}>
        Eyes: {m.eyes.blinks} full blink{m.eyes.blinks === 1 ? "" : "s"} in {m.eyes.seconds.toFixed(0)} s
        {m.eyes.closes_fully ? "" : " · the lids never close fully"}</p>}
      {m.mouth && <p className="muted" style={{ fontSize: 13, margin: "6px 0 0" }}>
        Mouth against {m.mouth.from === "audio" ? "the audio" : "the line's words"}: {m.mouth.summary}</p>}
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
      {ch && (ch.counts.fixed + ch.counts.still + ch.counts.new > 0) && <p className="mono" style={{ margin: "6px 0 0" }}>
        SINCE {against!.label.toUpperCase()} · {[ch.counts.fixed && `${ch.counts.fixed} fixed`, ch.counts.still && `${ch.counts.still} still there`,
                                                ch.counts.new && `${ch.counts.new} new`].filter(Boolean).join(" · ")}</p>}
      {issues.length > 0 && (
        <ul className="motion-issues">
          {issues.map((x, i) => (
            <li key={i}>{x.severity === "high" ? <span className="dot" aria-label="high" /> : <span className="dot hollow" aria-hidden />}
              <span>{ch && <><span className={`issue-tag${ch.status[i] === "still" ? " still" : ""}`}>{ch.status[i] === "still" ? "still there" : "new"}</span> </>}
                {x.text.charAt(0).toUpperCase() + x.text.slice(1)}
                {(() => {
                  const at = onFrame && range ? issueMarkers({ issues: [x] }, range)[0] : undefined;   // in the video
                  return at && <> <FrameNo f={at.frame} range={range} onFrame={onFrame} /></>;
                })()}</span></li>
          ))}
          {more > 0 && <li className="muted"><span className="dot hollow" aria-hidden />and {more} more like these</li>}
        </ul>
      )}
      {ch && ch.fixed.length > 0 && (
        <ul className="motion-issues fixed" aria-label="Fixed since the earlier check">
          {ch.fixed.map((x, i) => <li key={i} className="muted"><span className="dot hollow" style={{ opacity: 0.4 }} aria-hidden />
            <span><span className="issue-tag">fixed</span> {x.text.charAt(0).toUpperCase() + x.text.slice(1)}</span></li>)}
        </ul>)}
      {numbers && (compact
        ? <details><summary className="muted" style={{ cursor: "pointer", fontSize: 13 }}>The numbers</summary>{numbers}</details>
        : numbers)}
    </div>
  );
}

/** A thin strip under a motion video: a marker per motion-check issue where (and for as long as) it happens, and the
 *  playhead. A marker seeks the video to the issue's frame and pauses there. */
export function IssueStrip({ m, range, onFrame, now }: { m?: MotionCheck; range: VideoRange | null; onFrame: (frame: number) => void; now?: number }) {
  const marks = m && range ? issueMarkers(m, range) : [];
  if (!range || !marks.length) return null;
  const span = Math.max(1, range.last - range.first + 1);
  return (
    <div className="issue-strip" role="group" aria-label="Motion check issues along the video">
      {now != null && <span className="issue-strip-head" style={{ left: `${((now - range.first) / span) * 100}%` }} aria-hidden />}
      {marks.map((x, i) => <span key={`r${i}`} className="issue-span" aria-hidden style={{ left: `${x.left * 100}%`, width: `${x.width * 100}%` }} />)}
      {marks.map((x, i) => (
        <button key={i} type="button" className={`issue-mark ${x.severity === "high" ? "high" : ""}`} title={`f${x.frame}: ${x.text}`}
                aria-label={`Frame ${x.frame}: ${x.text}`} style={{ left: `${x.left * 100}%` }} onClick={() => onFrame(x.frame)} />
      ))}
    </div>
  );
}
