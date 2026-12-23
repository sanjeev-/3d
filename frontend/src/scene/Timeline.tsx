import { useRef } from "react";
import type { SceneSheet } from "./types";
import { clipKey, NO_TIMELINE_EDITS, type TimelineEdits } from "./edits";
export { clipKey, NO_TIMELINE_EDITS, type TimelineEdits };

// Tracks tied to one playhead (DOLLY.md section 5.3). Only what shapes a shot is edited here: its in/out frames,
// character clip timing, and adding a clip from the file. The cut, colour and mix happen in DaVinci Resolve.

type Props = {
  sheet: SceneSheet; frame: number; setFrame: (f: number) => void;
  extra?: { name: string; clips: { a: number; b: number; text: string }[] }[];
  /** clips shown under a character's lane, keyed by its CHAR collection (applied face takes) */
  faces?: Record<string, { a: number; b: number; text: string; waiting: boolean }[]>;
  bodies?: Record<string, { a: number; b: number; text: string; waiting: boolean }[]>;
  edits?: TimelineEdits; onEdit?: (key: string, e: TimelineEdits) => void; editable?: boolean;
};

export default function Timeline({ sheet, frame, setFrame, extra = [], faces = {}, bodies = {}, edits = NO_TIMELINE_EDITS, onEdit, editable = false }: Props) {
  const [S0, S1] = sheet.frame_range;
  const range: [number, number] = edits.range ?? [S0, S1];
  // show the shot plus room around it, so the in/out can grow and clips can move past the ends
  const clipRanges = sheet.characters.flatMap((c) => c.clips.filter((x) => x.range).map((x) => x.range!));
  const F0 = Math.min(S0, range[0], ...clipRanges.map((r) => r[0]));
  const F1 = Math.max(S1, range[1], ...clipRanges.map((r) => r[1]), ...edits.adds.map((a) => a.frame + 24));
  const span = Math.max(1, F1 - F0);
  const pct = (f: number) => ((Math.min(Math.max(f, F0), F1) - F0) / span) * 100;
  const lane = useRef<HTMLDivElement>(null);
  const can = editable && !!onEdit;
  const set = (key: string, patch: Partial<TimelineEdits>) => onEdit?.(key, { ...edits, ...patch });

  // a drag reports whole frames moved since the pointer went down (values captured at that moment)
  const drag = (onDelta: (d: number) => void) => (e: React.PointerEvent) => {
    if (!can) return;
    e.preventDefault(); e.stopPropagation();
    const x0 = e.clientX, fpp = span / Math.max(1, lane.current?.getBoundingClientRect().width ?? 1);
    const move = (ev: PointerEvent) => onDelta(Math.round((ev.clientX - x0) * fpp));
    const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
    addEventListener("pointermove", move); addEventListener("pointerup", up);
  };

  const clip = (a: number, b: number, text: string, key: string, opts: { onDown?: (e: React.PointerEvent) => void; pending?: boolean; dim?: boolean } = {}) => (
    <div key={key} className={"clip" + (opts.onDown ? " draggable" : "") + (opts.pending ? " pending" : "")} onPointerDown={opts.onDown}
      style={{ left: `${pct(a)}%`, width: `${Math.max(0.6, pct(b) - pct(a))}%`, opacity: opts.dim ? 0.5 : 1 }} title={`${text} · ${a}–${b}`}>{text}</div>
  );
  const cams = Object.fromEntries(sheet.cameras.map((c) => [c.name, c]));
  const [in0, out0] = range;

  const tracks: { name: string; body: JSX.Element[]; tail?: JSX.Element }[] = [
    { name: "Shot", body: [
      <div key="out-l" className="out" style={{ left: 0, width: `${pct(in0)}%` }} />,
      <div key="out-r" className="out" style={{ left: `${pct(out0)}%`, right: 0 }} />,
      <div key="rng" className={"clip range" + (edits.range ? " pending" : "")} style={{ left: `${pct(in0)}%`, width: `${pct(out0) - pct(in0)}%` }}
        title={`In ${in0} · out ${out0} · ${out0 - in0 + 1} frames`}>
        {can && <span className="handle l" onPointerDown={drag((d) => set("range:in", { range: [Math.min(out0 - 1, in0 + d), out0] }))} />}
        in {in0} · out {out0} · {((out0 - in0 + 1) / sheet.fps).toFixed(1)} s
        {can && <span className="handle r" onPointerDown={drag((d) => set("range:out", { range: [in0, Math.max(in0 + 1, out0 + d)] }))} />}
      </div>] },
    { name: "Camera", body: sheet.shots.flatMap((s, i) => {
      const c = cams[s.camera];
      const keys = (c?.keys?.keys ?? []).filter((k) => k >= s.start && k <= s.end);
      return [clip(s.start, s.end, `${s.camera} · ${c?.move ?? ""}${s.implicit ? "" : " · cut"}`, `s${i}`),
        ...keys.map((k) => <span key={`k${i}-${k}`} className="key" style={{ left: `${pct(k)}%` }} title={`key ${k}`} />)];
    }) },
    ...sheet.characters.flatMap((ch) => [{
      name: ch.name,
      body: [
        ...ch.clips.filter((c) => c.range).map((c, i) => {
          const k = clipKey(ch.collection, c);
          const off = edits.shifts[k] ?? 0;
          return clip(c.range![0] + off, c.range![1] + off, `${c.name}${off ? ` (${off > 0 ? "+" : ""}${off})` : ""}`, `${ch.name}${i}`, {
            pending: !!off, dim: !!(c as { muted?: boolean }).muted,
            onDown: can ? drag((d) => set(`shift:${k}`, { shifts: { ...edits.shifts, [k]: off + d } })) : undefined });
        }),
        ...(sheet.motion?.[ch.collection]?.issues ?? []).map((x, i) => (
          <span key={`m${i}`} className="motion-mark" style={{ left: `${pct(x.frame)}%` }} title={`Motion check: ${x.text}`}
            role="img" aria-label={`Motion check, frame ${x.frame}: ${x.text}`} onClick={() => setFrame(x.frame)} />)),
        ...edits.adds.filter((a) => a.character === ch.collection).map((a, i) => {
          const r = sheet.actions?.find((x) => x.name === a.action)?.range ?? [0, 48];
          return clip(a.frame, a.frame + (r[1] - r[0]), `+ ${a.action}`, `add${ch.name}${i}`, { pending: true });
        }),
      ],
      tail: can && (sheet.actions?.length ?? 0) > 0 ? (
        <select className="select add-clip" value="" aria-label={`Add a clip to ${ch.name} at the playhead`}
          onChange={(e) => e.target.value && set(`add:${ch.collection}:${Date.now()}`, { adds: [...edits.adds, { character: ch.collection, action: e.target.value, frame }] })}>
          <option value="">+ clip</option>
          {sheet.actions!.map((a) => <option key={a.name} value={a.name}>{a.name}{a.range ? ` (${a.range[1] - a.range[0] + 1} f)` : ""}</option>)}
        </select>) : undefined,
    }, ...(faces[ch.collection]?.length ? [{
      name: `${ch.name} · face`,
      body: faces[ch.collection].map((f, i) => clip(f.a, f.b, `${f.text}${f.waiting ? " · to review" : ""}`, `face${ch.name}${i}`, { dim: f.waiting })),
    }] : []), ...(bodies[ch.collection]?.length ? [{
      name: `${ch.name} · body`,
      body: bodies[ch.collection].map((f, i) => clip(f.a, f.b, `${f.text}${f.waiting ? " · to review" : ""}`, `body${ch.name}${i}`, { dim: f.waiting })),
    }] : [])]),
    ...extra.map((t, k) => ({ name: t.name, body: t.clips.map((c, i) => clip(c.a, c.b, c.text, `x${k}-${i}`)) })),
    { name: "Sound", body: sheet.sound.map((s, i) => clip(s.start, s.end, s.name, `snd${i}`)) },
  ];
  return (
    <div>
      <div className="track" style={{ border: 0 }}>
        <span className="mono">frame {frame} · {(frame / sheet.fps).toFixed(2)} s</span>
        <input type="range" min={F0} max={F1} value={frame} onChange={(e) => setFrame(+e.target.value)} aria-label="Playhead" style={{ margin: 0 }} />
      </div>
      {can && (
        <div style={{ display: "flex", gap: 6, margin: "2px 0 6px 160px" }}>
          <button className="btn btn-text" style={{ minHeight: 28 }} onClick={() => set("range:in", { range: [Math.min(frame, out0 - 1), out0] })}>In at playhead</button>
          <button className="btn btn-text" style={{ minHeight: 28 }} onClick={() => set("range:out", { range: [in0, Math.max(frame, in0 + 1)] })}>Out at playhead</button>
          <span className="muted" style={{ fontSize: 12, alignSelf: "center" }}>Drag clips to retime them. The edit itself happens in Resolve.</span>
        </div>
      )}
      <div style={{ position: "relative" }}>
        {tracks.map((t, i) => (
          <div key={t.name + i} className="track"><div className="name">{t.name}{t.tail}</div>
            <div className="lane" ref={i === 0 ? lane : undefined}>{t.body}<span className="playhead" style={{ left: `${pct(frame)}%` }} /></div></div>
        ))}
      </div>
    </div>
  );
}
