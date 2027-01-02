/** The stick figure of a body plan (keys.json → preview, dolly_core.retarget): points per frame in the rig's
 *  armature space (Z up, the character facing -Y), drawn from the side and from the front so a transfer can be
 *  checked and tuned before anything is keyed. */
export type Vec3 = [number, number, number];
export type PlanPreview = {
  points: Record<string, Vec3[]>; bones: [string, string][]; contacts: Record<string, [number, number][]>;
};
export type BodyPlan = { frames: number; fps: number; preview?: PlanPreview; options?: Tuning; report?: Record<string, unknown> };
export type Tuning = { trim: [number, number] | null; smoothing: number; foot_lock: boolean; hands_off_body: boolean;
  toes_clear?: boolean };
export const DEFAULT_TUNING: Tuning = { trim: null, smoothing: 1, foot_lock: true, hands_off_body: true, toes_clear: true };
export type View = "side" | "front";

/** A point seen from a view, as [across, up]: from the side, forward (-Y) is to the right; from the front, as when
 *  facing the character, their left (+X) is on your right. */
export const project = (p: Vec3, view: View): [number, number] => (view === "side" ? [-p[1], p[2]] : [p[0], p[2]]);

/** Is this foot ("L" | "R") planted at this frame (0-based)? */
export const planted = (pv: PlanPreview, side: string, frame: number) =>
  (pv.contacts[side] ?? []).some(([a, b]) => frame >= a && frame <= b);

/** How the figure fits a view: the height of the whole clip (so the scale never jumps) and, per frame, where the hips
 *  are across, which the view follows (so a walk stays in frame, and the ground marks show the travel). */
export function fit(pv: PlanPreview, view: View) {
  let lo = Infinity, hi = -Infinity, half = 0;
  const hips = pv.points.hips ?? [];
  for (const pts of Object.values(pv.points)) {
    pts.forEach((p, i) => {
      const [x, z] = project(p, view);
      lo = Math.min(lo, z); hi = Math.max(hi, z);
      if (hips[i]) half = Math.max(half, Math.abs(x - project(hips[i], view)[0]));
    });
  }
  const ground = Math.min(lo, 0);
  return { ground, top: hi, height: Math.max(hi - ground, 1e-6), halfWidth: half, centre: (i: number) => (hips[i] ? project(hips[i], view)[0] : 0) };
}

/** Ground marks every ``step`` (rig units) that fall inside [centre - half, centre + half]. */
export function groundMarks(centre: number, half: number, step = 0.25): number[] {
  const out: number[] = [];
  for (let x = Math.ceil((centre - half) / step) * step; x <= centre + half + 1e-9; x += step) out.push(+x.toFixed(6));
  return out;
}

/** The settings as the request body, leaving out what's the default. */
export function tuningBody(t: Tuning) {
  return { ...(t.trim ? { trim: t.trim } : {}), ...(t.smoothing !== 1 ? { smoothing: t.smoothing } : {}), ...(!t.foot_lock ? { foot_lock: false } : {}),
           ...(t.hands_off_body === false ? { hands_off_body: false } : {}), ...(t.toes_clear === false ? { toes_clear: false } : {}) };
}

/** "frames 10–100 · smoothing ×0.5 · feet free" / "default settings". */
export function tuningLabel(t: Tuning): string {
  const bits = [t.trim && `captured frames ${t.trim[0]}–${t.trim[1]}`, t.smoothing !== 1 && `smoothing ×${t.smoothing}`, !t.foot_lock && "feet not locked",
                t.hands_off_body === false && "hands not kept off the body", t.toes_clear === false && "toes not kept off the floor"].filter(Boolean);
  return bits.length ? bits.join(" · ") : "default settings";
}
