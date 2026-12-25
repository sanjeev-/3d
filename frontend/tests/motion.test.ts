// The motion check's labels and rows (src/motion.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { footRows, jointLabel, jointRows, motionHeadline, type MotionCheck } from "../src/motion.ts";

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
