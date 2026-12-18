import type { CameraState } from "./DraftViewer";
import type { SceneSheet } from "./types";

// Top-down blocking diagram (DOLLY.md section 5.3): set footprints, character marks, the camera and its frustum.
// Blender XY, viewed from above: +Y is up on the page.
export default function Plan({ sheet, camera, sensor, cameraName }:
  { sheet: SceneSheet; camera: CameraState; sensor: number; cameraName: string }) {
  const objs = sheet.plan.objects.filter((o) => !o.floor);
  const floors = sheet.plan.objects.filter((o) => o.floor);
  const pts = [...objs.flatMap((o) => [o.min, o.max]), [camera.location[0], camera.location[1]] as [number, number],
    ...sheet.characters.filter((c) => c.mark).map((c) => [c.mark![0], c.mark![1]] as [number, number])];
  if (!pts.length) return <p className="muted">No set geometry to draw.</p>;
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const pad = 1, minX = Math.min(...xs) - pad, maxX = Math.max(...xs) + pad, minY = Math.min(...ys) - pad, maxY = Math.max(...ys) + pad;
  const S = 100 / Math.max(maxX - minX, maxY - minY);
  const px = (x: number) => (x - minX) * S, py = (y: number) => 100 - (y - minY) * S;
  // camera looks along its local -Z; with X ≈ 90° that's a yaw of rotation_euler[2] around Z
  const yaw = camera.rotation_euler[2];
  const dir = [-Math.sin(yaw), Math.cos(yaw)];
  const half = Math.atan((sensor / 2) / camera.lens), L = Math.max(maxX - minX, maxY - minY) * 0.35;
  const rot = (v: number[], a: number) => [v[0] * Math.cos(a) - v[1] * Math.sin(a), v[0] * Math.sin(a) + v[1] * Math.cos(a)];
  const l = rot(dir, half), r = rot(dir, -half), [cx, cy] = camera.location;
  return (
    <svg viewBox="0 0 100 100" style={{ width: "100%", aspectRatio: "1", background: "var(--paper)", borderRadius: "var(--radius-view)",
      backgroundImage: "radial-gradient(#E4E2DD 1.2px, transparent 1.2px)", backgroundSize: "22px 22px" }} role="img" aria-label="Top-down plan">
      {floors.map((o) => <rect key={o.name} x={px(o.min[0])} y={py(o.max[1])} width={(o.max[0] - o.min[0]) * S}
        height={(o.max[1] - o.min[1]) * S} fill="none" stroke="var(--mist)" strokeWidth={0.4} />)}
      {objs.map((o) => <rect key={o.name} x={px(o.min[0])} y={py(o.max[1])} width={Math.max(0.3, (o.max[0] - o.min[0]) * S)}
        height={Math.max(0.3, (o.max[1] - o.min[1]) * S)} fill="none" stroke="var(--chalk)" strokeWidth={0.5}><title>{o.name}</title></rect>)}
      <polygon points={`${px(cx)},${py(cy)} ${px(cx + l[0] * L)},${py(cy + l[1] * L)} ${px(cx + r[0] * L)},${py(cy + r[1] * L)}`}
        fill="rgba(18,18,17,0.06)" stroke="var(--ink)" strokeWidth={0.6} />
      <circle cx={px(cx)} cy={py(cy)} r={2.2} fill="var(--ink)" />
      <text x={px(cx) + 3} y={py(cy) + 4} fontSize={3.2} fontFamily="Fragment Mono" fill="var(--lead)">{cameraName} · {Math.round(camera.lens)} mm</text>
      {sheet.characters.filter((c) => c.mark).map((c) => (
        <g key={c.collection}>
          <circle cx={px(c.mark![0])} cy={py(c.mark![1])} r={1.8} fill="var(--marigold)" />
          <text x={px(c.mark![0]) + 3} y={py(c.mark![1]) + 1} fontSize={3.4} fontFamily="Hanken Grotesk" fill="var(--graphite)">{c.name}</text>
        </g>
      ))}
    </svg>
  );
}
