/** Where an AI review issue points ("turntable 90°", "walk, frame 40", "talk 1.2 s", "expression: smile"), as the
 *  review's own renders show it: a still (a turntable angle or an expression) or a moment in one of its videos. Pure.
 *  The reviewer is shown the files its ``where`` names (workers/dolly_worker/review.py, run_ai_review's listing). */

/** The parts of a review's renders this reads (run_review_renders' result). */
export type WhereRenders = {
  videos?: Record<string, string>;
  stills?: Record<string, string[]>;
  /** The frame each still is of, by video; a video starts at its first still's frame (ffmpeg -start_number). */
  still_frames?: Record<string, number[]>;
  expressions?: Record<string, string>;
};

export type Spot =
  | { kind: "still"; label: string; hash: string }
  /** ``seconds`` into the video ``key`` (walk, talk, test_turn, ...), or ``fraction`` of its length; neither = just
   *  show the video. ``frame``: the frame named, for the label. */
  | { kind: "video"; key: string; label: string; seconds: number | null; fraction: number | null; frame: number | null };

const VIDEO_FPS = 24;

type Subject = { at: number; kind: "turntable" | "expression" | "video"; key?: string; name: string };

/** The subject the text names first: the turntable, an expression, the walk, the talking close-up or a motion test. */
function subjects(s: string, r: WhereRenders): Subject[] {
  const found: Subject[] = [];
  const add = (re: RegExp, sub: Omit<Subject, "at">) => {
    const m = re.exec(s);
    if (m) found.push({ ...sub, at: m.index });
  };
  add(/\bturntable|\brest pose|\bt-pose/, { kind: "turntable", name: "the turntable" });
  add(/\bexpressions?\b/, { kind: "expression", name: "expression" });
  const v = r.videos ?? {};
  if (v.test_turn) add(/\bturn(?:ing)?(?:[ -]in[ -]place)?(?: motion)? test\b|\bturn[ -]in[ -]place\b|^turn\b/, { kind: "video", key: "test_turn", name: "the turn test" });
  if (v.test_talk) add(/\btalk(?:ing)?(?: motion)? test\b/, { kind: "video", key: "test_talk", name: "the talk test" });
  if (v.walk) add(/\bwalk/, { kind: "video", key: "walk", name: "the walk" });
  if (v.talk) add(/\btalk(?:ing)?\b(?!(?: motion)? test)|\bclose-?up\b/, { kind: "video", key: "talk", name: "the talking close-up" });
  return found.sort((a, b) => a.at - b.at);
}

const num = (x: string) => Number(x);

/** The still or video moment ``where`` names, or null when it names none of the review's renders (it stays text). */
export function parseWhere(where: string, r: WhereRenders): Spot | null {
  const s = (where ?? "").toLowerCase().replace(/\s+/g, " ").trim();
  if (!s) return null;
  const subs = subjects(s, r);
  const exprs = Object.keys(r.expressions ?? {});
  const exprIn = (t: string) => exprs.map((k) => ({ k, m: new RegExp(`\\b${k.replace(/[^a-z0-9_]/g, "")}\\b`).exec(t) }))
    .filter((x) => x.m).sort((a, b) => a.m!.index - b.m!.index)[0]?.k;
  const turn = r.stills?.turntable ?? [];
  const degrees = /(-?\d+(?:\.\d+)?)\s*(?:°|º|deg\b|degrees?\b)/.exec(s);
  const angle = (deg: number): Spot | null => {
    if (!turn.length) return null;
    const n = turn.length, i = ((Math.round((deg / 360) * n) % n) + n) % n;
    return { kind: "still", label: `the turntable at ${Math.round((i * 360) / n)}°`, hash: turn[i] };
  };
  for (const sub of subs) {
    if (sub.kind === "expression") {
      const k = exprIn(s);
      if (k) return { kind: "still", label: `the ${k} expression`, hash: r.expressions![k] };
      continue;
    }
    if (sub.kind === "turntable") {
      const still = /\bstill (\d+)/.exec(s);
      if (degrees) return angle(num(degrees[1]));
      if (still && turn[num(still[1]) - 1]) return angle(((num(still[1]) - 1) * 360) / turn.length);
      if (/\bfront\b/.test(s)) return angle(0);
      if (/\bback\b|\bbehind\b/.test(s)) return angle(180);
      continue;
    }
    return moment(s, sub.key!, sub.name, r);
  }
  // no subject: an expression named on its own ("smile: ..."), or an angle ("90° view", "front view")
  const k = exprIn(s.split(/[:,;]/)[0]);
  if (k && k !== "talk") return { kind: "still", label: `the ${k} expression`, hash: r.expressions![k] };
  if (degrees) return angle(num(degrees[1]));
  if (/^front( view)?\b/.test(s)) return angle(0);
  return null;
}

/** A moment in a video: a frame ("frame 40", "frames 20–68": its first), a still ("still 3 of 6"), a time ("1.2 s")
 *  or a share of it ("40%"); a frame outside the video leaves the text as it is. */
function moment(s: string, key: string, name: string, r: WhereRenders): Spot | null {
  const frames = r.still_frames?.[key] ?? [];
  const first = frames[0], last = frames[frames.length - 1];
  const at = (frame: number): Spot | null => {
    if (first == null || frame < first || frame > last) return null;
    return { kind: "video", key, label: `${name} at frame ${frame}`, seconds: (frame - first + 0.25) / VIDEO_FPS, fraction: null, frame };
  };
  const f = /\bframes? (\d+)/.exec(s) ?? /\bf(\d+)\b/.exec(s);
  if (f) return at(num(f[1]));
  const still = /\bstill (\d+)/.exec(s);
  if (still) {
    const frame = frames[num(still[1]) - 1];
    return frame != null ? at(frame) : null;
  }
  const t = /(\d+(?:\.\d+)?) ?(?:s|sec|secs|seconds?)\b/.exec(s);
  if (t) return { kind: "video", key, label: `${name} at ${num(t[1])} s`, seconds: num(t[1]), fraction: null, frame: null };
  const pct = /(\d+(?:\.\d+)?) ?%/.exec(s);
  if (pct && num(pct[1]) <= 100)
    return { kind: "video", key, label: `${name} ${num(pct[1])}% of the way through`, seconds: null, fraction: num(pct[1]) / 100, frame: null };
  return { kind: "video", key, label: name, seconds: null, fraction: null, frame: null };
}
