// The body plan's stick figure and tuning (src/scene/stick.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { fit, groundMarks, planted, project, tuningBody, tuningLabel, DEFAULT_TUNING, type PlanPreview } from "../src/scene/stick.ts";

const pv: PlanPreview = {
  points: { hips: [[0, 0, 1], [0, -0.5, 1]], head: [[0, 0, 1.7], [0, -0.5, 1.7]], "L ankle": [[0.1, 0.2, 0.08], [0.1, 0.2, 0.08]] },
  bones: [["head", "hips"], ["hips", "L ankle"]], contacts: { L: [[0, 1]], R: [] },
};

test("side view: forward (-Y) to the right, Z up; from the front, their left (+X) on your right", () => {
  assert.deepEqual(project([0.1, -0.5, 1], "side"), [0.5, 1]);
  assert.deepEqual(project([0.1, -0.5, 1], "front"), [0.1, 1]);
});

test("the fit covers the whole clip and follows the hips", () => {
  const f = fit(pv, "side");
  assert.equal(f.ground, 0);
  assert.ok(Math.abs(f.top - 1.7) < 1e-9 && Math.abs(f.height - 1.7) < 1e-9);
  assert.equal(f.centre(1), 0.5);
  assert.ok(Math.abs(f.halfWidth - 0.7) < 1e-9);                   // the ankle, 0.2 behind, while the hips are 0.5 ahead
});

test("planted feet and ground marks", () => {
  assert.equal(planted(pv, "L", 1), true);
  assert.equal(planted(pv, "R", 0), false);
  assert.deepEqual(groundMarks(0.5, 0.3), [0.25, 0.5, 0.75]);
});

test("only what differs from the defaults is sent, and labelled", () => {
  assert.deepEqual(tuningBody(DEFAULT_TUNING), {});
  assert.deepEqual(tuningBody({ trim: [10, 100], smoothing: 0.5, foot_lock: false }), { trim: [10, 100], smoothing: 0.5, foot_lock: false });
  assert.equal(tuningLabel(DEFAULT_TUNING), "default settings");
  const handsFree = { ...DEFAULT_TUNING, hands_off_body: false };
  assert.deepEqual(tuningBody(handsFree), { hands_off_body: false });
  assert.equal(tuningLabel(handsFree), "hands not kept off the body");
  const toesFree = { ...DEFAULT_TUNING, toes_clear: false };
  assert.deepEqual(tuningBody(toesFree), { toes_clear: false });
  assert.equal(tuningLabel(toesFree), "toes not kept off the floor");
  assert.equal(tuningLabel({ trim: [10, 100], smoothing: 2, foot_lock: true }), "captured frames 10–100 · smoothing ×2");
});
