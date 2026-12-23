/** The motion check (dolly_core.motioncheck): foot slide, pops and flipped knees measured on the rig. Report only. */
export type MotionIssue = {
  kind: "foot_slide" | "joint_pop" | "ik_flip" | "position_pop" | "dead_stare" | "fixed_eyes"; joint: string; frame: number; value: number;
  unit: "mm" | "deg" | "s";
  severity: "high" | "medium" | "low"; text: string;
};
export type MotionFoot = { contacts: [number, number][]; planted_frames: number; max_slide_mm: number; slide_frame: number | null };
export type MotionJoint = { min_deg: number; max_deg: number; max_jump_deg: number; jump_frame: number; pops: number[] };
export type MotionCheck = {
  skipped?: string; frames?: [number, number]; fps?: number; ok?: boolean; summary?: string;
  feet?: Record<string, MotionFoot>; joints?: Record<string, MotionJoint>;
  ik_flips?: { joint: string; frames: [number, number]; behind_mm: number }[];
  hips?: { path_m: number; net_m: number; speed_m_s: number; bob_cm: number } | null;
  issues?: MotionIssue[]; issue_count?: number; rig?: string; action?: string;
  /** The face's blinks (when it has ARKit eye keys): full blinks, over how long, and whether the lids ever shut. */
  eyes?: { blinks: number; seconds: number; closes_fully: boolean } | null;
};

const SIDE: Record<string, string> = { L: "Left", R: "Right" };

/** "Left foot", "Right knee", "Hips". */
export const jointLabel = (j: string) => {
  const [s, rest] = j.includes(" ") ? [j.slice(0, 1), j.slice(2)] : ["", j];
  const part = rest === "wrist" ? "hand" : rest === "ankle" ? "foot" : rest;
  return s && SIDE[s] ? `${SIDE[s]} ${part}` : part.charAt(0).toUpperCase() + part.slice(1);
};

/** One line for a chip or a list: "3 issues · worst: left foot slides 14 mm at frame 40" / "Clean". */
export function motionHeadline(m: MotionCheck): string {
  if (m.skipped) return `Not measured: ${m.skipped}`;
  const n = m.issue_count ?? m.issues?.length ?? 0;
  if (!n) return m.eyes ? "Clean: no foot slide, pops, flipped knees or dead stare" : "Clean: no foot slide, pops or flipped knees";
  return `${n} issue${n === 1 ? "" : "s"} · ${m.issues![0].text}`;
}

/** Rows for the feet: contacts and the most a planted foot moved. */
export function footRows(m: MotionCheck) {
  return Object.entries(m.feet ?? {}).sort(([a], [b]) => a.localeCompare(b)).map(([s, f]) => ({
    label: `${SIDE[s] ?? s} foot`, contacts: f.contacts.length, slide: f.max_slide_mm, frame: f.slide_frame,
  }));
}

/** Rows for knees and elbows: range of the angle and its biggest jump between two frames. */
export function jointRows(m: MotionCheck) {
  const order = ["L knee", "R knee", "L elbow", "R elbow"];
  return Object.entries(m.joints ?? {}).sort(([a], [b]) => order.indexOf(a) - order.indexOf(b)).map(([k, j]) => ({
    label: jointLabel(k), range: `${Math.round(j.min_deg)}–${Math.round(j.max_deg)}°`, jump: j.max_jump_deg, frame: j.jump_frame, pops: j.pops.length,
  }));
}
