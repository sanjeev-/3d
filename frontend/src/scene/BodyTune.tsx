import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { blobStreamUrl } from "../api";
import { fit, groundMarks, planted, project, tuningLabel, type BodyPlan, type PlanPreview, type Tuning, type View } from "./stick";

/** Technical settings for a body capture's transfer, chosen before Make keyframes: trim, smoothing strength, foot
 *  locking and keeping the hands off the body. They change how the capture is fitted, never what the performance is. */
export function TuneControls({ t, set, frames, disabled }: { t: Tuning; set: (t: Tuning) => void; frames: number | null; disabled?: boolean }) {
  const [a, b] = t.trim ?? [1, frames ?? 1];
  const trim = (first: number, last: number) =>
    set({ ...t, trim: first <= 1 && (!frames || last >= frames) ? null : [Math.max(1, first), Math.max(first + 1, last)] });
  return (
    <div className="body-tune">
      <label><span className="mono">TRIM</span>
        <span className="body-tune-field">captured frames
          <input className="input" type="number" min={1} max={frames ?? undefined} value={a} disabled={disabled}
            onChange={(e) => trim(+e.target.value || 1, b)} aria-label="First captured frame" />
          to
          <input className="input" type="number" min={2} max={frames ?? undefined} value={b} disabled={disabled}
            onChange={(e) => trim(a, +e.target.value || b)} aria-label="Last captured frame" />
          {frames ? <span className="muted">of {frames}</span> : null}</span></label>
      <label><span className="mono">SMOOTHING</span>
        <span className="body-tune-field">
          <input type="range" min={0} max={3} step={0.25} value={t.smoothing} disabled={disabled}
            onChange={(e) => set({ ...t, smoothing: +e.target.value })} aria-label="Smoothing strength" />
          <span className="mono" style={{ minWidth: 92 }}>{t.smoothing === 0 ? "none" : `×${t.smoothing}`}{t.smoothing === 1 ? " (default)" : ""}</span></span></label>
      <label className="body-tune-check"><input type="checkbox" checked={t.foot_lock} disabled={disabled}
        onChange={(e) => set({ ...t, foot_lock: e.target.checked })} />Lock planted feet where they land</label>
      <label className="body-tune-check"><input type="checkbox" checked={t.hands_off_body !== false} disabled={disabled}
        onChange={(e) => set({ ...t, hands_off_body: e.target.checked })} />Keep the hands off the body</label>
      <label className="body-tune-check"><input type="checkbox" checked={t.toes_clear !== false} disabled={disabled}
        onChange={(e) => set({ ...t, toes_clear: e.target.checked })} />Keep the swinging feet off the floor</label>
    </div>
  );
}

/** The plan's stick figure from the side and the front, scrubbable: the keys as they'll land, before Apply. */
export function PlanPreviewView({ slug, keysBlob }: { slug: string; keysBlob: string }) {
  const plan = useQuery({ queryKey: ["body-plan", slug, keysBlob], staleTime: Infinity,
    queryFn: async () => { const r = await fetch(blobStreamUrl(slug, keysBlob), { credentials: "same-origin" });
      if (!r.ok) throw new Error(`keys.json: ${r.status}`); return (await r.json()) as BodyPlan; } });
  const [frame, setFrame] = useState(0);
  const [playing, setPlaying] = useState(false);
  const raf = useRef(0);
  const n = plan.data?.frames ?? 0;
  const fps = plan.data?.fps ?? 24;
  useEffect(() => {
    if (!playing || !n) return;
    let last = performance.now(), acc = 0;
    const tick = (now: number) => {
      acc += (now - last) / 1000; last = now;
      const step = Math.floor(acc * fps);
      if (step > 0) { acc -= step / fps; setFrame((f) => (f + step) % n); }
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf.current);
  }, [playing, n, fps]);
  if (plan.isLoading) return <p className="muted" style={{ fontSize: 13 }}>Loading the keyframes…</p>;
  if (plan.error) return <p className="error" style={{ fontSize: 13 }}>{(plan.error as Error).message}</p>;
  const pv = plan.data?.preview;
  if (!pv) return <p className="muted" style={{ fontSize: 13 }}>These keyframes were made before previews; make them again to see the figure.</p>;
  const f = Math.min(frame, n - 1);
  return (
    <div className="body-preview">
      <div className="body-preview-views">
        <Figure pv={pv} frame={f} view="side" />
        <Figure pv={pv} frame={f} view="front" />
      </div>
      <div className="body-preview-scrub">
        <button className="btn btn-text" style={{ minHeight: 0 }} onClick={() => setPlaying((p) => !p)} aria-label={playing ? "Pause" : "Play"}>{playing ? "Pause" : "Play"}</button>
        <input type="range" min={0} max={Math.max(0, n - 1)} value={f} onChange={(e) => { setPlaying(false); setFrame(+e.target.value); }} aria-label="Preview frame" />
        <span className="mono frame-no" style={{ minWidth: 64, textAlign: "right" }}>{f + 1} / {n}</span>
      </div>
      <p className="muted" style={{ fontSize: 12, margin: "4px 0 0" }}>Side and front, following the hips; a filled dot is a planted foot.
        {plan.data?.options ? ` Made with ${tuningLabel(plan.data.options)}.` : ""}</p>
    </div>
  );
}

function Figure({ pv, frame, view }: { pv: PlanPreview; frame: number; view: View }) {
  const ft = fit(pv, view);
  const pad = ft.height * 0.08;
  const half = Math.max(ft.halfWidth, ft.height * 0.3) + pad;
  const c = ft.centre(frame);
  const skull = ft.height * 0.12;                 // room above the head point for the skull
  const H = ft.height + 2 * pad + skull;
  const at = (name: string) => { const p = pv.points[name]?.[frame]; return p ? project(p, view) : null; };
  const X = (x: number) => x - c + half, Y = (z: number) => ft.top + pad + skull - z;
  const sw = ft.height / 90;
  const head = at("head"), neck = at("neck");
  return (
    <figure className="body-figure">
      <span className="label" style={{ margin: 0 }}>{view.toUpperCase()}</span>
      <svg viewBox={`0 0 ${2 * half} ${H}`} role="img" aria-label={`Stick figure from the ${view}, frame ${frame + 1}`}>
        <line x1={0} x2={2 * half} y1={Y(ft.ground)} y2={Y(ft.ground)} stroke="var(--chalk)" strokeWidth={sw} />
        {view === "side" && groundMarks(c, half).map((x) => (
          <line key={x} x1={X(x)} x2={X(x)} y1={Y(ft.ground)} y2={Y(ft.ground) + pad * 0.4} stroke="var(--chalk)" strokeWidth={sw} />))}
        {pv.bones.map(([a, b]) => {
          const p = at(a), q = at(b);
          if (!p || !q) return null;
          const right = a.startsWith("R ") || b.startsWith("R ");
          return <line key={a + b} x1={X(p[0])} y1={Y(p[1])} x2={X(q[0])} y2={Y(q[1])} strokeLinecap="round"
            stroke={right ? "var(--lead)" : "var(--ink)"} strokeWidth={sw * 1.6} />;
        })}
        {head && neck && (() => {        // the head bone starts at the top of the neck: the skull sits above it
          const r = Math.min(Math.max(Math.hypot(head[0] - neck[0], head[1] - neck[1]) * 0.9, ft.height * 0.05), skull / 2);
          const d = Math.hypot(head[0] - neck[0], head[1] - neck[1]) || 1;
          const ux = (head[0] - neck[0]) / d, uz = (head[1] - neck[1]) / d;
          return <circle cx={X(head[0] + ux * r)} cy={Y(head[1] + uz * r)} r={r} fill="var(--sheet)" stroke="var(--ink)" strokeWidth={sw * 1.6} />;
        })()}
        {["L", "R"].map((s) => {
          const p = at(`${s} ankle`);
          if (!p) return null;
          const down = planted(pv, s, frame);
          return <circle key={s} cx={X(p[0])} cy={Y(p[1])} r={sw * 3.2} fill={down ? (s === "L" ? "var(--ink)" : "var(--lead)") : "var(--sheet)"}
            stroke={s === "L" ? "var(--ink)" : "var(--lead)"} strokeWidth={sw * 1.2} />;
        })}
      </svg>
    </figure>
  );
}
