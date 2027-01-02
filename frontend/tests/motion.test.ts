// The motion check's labels and rows (src/motion.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { checkRange, footRows, frameTime, issueMarkers, jointLabel, jointRows, motionChanges, motionHeadline, motionSeries, motionShotSinceLine, motionSince, roundsBriefLine, runMotionSummary, timeFrame, voiceHeadline, type MotionCheck, type MotionIssue, type RoundsBrief, type VoiceCheck } from "../src/motion.ts";

const m: MotionCheck = {
  frames: [1, 109], ok: false, summary: "",
  feet: { R: { contacts: [[1, 3], [20, 39]], planted_frames: 22, max_slide_mm: 5, slide_frame: 39 },
          L: { contacts: [[2, 21]], planted_frames: 20, max_slide_mm: 14.2, slide_frame: 40 } },
  joints: { "R elbow": { min_deg: 153.2, max_deg: 164.6, max_jump_deg: 1, jump_frame: 84, pops: [] },
            "L knee": { min_deg: 121.5, max_deg: 175.2, max_jump_deg: 9.4, jump_frame: 109, pops: [37, 73] } },
  issues: [{ kind: "foot_slide", joint: "L foot", frame: 40, value: 14.2, unit: "mm", severity: "medium", text: "left foot slides 14 mm at frame 40" }],
  issue_count: 3,
};

test("joint labels read as body parts", () => {
  assert.equal(jointLabel("L foot"), "Left foot");
  assert.equal(jointLabel("R wrist"), "Right hand");
  assert.equal(jointLabel("L ankle"), "Left foot");
  assert.equal(jointLabel("hips"), "Hips");
});

test("the headline names the count and the worst issue, or says it's clean or why it wasn't measured", () => {
  assert.equal(motionHeadline(m), "3 issues · left foot slides 14 mm at frame 40");
  assert.equal(motionHeadline({ ...m, issues: [], issue_count: 0 }), "Clean: no foot slide, pops or flipped knees");
  assert.equal(motionHeadline({ ...m, issues: [], issue_count: 0, hands_in_body: [] }),
               "Clean: no foot slide, pops, flipped knees or hands through the body");
  assert.equal(motionHeadline({ ...m, issues: [], issue_count: 0, hands_in_body: [], stiff: [] }),
               "Clean: no foot slide, pops, flipped knees, hands through the body or stiff joints");
  assert.equal(motionHeadline({ ...m, issues: [], issue_count: 0, hands_in_body: [], eyes: { blinks: 3, seconds: 4, closes_fully: true } }),
               "Clean: no foot slide, pops, flipped knees, hands through the body or dead stare");
  assert.equal(motionHeadline({ ...m, issues: [], issue_count: 0, eyes: { blinks: 3, seconds: 4, closes_fully: true } }),
               "Clean: no foot slide, pops, flipped knees or dead stare");
  assert.equal(motionHeadline({ skipped: "nothing animates this rig" }), "Not measured: nothing animates this rig");
});

test("feet and joints come out in a stable order", () => {
  assert.deepEqual(footRows(m).map((r) => [r.label, r.contacts, r.slide]), [["Left foot", 1, 14.2], ["Right foot", 2, 5]]);
  assert.deepEqual(jointRows(m).map((r) => [r.label, r.range, r.pops]), [["Left knee", "122–175°", 2], ["Right elbow", "153–165°", 0]]);
});

// frame → seconds in a motion video (24 fps from its first rendered frame), and the issue strip under it

const close = (a: number | null, b: number) => assert.ok(a != null && Math.abs(a - b) < 1e-9, `${a} ≈ ${b}`);

test("a frame's time in the video: at the start, in the middle, past the end", () => {
  const v = checkRange(m)!;                                    // the walk, frames 1–109
  assert.deepEqual(v, { first: 1, last: 109, fps: 24 });
  close(frameTime(1, v), 0.25 / 24);                           // a quarter of a frame in, so the browser shows frame 1
  close(frameTime(49, v), 48.25 / 24);
  close(frameTime(109, v), 108.25 / 24);
  assert.equal(frameTime(110, v), null);                       // past the end: the video doesn't hold it
  assert.equal(frameTime(0, v), null);
  assert.equal(timeFrame(frameTime(49, v)!, v), 49);           // and back
  assert.equal(timeFrame(0, v), 1);
  assert.equal(timeFrame(99, v), 109);
});

test("a test with its own range, and a change's video capped at its frames", () => {
  const turn: MotionCheck = { frames: [1001, 1072], ok: true, issues: [] };
  const v = checkRange(turn)!;
  close(frameTime(1001, v), 0.25 / 24);
  close(frameTime(1025, v), 24.25 / 24);                       // a second in, whatever the file's frame numbers
  const capped = checkRange({ frames: [1, 200] }, 120)!;
  assert.equal(capped.last, 120);
  assert.equal(frameTime(150, capped), null);
  assert.equal(checkRange({ skipped: "no rig" }), null);
  assert.equal(checkRange(undefined), null);
});

test("markers: one per issue in the video, placed and sized along it", () => {
  const issue = (frame: number, frames?: [number, number], severity: MotionIssue["severity"] = "medium"): MotionIssue =>
    ({ kind: "foot_slide", joint: "L foot", frame, frames, value: 1, unit: "mm", severity, text: `at ${frame}` });
  const v = { first: 1, last: 100, fps: 24 };
  const marks = issueMarkers({ issues: [issue(1), issue(51, [51, 75], "high"), issue(150), issue(90, [90, 130])] }, v);
  assert.deepEqual(marks.map((x) => [x.frame, x.to, x.left, x.width, x.severity]),
                   [[1, 1, 0, 0.01, "medium"], [51, 75, 0.5, 0.25, "high"], [90, 100, 0.89, 0.11, "medium"]]);
  // an issue that starts before the video and runs into it seeks to the video's first frame
  assert.deepEqual(issueMarkers({ issues: [issue(5, [5, 20])] }, { first: 10, last: 40, fps: 24 }).map((x) => x.frame), [10]);
});

test("against the previous version: still there, new, fixed, and the numbers before", () => {
  const issue = (kind: MotionIssue["kind"], joint: string, frame: number): MotionIssue =>
    ({ kind, joint, frame, value: 1, unit: "mm", severity: "medium", text: `${joint} ${kind} at ${frame}` });
  const before: MotionCheck = { ...m, issues: [issue("joint_pop", "L knee", 73), issue("joint_pop", "L knee", 37), issue("foot_slide", "L foot", 40)] };
  const after: MotionCheck = { ...m, issues: [issue("joint_pop", "L knee", 75), issue("hand_in_body", "L wrist", 80)],
    feet: { L: { ...m.feet!.L, max_slide_mm: 3 } } };
  const c = motionChanges(before, after)!;
  assert.deepEqual(c.status, ["still", "new"]);
  assert.deepEqual(c.fixed.map((x) => x.text), ["L knee joint_pop at 37", "L foot foot_slide at 40"]);   // 75 is the pop at 73
  assert.deepEqual(c.counts, { fixed: 2, still: 1, new: 1 });
  assert.equal(c.slide.L, 14.2);                                  // the earlier walk's worst slide, beside today's 3 mm
  assert.equal(c.jump["L knee"], 9.4);
  assert.equal(motionChanges(before, { skipped: "no rig" }), null);
  assert.equal(motionChanges(undefined, after), null);
  assert.deepEqual(motionChanges({ ...m, issues: [] }, { ...m, issues: [] })!.counts, { fixed: 0, still: 0, new: 0 });
});

test("motionChanges: the same case as the backend's twin (backend/tests/test_motion_changes.py)", () => {
  const x = (kind: MotionIssue["kind"], joint: string, frame: number): MotionIssue =>
    ({ kind, joint, frame, value: 1, unit: "mm", severity: "high", text: `${joint} ${kind} at frame ${frame}` });
  const before = { frames: [1, 96] as [number, number], issues: [x("foot_slide", "L ankle", 40), x("foot_slide", "L ankle", 80), x("joint_pop", "R knee", 12)] };
  const after = { frames: [1, 96] as [number, number], issues: [x("foot_slide", "L ankle", 78), x("ik_flip", "L knee", 50), x("foot_slide", "L ankle", 79)] };
  const c = motionChanges(before, after)!;
  assert.deepEqual(c.status, ["still", "new", "still"]);
  assert.deepEqual(c.fixed.map((i) => i.frame), [12]);
  assert.deepEqual(c.counts, { fixed: 1, still: 2, new: 1 });
});

test("motionSince says how a version's walk compares with the last version's", () => {
  const counts = (fixed: number, still: number, n: number) => ({ fixed, still, new: n });
  assert.equal(motionSince({ skipped: null, issues: 2, counts: null }), "2 motion issues");
  assert.equal(motionSince({ skipped: null, issues: 2, counts: counts(1, 1, 1) }), "2 motion issues · 1 fixed, 1 new since the last version");
  assert.equal(motionSince({ skipped: null, issues: 1, counts: counts(0, 1, 0) }), "1 motion issue · still there since the last version");
  assert.equal(motionSince({ skipped: null, issues: 3, counts: counts(0, 3, 0) }), "3 motion issues · all still there since the last version");
  assert.equal(motionSince({ skipped: null, issues: 0, counts: counts(2, 0, 0) }), "Clean · 2 fixed since the last version");
  assert.equal(motionSince({ skipped: null, issues: 0, counts: counts(0, 0, 0) }), "Clean, as in the last version");
  assert.equal(motionSince({ skipped: null, issues: 0, counts: null }), "Clean");
  assert.equal(motionSince({ skipped: "no rig", issues: 0, counts: null }), "Not measured: no rig");
  assert.equal(motionSince({ skipped: null, issues: 2, counts: counts(0, 1, 1) }, "Walk"), "Walk: 2 issues · 1 new since the last version");
  assert.equal(motionSince({ skipped: null, issues: 0, counts: null }, "Turn test"), "Turn test: clean");
  assert.equal(motionSince({ skipped: "no keys", issues: 0, counts: null }, "Walk"), "Walk not measured: no keys");
});

test("motionSeries: a line per measured motion across versions, the walk first", () => {
  const s = motionSeries([
    { motion: { test_turn: { label: "Turn in place test", issues: 1, slide_mm: null }, walk: { label: "Walk", issues: 2, slide_mm: 31.2 } } },
    { motion: { walk: { label: "Walk", issues: 1, slide_mm: 14 } } },
    { motion: {} }, {},
  ]);
  assert.deepEqual(s.map((x) => x.key), ["walk:issues", "walk:slide", "test_turn:issues"]);
  assert.deepEqual(s[0].values, [2, 1, null, null]);
  assert.equal(s[0].max, 2);
  assert.deepEqual(s[1].values, [31.2, 14, null, null]);
  assert.equal(s[1].max, 31.2);
  assert.equal(s[1].label, "Walk: worst slide"); assert.equal(s[2].label, "Turn in place test issues");
  assert.deepEqual(s[2].values, [1, null, null, null]);
  assert.equal(s[2].max, 1);
  assert.deepEqual(motionSeries([{}, { motion: {} }]), []);
  assert.equal(motionSeries([{ motion: { walk: { label: "Walk", issues: 0, slide_mm: 2 } } }])[1].max, 10);   // a floor for the scale
});

test("motionSince can name what a fix round is compared with", () => {
  const counts = (fixed: number, still: number, n: number) => ({ fixed, still, new: n });
  assert.equal(motionSince({ skipped: null, issues: 1, counts: counts(2, 1, 0) }, "Walk", "round 1"), "Walk: 1 issue · 2 fixed since round 1");
  assert.equal(motionSince({ skipped: null, issues: 0, counts: counts(0, 0, 0) }, "Walk", "the start"), "Walk: clean, as in the start");
});

test("runMotionSummary says whether a fix-round run made the motion better", () => {
  assert.deepEqual(runMotionSummary([]), { text: "", trend: null });
  assert.deepEqual(runMotionSummary([{ key: "walk", label: "Walk", before: 3, after: 1, round: 2 }]),
    { text: "Motion better: walk 3 → 1 issue", trend: "better" });
  assert.deepEqual(runMotionSummary([{ key: "walk", label: "Walk", before: 1, after: 1, round: 2 },
                                     { key: "test_turn", label: "Turn in place test", before: 0, after: 2, round: 1 }]),
    { text: "Motion worse: walk 1 → 1 issue · turn in place test 0 → 2 issues", trend: "worse" });
  assert.deepEqual(runMotionSummary([{ key: "walk", label: "Walk", before: 2, after: 2, round: 1 }]).trend, "same");
  assert.deepEqual(runMotionSummary([{ key: "test_talk", label: "Talk test", before: null, after: 0, round: 1 }]),
    { text: "Motion: talk test 0 issues (not measured at the start)", trend: null });
});

test("roundsBriefLine puts a fix-round run in one line for What changed", () => {
  const b: RoundsBrief = { rounds: 3, focus: ["motion"], stopped: "verdict", stopped_text: "the reviewer says it reads as human",
    start_score: 3.5, best: { round: 3, score: 6.5, review: 9, state: "pending" }, pending: 3, review: 1, target: "style/base/male",
    motion: [{ key: "walk", label: "Walk", before: 3, after: 1, round: 3 }] };
  assert.deepEqual(roundsBriefLine(b, "waiting_approval"), { worse: false,
    text: "Stopped: the reviewer says it reads as human · 3 rounds · best round 3: focus 6.5 (from 3.5, +3.0) · Motion better: walk 3 → 1 issue · 3 waiting for you" });
  // no round was reviewed: no best, no motion
  const none: RoundsBrief = { ...b, rounds: 0, stopped: "gpu_cap", stopped_text: null, best: null, pending: 0, motion: [] };
  assert.deepEqual(roundsBriefLine(none, "done"), { worse: false, text: "Stopped: gpu cap · no round was made" });
  assert.equal(roundsBriefLine({ ...none, rounds: 2 }, "done").text, "Stopped: gpu cap · 2 rounds · no round was scored");
  // failed after one round that scored below the start, and motion got worse
  const failed: RoundsBrief = { ...b, rounds: 1, best: { round: 1, score: 3, review: 4, state: "pending" }, pending: 1,
    motion: [{ key: "walk", label: "Walk", before: 1, after: 2, round: 1 }] };
  assert.deepEqual(roundsBriefLine(failed, "failed", "the agent crashed"), { worse: true,
    text: "Failed after 1 round: the agent crashed · best round 1: focus 3.0 (from 3.5, −0.5) · Motion worse: walk 1 → 2 issues · 1 waiting for you" });
});

test("the lip sync's voice check reads in one line", () => {
  const shut: MotionIssue = { kind: "mouth_shut_loud", joint: "mouth", frame: 40, frames: [40, 47], value: 0.33, unit: "s",
                              severity: "low", text: "mouth shut on a loud sound, frames 40–47 (0.33 s)" };
  const v: VoiceCheck = { from: "audio", ok: false, issues: [shut], summary: shut.text };
  assert.equal(voiceHeadline(v), "Against its audio: 1 to look at");
  assert.equal(voiceHeadline({ ...v, ok: true, issues: [] }), "Against its audio: the mouth moves with the voice");
  assert.equal(voiceHeadline({ ...v, from: "words", ok: true, issues: [], skipped: "the take has too little range" }),
               "Against the words (no audio): not judged (the take has too little range)");
});

test("a shot's motion issues new and gone read in one line", () => {
  const slap: MotionIssue = { kind: "foot_slap", joint: "R foot", frame: 22, value: 26, unit: "mm", severity: "low", text: "right foot slaps down at frame 22" };
  assert.deepEqual(motionShotSinceLine({ shot: "sh010", order: 0, new: [{ ...slap, character: "Viktor" }], gone: [] }),
                   { main: "sh010", sub: "1 new", worse: true });
  assert.deepEqual(motionShotSinceLine({ shot: "sh020", order: 1, new: [], gone: [{ ...slap, character: "Viktor" }, { ...slap, character: "Mira" }] }),
                   { main: "sh020", sub: "2 gone", worse: false });
  assert.deepEqual(motionShotSinceLine({ shot: "sh030", order: 2, new: [{ ...slap, character: "Viktor", first_check: true }], gone: [] }),
                   { main: "sh030", sub: "1 new · measured for the first time", worse: false });
});
