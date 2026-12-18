import { useMemo, useRef } from "react";
import type { CameraState } from "./DraftViewer";
import type { SceneSheet } from "./types";

// Top-down blocking diagram (DOLLY.md section 5.3): set footprints, character marks, the camera and its frustum.
// Blender XY, viewed from above: +Y is up on the page. Drag the camera to move it, drag the ring at the end of its
// view line (or shift-drag the camera) to aim it, and drag a mark to move a character.
type Drag = { kind: "move" | "aim" } | { kind: "mark"; collection: string };

export default function Plan({ sheet, camera, sensor, cameraName, marks, cameraEditable, onCamera, onMark, onBegin }: {
  sheet: SceneSheet; camera: CameraState; sensor: number; cameraName: string; marks: Record<string, number[]>;
  cameraEditable: boolean; onCamera?: (c: CameraState) => void; onMark?: (collection: string, mark: number[]) => void;
  onBegin?: (key: string) => void;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<Drag | null>(null);
  const objs = sheet.plan.objects.filter((o) => !o.floor);
  const floors = sheet.plan.objects.filter((o) => o.floor);
  // bounds from the scene as saved, so the plan doesn't rescale under your cursor while you drag
  const view = useMemo(() => {
    const pts = [...objs.flatMap((o) => [o.min, o.max]), ...sheet.cameras.map((c) => [c.location[0], c.location[1]]),
      ...sheet.characters.filter((c) => c.mark).map((c) => [c.mark![0], c.mark![1]])];
    if (!pts.length) return null;
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]), pad = 1;
    const minX = Math.min(...xs) - pad, maxX = Math.max(...xs) + pad, minY = Math.min(...ys) - pad, maxY = Math.max(...ys) + pad;
    return { minX, minY, S: 100 / Math.max(maxX - minX, maxY - minY), span: Math.max(maxX - minX, maxY - minY) };
  }, [sheet]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!view) return <p className="muted">No set geometry to draw.</p>;
  const { minX, minY, S, span } = view;
  const px = (x: number) => (x - minX) * S, py = (y: number) => 100 - (y - minY) * S;
  const world = (e: React.PointerEvent) => {
    const m = svg.current!.getScreenCTM()!.inverse();
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m);
    return [p.x / S + minX, (100 - p.y) / S + minY];
  };
  // camera looks along its local -Z; with X ≈ 90° that's a yaw of rotation_euler[2] around Z
  const yaw = camera.rotation_euler[2];
  const dir = [-Math.sin(yaw), Math.cos(yaw)];
  const half = Math.atan((sensor / 2) / camera.lens), L = span * 0.35;
  const rot = (v: number[], a: number) => [v[0] * Math.cos(a) - v[1] * Math.sin(a), v[0] * Math.sin(a) + v[1] * Math.cos(a)];
  const l = rot(dir, half), r = rot(dir, -half), [cx, cy] = camera.location;
  const aim = [cx + dir[0] * L * 0.75, cy + dir[1] * L * 0.75];

  const start = (d: Drag, key: string) => (e: React.PointerEvent) => {
    e.preventDefault(); e.stopPropagation();
    drag.current = d.kind === "move" && e.shiftKey ? { kind: "aim" } : d;
    (e.target as Element).setPointerCapture(e.pointerId);
    onBegin?.(key);
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const [wx, wy] = world(e);
    if (d.kind === "move") onCamera?.({ ...camera, location: [wx, wy, camera.location[2]] });
    else if (d.kind === "aim") {
      // keep the new yaw within ±π of the old so the euler doesn't jump a full turn
      let a = Math.atan2(-(wx - cx), wy - cy);
      while (a - yaw > Math.PI) a -= 2 * Math.PI;
      while (a - yaw < -Math.PI) a += 2 * Math.PI;
      onCamera?.({ ...camera, rotation_euler: [camera.rotation_euler[0], camera.rotation_euler[1], a] });
    } else if (d.kind === "mark") {
      const old = marks[d.collection] ?? sheet.characters.find((c) => c.collection === d.collection)!.mark!;
      onMark?.(d.collection, [wx, wy, old[2]]);
    }
  };
  const end = () => { drag.current = null; };
  const camGrab = cameraEditable && onCamera ? "grab" : "default";
  return (
    <svg ref={svg} viewBox="0 0 100 100" onPointerMove={move} onPointerUp={end} onPointerCancel={end}
      style={{ width: "100%", aspectRatio: "1", background: "var(--paper)", borderRadius: "var(--radius-view)", touchAction: "none",
      backgroundImage: "radial-gradient(#E4E2DD 1.2px, transparent 1.2px)", backgroundSize: "22px 22px" }} role="img" aria-label="Top-down plan">
      {floors.map((o) => <rect key={o.name} x={px(o.min[0])} y={py(o.max[1])} width={(o.max[0] - o.min[0]) * S}
        height={(o.max[1] - o.min[1]) * S} fill="none" stroke="var(--mist)" strokeWidth={0.4} />)}
      {objs.map((o) => <rect key={o.name} x={px(o.min[0])} y={py(o.max[1])} width={Math.max(0.3, (o.max[0] - o.min[0]) * S)}
        height={Math.max(0.3, (o.max[1] - o.min[1]) * S)} fill="none" stroke="var(--chalk)" strokeWidth={0.5}><title>{o.name}</title></rect>)}
      <polygon points={`${px(cx)},${py(cy)} ${px(cx + l[0] * L)},${py(cy + l[1] * L)} ${px(cx + r[0] * L)},${py(cy + r[1] * L)}`}
        fill="rgba(18,18,17,0.06)" stroke="var(--ink)" strokeWidth={0.6} pointerEvents="none" />
      {sheet.characters.filter((c) => c.mark).map((c) => {
        const m = marks[c.collection] ?? c.mark!;
        const can = !c.library && !!onMark;
        return (
          <g key={c.collection}>
            <circle cx={px(m[0])} cy={py(m[1])} r={can ? 2.4 : 1.8} fill="var(--marigold)" style={{ cursor: can ? "grab" : "default" }}
              onPointerDown={can ? start({ kind: "mark", collection: c.collection }, `mark:${c.collection}`) : undefined}>
              <title>{can ? `Drag to move ${c.name}'s mark` : `${c.name} is linked: move it in Blender`}</title></circle>
            <text x={px(m[0]) + 3} y={py(m[1]) + 1} fontSize={3.4} fontFamily="Hanken Grotesk" fill="var(--graphite)" pointerEvents="none">{c.name}</text>
          </g>
        );
      })}
      {cameraEditable && onCamera && (
        <g>
          <line x1={px(cx)} y1={py(cy)} x2={px(aim[0])} y2={py(aim[1])} stroke="var(--ink)" strokeWidth={0.3} strokeDasharray="1 1" pointerEvents="none" />
          <circle cx={px(aim[0])} cy={py(aim[1])} r={2} fill="var(--paper)" stroke="var(--ink)" strokeWidth={0.6} style={{ cursor: "crosshair" }}
            onPointerDown={start({ kind: "aim" }, `aim:${cameraName}`)}><title>Drag to aim the camera</title></circle>
        </g>
      )}
      <circle cx={px(cx)} cy={py(cy)} r={2.6} fill="var(--ink)" style={{ cursor: camGrab }}
        onPointerDown={cameraEditable && onCamera ? start({ kind: "move" }, `move:${cameraName}`) : undefined}>
        <title>{cameraEditable ? "Drag to move the camera (shift-drag to aim)" : "Edit this camera in Blender"}</title></circle>
      <text x={px(cx) + 3} y={py(cy) + 4} fontSize={3.2} fontFamily="Fragment Mono" fill="var(--lead)" pointerEvents="none">{cameraName} · {Math.round(camera.lens)} mm</text>
    </svg>
  );
}
