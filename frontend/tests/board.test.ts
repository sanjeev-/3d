// The review board's per-shot rollups (src/board.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { continuityByShot, continuityLabel, needsYou, type ContinuityIssue } from "../src/board.ts";

const issue = (severity: "warning" | "note", shots: string[], kind: ContinuityIssue["kind"] = "position"): ContinuityIssue =>
  ({ kind, severity, character: "Viktor", shots, message: `${kind} in ${shots.join(", ")}` });

test("continuity counts each issue for every shot it names", () => {
  const by = continuityByShot([issue("warning", ["sh010", "sh020"], "screen_direction"), issue("note", ["sh020"]),
                               issue("note", ["sh020", "sh020"], "prop"), issue("warning", ["sh030"], "dialogue_timing")]);
  assert.deepEqual(Object.keys(by).sort(), ["sh010", "sh020", "sh030"]);
  assert.equal(by.sh010.warnings, 1); assert.equal(by.sh010.notes, 0);
  assert.equal(by.sh020.warnings, 1); assert.equal(by.sh020.notes, 2);   // a shot named twice in one issue counts once
  assert.equal(by.sh020.issues.length, 3);
  assert.deepEqual(continuityByShot([]), {});
});

test("continuity labels", () => {
  assert.equal(continuityLabel({ warnings: 2, notes: 1, issues: [] }), "2 continuity warnings · 1 note");
  assert.equal(continuityLabel({ warnings: 1, notes: 0, issues: [] }), "1 continuity warning");
  assert.equal(continuityLabel({ warnings: 0, notes: 3, issues: [] }), "3 continuity notes");
  assert.equal(continuityLabel({ warnings: 0, notes: 0, issues: [] }), "");
  assert.equal(continuityLabel(undefined), "");
});

test("what a shot needs the filmmaker for", () => {
  const shot = { approved: true, has_file: true, pending: 0, notes_open: 0, status: "ready", signed_off: null };
  assert.deepEqual(needsYou(shot), []);                                                      // nothing waits on you
  assert.deepEqual(needsYou(shot, { warnings: 0, notes: 4, issues: [] }), []);               // notes are reports
  assert.deepEqual(needsYou({ ...shot, pending: 2, notes_open: 1, status: "needs_review" }, { warnings: 1, notes: 0, issues: [] }),
                   ["2 changes to review", "1 open note", "1 continuity warning"]);
  assert.deepEqual(needsYou({ ...shot, pending: 1 }), ["1 change to review"]);
  assert.deepEqual(needsYou({ ...shot, approved: false, has_file: false, status: "no_file" }), ["the shot is proposed, not approved"]);
  assert.deepEqual(needsYou({ ...shot, status: "rendered" }), ["rendered, not signed off"]);
  assert.deepEqual(needsYou({ ...shot, status: "rendered", signed_off: { by: "w", at: "2026-12-28T06:00:00Z" } }), []);
  assert.deepEqual(needsYou({ ...shot, notes_open: 3 }), ["3 open notes"]);
});
