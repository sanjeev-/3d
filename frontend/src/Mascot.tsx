import { loopPath } from "./doodles";

// Dolly (DOLLY_DESIGN_SYSTEM.md section 7): side view facing right; scalloped cloud body; tilted ink face with one
// white eye and one marigold cheek; four plain legs; spiral tail; a loop-de-loop trail from behind, starting at a
// marigold dot. In a hero, Dolly and the trail are that view's one doodle.

function scallopBody(cx: number, cy: number, rx: number, ry: number, bumps = 11): string {
  const pts: string[] = [];
  for (let i = 0; i < bumps; i++) {
    const a0 = (i / bumps) * Math.PI * 2, a1 = ((i + 1) / bumps) * Math.PI * 2, am = (a0 + a1) / 2;
    const p0 = [cx + rx * Math.cos(a0), cy + ry * Math.sin(a0)];
    const p1 = [cx + rx * Math.cos(a1), cy + ry * Math.sin(a1)];
    const c = [cx + rx * 1.28 * Math.cos(am), cy + ry * 1.28 * Math.sin(am)];
    if (i === 0) pts.push(`M${p0[0].toFixed(1)} ${p0[1].toFixed(1)}`);
    pts.push(`Q${c[0].toFixed(1)} ${c[1].toFixed(1)} ${p1[0].toFixed(1)} ${p1[1].toFixed(1)}`);
  }
  return pts.join(" ") + " Z";
}

function spiral(cx: number, cy: number, r: number, turns = 1.6, N = 60): string {
  const pts: string[] = [];
  for (let i = 0; i <= N; i++) {
    const t = (i / N) * turns * Math.PI * 2, rr = r * (1 - i / N * 0.85);
    pts.push(`${(cx - rr * Math.cos(t)).toFixed(1)} ${(cy - rr * Math.sin(t)).toFixed(1)}`);
  }
  return "M" + pts.join(" L");
}

export default function Mascot({ width = 360, trail = true }: { width?: number; trail?: boolean }) {
  const body = scallopBody(150, 96, 52, 34);
  const trailPath = loopPath(6, 118, 6.2, 13, 3);
  return (
    <svg viewBox="0 0 260 150" width={width} role="img" aria-label="Dolly, a baby sheep">
      <line x1="60" y1="142" x2="236" y2="142" stroke="var(--chalk)" strokeWidth={1.5} strokeLinecap="round" />
      {[118, 134, 162, 178].map((x) => (
        <line key={x} x1={x} y1={122} x2={x} y2={141} stroke="var(--ink)" strokeWidth={2.4} strokeLinecap="round" />
      ))}
      <path d={body} fill="#fff" className="doodle" strokeWidth={2} />
      <path d={spiral(97, 84, 7)} className="doodle" strokeWidth={2} />
      <g transform="rotate(18 214 82)">
        <ellipse cx="214" cy="82" rx="20" ry="15" fill="var(--ink)" />
        <circle cx="220" cy="77" r="2.6" fill="#fff" />
        <circle cx="216" cy="89" r="3.6" fill="var(--marigold)" />
      </g>
      {trail && (
        <>
          <circle cx="6" cy="118" r="4" fill="var(--marigold)" />
          <path d={trailPath} className="doodle" strokeWidth={2} />
        </>
      )}
    </svg>
  );
}
