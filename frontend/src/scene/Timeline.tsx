import type { SceneSheet } from "./types";

// Tracks tied to one playhead (DOLLY.md section 5.3). Dots are keyframes; clips are pills.
export default function Timeline({ sheet, frame, setFrame, extra = [] }: { sheet: SceneSheet; frame: number; setFrame: (f: number) => void;
  extra?: { name: string; clips: { a: number; b: number; text: string }[] }[] }) {
  const [F0, F1] = sheet.frame_range;
  const pct = (f: number) => ((Math.min(Math.max(f, F0), F1) - F0) / Math.max(1, F1 - F0)) * 100;
  const clip = (a: number, b: number, text: string, key: string) => (
    <div key={key} className="clip" style={{ left: `${pct(a)}%`, width: `${Math.max(0.6, pct(b) - pct(a))}%` }} title={`${text} · ${a}–${b}`}>{text}</div>
  );
  const cams = Object.fromEntries(sheet.cameras.map((c) => [c.name, c]));
  const tracks: { name: string; body: JSX.Element[] }[] = [
    { name: "Camera", body: sheet.shots.flatMap((s, i) => {
      const c = cams[s.camera];
      const keys = (c?.keys?.keys ?? []).filter((k) => k >= s.start && k <= s.end);
      return [clip(s.start, s.end, `${s.camera} · ${c?.move ?? ""}${s.implicit ? "" : " · cut"}`, `s${i}`),
        ...keys.map((k) => <span key={`k${i}-${k}`} className="key" style={{ left: `${pct(k)}%` }} title={`key ${k}`} />)];
    }) },
    ...sheet.characters.map((ch) => ({ name: ch.name, body: ch.clips.filter((c) => c.range)
      .map((c, i) => clip(c.range![0], c.range![1], c.name, `${ch.name}${i}`)) })),
    ...extra.map((t, k) => ({ name: t.name, body: t.clips.map((c, i) => clip(c.a, c.b, c.text, `x${k}-${i}`)) })),
    { name: "Sound", body: sheet.sound.map((s, i) => clip(s.start, s.end, s.name, `snd${i}`)) },
  ];
  return (
    <div>
      <div className="track" style={{ border: 0 }}>
        <span className="mono">frame {frame} · {(frame / sheet.fps).toFixed(2)} s</span>
        <input type="range" min={F0} max={F1} value={frame} onChange={(e) => setFrame(+e.target.value)} aria-label="Playhead" style={{ margin: 0 }} />
      </div>
      <div style={{ position: "relative" }}>
        {tracks.map((t) => (
          <div key={t.name} className="track"><div className="name">{t.name}</div>
            <div className="lane">{t.body}<span className="playhead" style={{ left: `${pct(frame)}%` }} /></div></div>
        ))}
      </div>
    </div>
  );
}
