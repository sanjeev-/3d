// The allowed doodles (DOLLY_DESIGN_SYSTEM.md section 5), using the design system's own generators so every loop
// looks related. At most one doodle per panel.

type Pt = [number, number];
const toPath = (pts: Pt[]) => "M" + pts.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(" L");

/** Loop-de-loop line (upright loops). x0,y0 start on the baseline; a forward speed; bmax loop size. */
export function loopPath(x0: number, y0: number, a: number, bmax: number, loops: number, N = 240): string {
  const P = loops + 1, t0 = Math.PI, t1 = 2 * Math.PI * P - Math.PI;
  const pts: Pt[] = [];
  for (let i = 0; i <= N; i++) {
    const t = t0 + (t1 - t0) * i / N, u = i / N;
    let r = Math.min(1, u / 0.18, (1 - u) / 0.18); r = r * r * (3 - 2 * r);
    const b = bmax * (0.25 + 0.75 * r);
    pts.push([x0 + a * (t - t0) - b * Math.sin(t), y0 - b * (1 + Math.cos(t))]);
  }
  return toPath(pts);
}

/** Hand-drawn selection circle in a 100 x 42 box. */
export function handCircle(cx = 50, cy = 21, rx = 45, ry = 16, N = 70): string {
  const a0 = -0.6, a1 = 2 * Math.PI + 0.25, pts: Pt[] = [];
  for (let i = 0; i <= N; i++) {
    const a = a0 + (a1 - a0) * i / N;
    const k = 1 + 0.05 * Math.sin(3 * a + 0.7) + 0.05 * (i / N);
    pts.push([cx + rx * k * Math.cos(a), cy + ry * k * Math.sin(a) - 3 * (i / N)]);
  }
  return toPath(pts);
}

const CIRCLE = handCircle();

/** "Circle the take": drawn around the selected item; draws itself on when it appears. */
export function TakeCircle({ className = "circle" }: { className?: string }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 100 42" preserveAspectRatio="none" className={className}>
      <path d={CIRCLE} className="doodle draw-on" strokeWidth={1.6} style={{ ["--len" as string]: 330 }} pathLength={330} />
    </svg>
  );
}

const LOOPS = loopPath(2, 22, 4.2, 8, 3, 110);

/** Mini loop row: waiting / repeating. Only render it while something is actually running. */
export function LoopRow({ label = "Working" }: { label?: string }) {
  return (
    <svg aria-label={label} role="img" viewBox="0 2 84 22" width={34} height={10} className="loop-row">
      <path d={LOOPS} className="doodle" strokeWidth={2} pathLength={120} />
    </svg>
  );
}
