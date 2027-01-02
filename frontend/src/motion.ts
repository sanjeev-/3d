/** The motion check (dolly_core.motioncheck): foot slide, pops and flipped knees measured on the rig. Report only. */
export type MotionIssue = {
  kind: "foot_slide" | "joint_pop" | "ik_flip" | "position_pop" | "dead_stare" | "fixed_eyes" | "hand_in_body"
    | "stiff_joint" | "foot_slap" | "toe_drag" | "arm_with_leg" | "mouth_shut_loud" | "mouth_open_silent";
  joint: string; frame: number; value: number; frames?: [number, number];
  unit: "mm" | "deg" | "s" | "frames" | "corr";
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
  /** The jaw against the voice (a take's audio, or a motion test's words): absent or null when there was no voice. */
  mouth?: { from: "audio" | "words"; ok: boolean; loud_frames: number; skipped?: string | null; summary: string } | null;
  /** A hand (wrist or fingertip) inside the torso or a thigh for more than a frame; absent when the body wasn't measured. */
  hands_in_body?: { hand: string; part: string; frames: [number, number]; depth_mm: number }[];
  /** A knee, elbow, arm or leg swing, the spine or the head's turn frozen while the body travels or turns; absent
   * when it wasn't measured (no hip joints). */
  stiff?: { what: "knee" | "elbow" | "arm" | "leg" | "spine" | "head"; side: string; joint: string; frames: [number, number];
            range_deg: number; while: "travels" | "turns"; seconds: number }[];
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
  if (!n) {
    const checked = ["foot slide", "pops", "flipped knees", ...(m.hands_in_body ? ["hands through the body"] : []),
                     ...(m.stiff ? ["stiff joints"] : []),
                     ...(m.eyes ? ["dead stare"] : [])];
    return `Clean: no ${checked.slice(0, -1).join(", ")} or ${checked[checked.length - 1]}`;
  }
  return `${n} issue${n === 1 ? "" : "s"} · ${m.issues![0].text}`;
}

/** Rows for the feet: contacts and the most a planted foot moved. */
export function footRows(m: MotionCheck) {
  return Object.entries(m.feet ?? {}).sort(([a], [b]) => a.localeCompare(b)).map(([s, f]) => ({
    side: s, label: `${SIDE[s] ?? s} foot`, contacts: f.contacts.length, slide: f.max_slide_mm, frame: f.slide_frame,
  }));
}

/** Rows for knees and elbows: range of the angle and its biggest jump between two frames. */
export function jointRows(m: MotionCheck) {
  const order = ["L knee", "R knee", "L elbow", "R elbow"];
  return Object.entries(m.joints ?? {}).sort(([a], [b]) => order.indexOf(a) - order.indexOf(b)).map(([k, j]) => ({
    joint: k, label: jointLabel(k), range: `${Math.round(j.min_deg)}–${Math.round(j.max_deg)}°`, jump: j.max_jump_deg, frame: j.jump_frame, pops: j.pops.length,
  }));
}

/** A motion video's frames: the first and last frame of the file it shows, and how fast it plays. Every review and
 *  change video is encoded at 24 fps from its first rendered frame (review.py, motion.py: ffmpeg -framerate 24
 *  -start_number <first>), whatever the scene's own rate, so a frame's time in the video is (frame − first) / 24. */
export type VideoRange = { first: number; last: number; fps: number };
export const VIDEO_FPS = 24;
/** The most frames a change's before/after or test video holds (run_change_motion's max_frames). */
export const CHANGE_VIDEO_FRAMES = 120;

/** The range a motion check measured, as the video filmed over the same frames shows it (the review's walk and
 *  tests, a change's tests); ``cap`` limits it to the frames the video holds. Null when it wasn't measured. */
export function checkRange(m: MotionCheck | undefined, cap = 0, fps = VIDEO_FPS): VideoRange | null {
  if (!m || m.skipped || !m.frames) return null;
  const [first, last] = m.frames;
  return { first, last: cap > 0 ? Math.min(last, first + cap - 1) : last, fps };
}

/** Where to seek a video to show ``frame``: seconds from its start, a quarter of a frame in, so the browser shows that
 *  frame and not the one before it. Null when the video doesn't hold the frame. */
export function frameTime(frame: number, v: VideoRange): number | null {
  if (!Number.isFinite(frame) || frame < v.first || frame > v.last) return null;
  return (frame - v.first + 0.25) / v.fps;
}

/** The frame a video shows at ``seconds`` (the inverse of frameTime): for the scrubber's frame readout. */
export const timeFrame = (seconds: number, v: VideoRange) =>
  Math.min(v.last, v.first + Math.max(0, Math.floor(seconds * v.fps + 1e-6)));

export type IssueMarker = { frame: number; to: number; left: number; width: number; severity: MotionIssue["severity"]; text: string };

/** One marker per issue on a strip under the video: where it starts (and how long it lasts) as fractions of the
 *  video, issues outside the video left out. ``left`` and ``width`` are 0–1. */
export function issueMarkers(m: MotionCheck, v: VideoRange): IssueMarker[] {
  const span = Math.max(1, v.last - v.first + 1);
  return (m.issues ?? []).flatMap((x) => {
    const [a, b] = x.frames ?? [x.frame, x.frame];
    const from = Math.max(a, v.first), to = Math.min(b, v.last);
    if (from > to) return [];
    return [{ frame: frameTime(x.frame, v) != null ? x.frame : from, to, left: (from - v.first) / span,
              width: (to - from + 1) / span, severity: x.severity, text: x.text }];
  });
}

/** The motion check against an earlier one (the previous version's review): each issue still there or new (matched by
 *  kind and joint, one for one, the nearest in frames), the earlier issues that are gone, and the numbers before and after. */
export type MotionChanges = {
  status: ("still" | "new")[];                     // per issue of the later check, in its order
  fixed: MotionIssue[];
  counts: { fixed: number; still: number; new: number };
  slide: Record<string, number>;                   // foot side -> the earlier check's worst planted slide (mm)
  jump: Record<string, number>;                    // joint -> the earlier check's biggest jump (°)
};

export function motionChanges(before: MotionCheck | undefined, after: MotionCheck | undefined): MotionChanges | null {
  if (!before || !after || before.skipped || after.skipped) return null;
  const key = (x: MotionIssue) => `${x.kind}|${x.joint}`;
  const left = new Map<string, MotionIssue[]>();
  for (const x of [...(before.issues ?? [])].sort((a, b) => a.frame - b.frame)) left.set(key(x), [...(left.get(key(x)) ?? []), x]);
  const status = (after.issues ?? []).map((x) => {
    const same = left.get(key(x));
    if (!same?.length) return "new" as const;
    let at = 0;                                     // the earlier issue nearest in frames is the same one
    same.forEach((y, i) => { if (Math.abs(y.frame - x.frame) < Math.abs(same[at].frame - x.frame)) at = i; });
    same.splice(at, 1);
    return "still" as const;
  });
  const fixed = [...left.values()].flat().sort((a, b) => a.frame - b.frame);
  const pick = <T,>(o: Record<string, T> | undefined, f: (v: T) => number) =>
    Object.fromEntries(Object.entries(o ?? {}).map(([k, v]) => [k, f(v)]));
  return { status, fixed, counts: { fixed: fixed.length, still: status.filter((s) => s === "still").length, new: status.filter((s) => s === "new").length },
           slide: pick(before.feet, (f) => f.max_slide_mm), jump: pick(before.joints, (j) => j.max_jump_deg) };
}

/** One measured motion of a review against the previous version's (backend production.motion_changes.review_motion):
 *  in What changed and on Style's base-model cards. ``counts`` is null when there was nothing to compare with. */
export type MotionRow = {
  key: string; label: string; skipped: string | null; issues: number; headline: string;
  against: number | null; against_created: string | null;
  counts: MotionChanges["counts"] | null; fixed: string[]; new: string[];
};

/** "2 motion issues · 1 fixed, 1 new since the last version" / "Clean · 2 fixed since the last version" /
 *  "Not measured: no rig". ``what`` names the motion ("Walk: 2 issues"); without it, "motion issues". */
export function motionSince(r: Pick<MotionRow, "skipped" | "issues" | "counts">, what = "", since = "the last version"): string {
  if (r.skipped) return `${what ? `${what} not` : "Not"} measured: ${r.skipped}`;
  const n = r.issues;
  const head = n ? `${what ? `${what}: ` : ""}${n} ${what ? "" : "motion "}issue${n === 1 ? "" : "s"}` : `${what ? `${what}: c` : "C"}lean`;
  const c = r.counts;
  if (!c) return head;
  const parts = [c.fixed && `${c.fixed} fixed`, c.new && `${c.new} new`].filter(Boolean);
  if (parts.length) return `${head} · ${parts.join(", ")} since ${since}`;
  return n ? `${head} · ${n === 1 ? "still there" : "all still there"} since ${since}` : `${head}, as in ${since}`;
}

/** A reviewed version's motion check in brief (backend production.motion_changes.motion_numbers), by motion key. */
export type MotionNumbers = Record<string, { label: string; issues: number; slide_mm: number | null }>;
export type MotionSeries = { key: string; label: string; unit: "issues" | "mm"; values: (number | null)[]; max: number };

/** One line per measured motion across reviewed versions (oldest first) for the Review page's history: the walk's
 *  issues and its worst planted slide, then each test's issues. A version that didn't measure it is null (a gap).
 *  Lower is better; ``max`` is the line's own scale (at least 1 issue or 10 mm). */
export function motionSeries(points: { motion?: MotionNumbers }[]): MotionSeries[] {
  const keys: [string, string][] = [];
  for (const p of points) for (const [k, v] of Object.entries(p.motion ?? {}))
    if (!keys.some(([x]) => x === k)) keys.push([k, v.label]);
  keys.sort(([a], [b]) => (a === "walk" ? -1 : b === "walk" ? 1 : a.localeCompare(b)));
  const out: MotionSeries[] = [];
  for (const [k, label] of keys) {
    const issues = points.map((p) => p.motion?.[k]?.issues ?? null);
    out.push({ key: `${k}:issues`, label: `${label} issues`, unit: "issues", values: issues, max: Math.max(1, ...issues.map((v) => v ?? 0)) });
    const slide = points.map((p) => p.motion?.[k]?.slide_mm ?? null);
    if (k === "walk" && slide.some((v) => v != null))
      out.push({ key: `${k}:slide`, label: `${label}: worst slide`, unit: "mm", values: slide, max: Math.max(10, ...slide.map((v) => v ?? 0)) });
  }
  return out;
}

/** A fix-round run in brief (backend production.motion_changes.run_motion): per measured motion, its issues where the
 *  run started (null: not measured there) and in the last round that measured it. */
export type RunMotion = { key: string; label: string; before: number | null; after: number; round: number };

/** "Motion better: walk 3 → 1 issues · turn in place test 2 issues (not measured at the start)". Better when some
 *  motion has fewer issues and none more; worse when any has more; else unchanged. Empty when nothing was measured. */
export function runMotionSummary(rows: RunMotion[]): { text: string; trend: "better" | "worse" | "same" | null } {
  if (!rows.length) return { text: "", trend: null };
  const issues = (n: number) => `${n} issue${n === 1 ? "" : "s"}`;
  const parts = rows.map((r) => {
    const name = r.key === "walk" ? "walk" : r.label.charAt(0).toLowerCase() + r.label.slice(1);
    return r.before == null ? `${name} ${issues(r.after)} (not measured at the start)` : `${name} ${r.before} → ${issues(r.after)}`;
  });
  const known = rows.filter((r) => r.before != null);
  const trend = !known.length ? null : known.some((r) => r.after > r.before!) ? "worse" : known.some((r) => r.after < r.before!) ? "better" : "same";
  const head = trend === "better" ? "Motion better" : trend === "worse" ? "Motion worse" : trend === "same" ? "Motion unchanged" : "Motion";
  return { text: `${head}: ${parts.join(" · ")}`, trend };
}

/** A fix-round run in brief, as What changed shows it (backend ``production.review.rounds_brief``). */
export type RoundsBrief = {
  rounds: number; focus: string[]; stopped: string | null; stopped_text: string | null;
  start_score: number | null;                        // the focus score of the review the run started from
  best: { round: number; score: number; review: number; state: string } | null;   // its highest-scoring round
  pending: number; review: number | null; target: string; motion: RunMotion[];
};

/** "Stopped: the reviewer says it reads as human · 3 rounds · best round 3: focus 6.5 (from 3.5, +3.0) · Motion
 *  better: walk 3 → 1 issue · 3 waiting for you". ``worse`` when the best round scores below the start or motion got
 *  worse. A failed run says how far it got, and the job's error. */
export function roundsBriefLine(b: RoundsBrief, status: string, error = ""): { text: string; worse: boolean } {
  const n = (k: number) => `${k} round${k === 1 ? "" : "s"}`;
  const head = status === "failed" ? `Failed after ${n(b.rounds)}${error ? `: ${error}` : ""}`
    : `Stopped: ${b.stopped_text ?? b.stopped?.replace(/_/g, " ") ?? "done"}`;
  const parts = [head];
  if (status !== "failed") parts.push(b.rounds ? n(b.rounds) : "no round was made");
  if (b.best) {
    const d = b.start_score != null ? b.best.score - b.start_score : null;
    parts.push(`best round ${b.best.round}: focus ${b.best.score.toFixed(1)}` + (b.start_score != null
      ? ` (from ${b.start_score.toFixed(1)}, ${d! >= 0 ? "+" : "−"}${Math.abs(d!).toFixed(1)})` : ""));
  } else if (b.rounds) parts.push("no round was scored");
  const motion = runMotionSummary(b.motion);
  if (motion.text) parts.push(motion.text);
  if (b.pending) parts.push(`${b.pending} waiting for you`);
  return { text: parts.join(" · "),
           worse: motion.trend === "worse" || (b.best != null && b.start_score != null && b.best.score < b.start_score) };
}

/** A lip sync's jaw against the take's voice (dolly_core.lipcheck), on the lip sync change card. Report only. */
export type VoiceCheck = {
  from: "audio" | "words"; ok: boolean; issues: MotionIssue[]; summary: string; skipped?: string | null;
  /** Stretches where the lip sync from the words didn't follow the audio, so its jaw was made to (before keying). */
  followed?: MotionIssue[];
  levels?: { loud: number; floor: number; loud_at: number; quiet_at: number } | null;
};

/** "Against its audio: the mouth moves with the voice" / "Against the words (no audio): 2 to look at". */
export function voiceHeadline(v: VoiceCheck): string {
  const src = v.from === "audio" ? "Against its audio" : "Against the words (no audio)";
  if (v.skipped) return `${src}: not judged (${v.skipped})`;
  if (v.ok) return `${src}: the mouth moves with the voice`;
  return `${src}: ${v.issues.length} to look at`;
}

/** What changed: one shot's motion issues new and gone over the window (backend production.motion_since). */
export type MotionShotSince = { shot: string; order: number;
  new: (MotionIssue & { character: string; first_check?: boolean })[]; gone: (MotionIssue & { character: string })[] };

/** "sh010" and "1 new · 2 gone" (+ "· measured for the first time"); ``worse`` when something new came in on a shot
 *  that was measured before. */
export function motionShotSinceLine(s: MotionShotSince): { main: string; sub: string; worse: boolean } {
  const first = s.new.length > 0 && s.new.every((i) => i.first_check);
  const parts = [s.new.length && `${s.new.length} new`, s.gone.length && `${s.gone.length} gone`].filter(Boolean);
  return { main: s.shot, sub: parts.join(" · ") + (first ? " · measured for the first time" : ""), worse: s.new.length > 0 && !first };
}
