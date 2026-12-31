// Where an AI review issue points, as the review's renders show it (src/where.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseWhere, type WhereRenders } from "../src/where.ts";

// a review's renders as run_review_renders returns them: 8 turntable stills, 6 of the walk (frames 1–120), the talk
// (1–96) and the turn test (200–247); six expressions
const r: WhereRenders = {
  videos: { turntable: "tt", walk: "wk", talk: "tk", test_turn: "tu", test_talk: "tl" },
  stills: { turntable: ["t0", "t1", "t2", "t3", "t4", "t5", "t6", "t7"], walk: ["w1", "w2", "w3", "w4", "w5", "w6"] },
  still_frames: { turntable: [1, 11, 21, 31, 41, 51, 61, 72], walk: [1, 25, 49, 72, 96, 120], talk: [1, 20, 39, 58, 77, 96],
                  test_turn: [200, 210, 220, 229, 238, 247], test_talk: [300, 310, 320, 330, 340, 350] },
  expressions: { neutral: "en", smile: "es", talk: "et", blink: "eb", surprise: "eu", frown: "ef" },
};

const at = (frame: number, first: number) => (frame - first + 0.25) / 24;

test("turntable angles show the nearest still", () => {
  assert.deepEqual(parseWhere("turntable 90°", r), { kind: "still", label: "the turntable at 90°", hash: "t2" });
  // as the reviewer is told about each still (review.py)
  assert.deepEqual(parseWhere("turntable, 135 degrees from the front", r), { kind: "still", label: "the turntable at 135°", hash: "t3" });
  assert.equal((parseWhere("Turntable 315°: the left shoulder dips", r) as { hash: string }).hash, "t7");
  assert.equal((parseWhere("turntable, still 5", r) as { hash: string }).hash, "t4");
  assert.equal((parseWhere("turntable front view", r) as { hash: string }).hash, "t0");
  assert.equal((parseWhere("turntable, back", r) as { hash: string }).hash, "t4");
  assert.equal((parseWhere("90° view", r) as { hash: string }).hash, "t2");
  assert.equal(parseWhere("turntable", r), null);                       // no angle: nothing to show but the video
  assert.equal(parseWhere("turntable 90°", { ...r, stills: {} }), null);
});

test("expressions show their still", () => {
  assert.deepEqual(parseWhere("expression: smile", r), { kind: "still", label: "the smile expression", hash: "es" });
  assert.equal((parseWhere("smile expression, mouth corners", r) as { hash: string }).hash, "es");
  assert.equal((parseWhere("expression: talk", r) as { hash: string }).hash, "et");
  assert.equal((parseWhere("surprise: the brows barely lift", r) as { hash: string }).hash, "eu");
  assert.equal(parseWhere("expression: grin", r), null);
});

test("the walk, the talk and the tests seek their video", () => {
  assert.deepEqual(parseWhere("walk, frame 26: the left knee pops", r),
    { kind: "video", key: "walk", label: "the walk at frame 26", seconds: at(26, 1), fraction: null, frame: 26 });
  assert.equal((parseWhere("walk frame 40", r) as { frame: number }).frame, 40);
  assert.equal((parseWhere("walk, frame 49 (still 3 of 6)", r) as { frame: number }).frame, 49);
  assert.equal((parseWhere("walk, still 3", r) as { frame: number }).frame, 49);
  assert.equal((parseWhere("walk, frames 20–68", r) as { frame: number }).frame, 20);
  assert.deepEqual(parseWhere("talk 1.2 s", r),
    { kind: "video", key: "talk", label: "the talking close-up at 1.2 s", seconds: 1.2, fraction: null, frame: null });
  assert.equal((parseWhere("talking close-up, frame 39", r) as { key: string }).key, "talk");
  assert.deepEqual(parseWhere("walk 40%", r),
    { kind: "video", key: "walk", label: "the walk 40% of the way through", seconds: null, fraction: 0.4, frame: null });
  const turn = parseWhere("turn in place motion test, frame 220: the spine stays locked", r);
  assert.deepEqual(turn, { kind: "video", key: "test_turn", label: "the turn test at frame 220", seconds: at(220, 200), fraction: null, frame: 220 });
  assert.equal((parseWhere("turn test f230", r) as { key: string }).key, "test_turn");
  assert.equal((parseWhere("talk test, frame 330: no blink", r) as { key: string }).key, "test_talk");
  // the subject named first wins: the head turn is in the walk
  assert.equal((parseWhere("walk, frame 60: the head turn lags", r) as { key: string }).key, "walk");
  // the video on its own: shown, not sought
  assert.deepEqual(parseWhere("walk", r), { kind: "video", key: "walk", label: "the walk", seconds: null, fraction: null, frame: null });
});

test("what the renders don't hold stays text", () => {
  assert.equal(parseWhere("walk, frame 500", r), null);                 // outside the video
  assert.equal(parseWhere("walk, frame 10", { ...r, still_frames: {} }), null);
  assert.equal(parseWhere("turn test, frame 220", { ...r, videos: { walk: "wk" } }), null);
  assert.equal(parseWhere("hands", r), null);
  assert.equal(parseWhere("overall", r), null);
  assert.equal(parseWhere("", r), null);
  assert.equal(parseWhere("x", {}), null);
});
