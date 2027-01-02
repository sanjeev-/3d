// The review board's per-shot rollups (src/board.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { motionKindsTag, boardCharacters, continuityByShot, continuityLabel, continuitySinceLine, dialogueTag, forCharacter, inShot, needsYou,
         newContinuityLabel, type ContinuityIssue } from "../src/board.ts";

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

test("a shot's dialogue: lines recorded, and lines still to record once it has a file", () => {
  assert.deepEqual(dialogueTag(null), { text: "", done: false });
  assert.deepEqual(dialogueTag({ lines: 3, recorded: 2 }), { text: "2 of 3 lines recorded", done: false });
  assert.deepEqual(dialogueTag({ lines: 3, recorded: 3 }), { text: "all 3 lines recorded", done: true });
  assert.deepEqual(dialogueTag({ lines: 1, recorded: 1 }), { text: "1 line recorded", done: true });
  assert.deepEqual(dialogueTag({ lines: 1, recorded: 0 }), { text: "0 of 1 line recorded", done: false });
  const shot = { approved: true, has_file: true, pending: 0, notes_open: 0, status: "ready", signed_off: null };
  assert.deepEqual(needsYou({ ...shot, dialogue: { lines: 3, recorded: 1 } }), ["2 lines to record"]);
  assert.deepEqual(needsYou({ ...shot, dialogue: { lines: 3, recorded: 3 } }), []);
  assert.deepEqual(needsYou({ ...shot, has_file: false, dialogue: { lines: 3, recorded: 0 } }), []);   // no file yet: nothing to record into
});

test("a shot's lip sync: how many recorded lines are lip synced, and the ones still to do", () => {
  assert.deepEqual(dialogueTag({ lines: 3, recorded: 2, lip_synced: 1, to_lip_sync: 1 }), { text: "2 of 3 lines recorded · 1 lip synced", done: false });
  assert.deepEqual(dialogueTag({ lines: 3, recorded: 3, lip_synced: 3, to_lip_sync: 0 }), { text: "all 3 lines recorded · all lip synced", done: true });
  assert.deepEqual(dialogueTag({ lines: 3, recorded: 3, lip_synced: 2, to_lip_sync: 0 }), { text: "all 3 lines recorded · 2 lip synced", done: false });
  assert.deepEqual(dialogueTag({ lines: 1, recorded: 1, lip_synced: 1, to_lip_sync: 0 }), { text: "1 line recorded · lip synced", done: true });
  assert.deepEqual(dialogueTag({ lines: 2, recorded: 0, lip_synced: 0, to_lip_sync: 0 }), { text: "0 of 2 lines recorded", done: false });
  const shot = { approved: true, has_file: true, pending: 0, notes_open: 0, status: "ready", signed_off: null };
  assert.deepEqual(needsYou({ ...shot, dialogue: { lines: 3, recorded: 3, lip_synced: 1, to_lip_sync: 2 } }), ["2 lines to lip sync"]);
  // waiting for approval or being applied: not to do (a pending change counts as a change to review)
  assert.deepEqual(needsYou({ ...shot, dialogue: { lines: 3, recorded: 3, lip_synced: 1, to_lip_sync: 0 } }), []);
  const one = forCharacter({ dialogue: { lines: 3, recorded: 3, lip_synced: 1, to_lip_sync: 2, by_character: { Viktor: { lines: 1, recorded: 1, lip_synced: 0, to_lip_sync: 1 } } } }, undefined, "viktor");
  assert.deepEqual(one.dialogue, { lines: 1, recorded: 1, lip_synced: 0, to_lip_sync: 1 });
});

test("the Board for one character: their shots, their lines and the continuity issues that name them", () => {
  const sh010 = { characters: ["Viktor", "Mira"], dialogue: { lines: 3, recorded: 2, by_character: { Viktor: { lines: 2, recorded: 1 }, Mira: { lines: 1, recorded: 1 } } } };
  const sh020 = { characters: ["Mira"], dialogue: null };
  const sh030 = { characters: [], dialogue: { lines: 1, recorded: 0, by_character: { viktor: { lines: 1, recorded: 0 } } } };   // heard off screen
  assert.equal(inShot(sh010, "viktor"), true);
  assert.equal(inShot(sh020, "Viktor"), false);
  assert.equal(inShot(sh030, "Viktor"), true);
  assert.deepEqual(boardCharacters([sh010, sh020, sh030]), ["Mira", "Viktor"]);
  const issues: ContinuityIssue[] = [
    { kind: "wardrobe", severity: "warning", character: "Viktor", shots: ["sh010"], message: "Viktor's coat changes" },
    { kind: "prop", severity: "note", character: null, shots: ["sh010"], message: "the cup moves" },
    { kind: "position", severity: "note", character: "Mira", shots: ["sh010"], message: "Mira's mark moves" }];
  const c = continuityByShot(issues)["sh010"];
  const v = forCharacter(sh010, c, "Viktor");
  assert.deepEqual(v.dialogue, { lines: 2, recorded: 1 });
  assert.deepEqual([v.continuity!.warnings, v.continuity!.notes, v.continuity!.issues.map((i) => i.message)], [1, 0, ["Viktor's coat changes"]]);
  assert.deepEqual(forCharacter(sh020, undefined, "Mira"), { dialogue: null, continuity: undefined });   // in the shot, no lines
});

test("What changed: a scene's continuity issues new and gone in a line", () => {
  const i = (kind: ContinuityIssue["kind"], severity: ContinuityIssue["severity"], first_check = false) =>
    ({ kind, severity, character: null, shots: ["sh010"], message: "", first_check });
  assert.deepEqual(continuitySinceLine({ id: "s", order: 0, heading: "INT. LOUNGE - NIGHT", new: [i("wardrobe", "warning"), i("prop", "note")], gone: [i("time_of_day", "warning")] }),
    { main: "1. INT. LOUNGE - NIGHT", sub: "2 new (1 warning) · 1 gone", worse: true });
  assert.deepEqual(continuitySinceLine({ id: "s", order: 2, heading: "", new: [], gone: [i("prop", "note")] }),
    { main: "3. Untitled scene", sub: "1 gone", worse: false });
  assert.equal(continuitySinceLine({ id: "s", order: 0, heading: "X", new: [i("prop", "note", true)], gone: [] }).sub,
    "1 new · 1 in shots checked for the first time");
});

test("continuity warnings new since yesterday: counted per shot, labelled, and first in Needs you", () => {
  const fresh = { ...issue("warning", ["sh010", "sh020"], "wardrobe"), new: true };
  const by = continuityByShot([fresh, issue("warning", ["sh020"], "time_of_day"), { ...issue("note", ["sh020"]), new: true }]);
  assert.equal(by.sh010.fresh, 1); assert.equal(by.sh020.fresh, 1); assert.equal(by.sh020.warnings, 2);   // a new note isn't a warning
  assert.deepEqual(newContinuityLabel(by.sh010), { text: "1 new continuity warning", title: "New since yesterday:\nwardrobe in sh010, sh020" });
  assert.equal(newContinuityLabel({ warnings: 3, notes: 0, fresh: 2, issues: [] }).text, "2 new continuity warnings");
  assert.deepEqual(newContinuityLabel({ warnings: 2, notes: 0, issues: [] }), { text: "", title: "" });
  const shot = { approved: true, has_file: true, pending: 1, notes_open: 0, status: "needs_review", signed_off: null };
  assert.deepEqual(needsYou(shot, by.sh020), ["1 new continuity warning", "1 change to review", "1 older continuity warning"]);
  assert.deepEqual(needsYou(shot, by.sh010), ["1 new continuity warning", "1 change to review"]);
  assert.deepEqual(needsYou(shot, { warnings: 2, notes: 0, fresh: 0, issues: [] }), ["1 change to review", "2 continuity warnings"]);
  assert.equal(forCharacter({}, by.sh020, "Viktor").continuity!.fresh, 1);
});

test("lip syncs off the voice show on the card and in Needs you", () => {
  const d = { lines: 2, recorded: 2, lip_synced: 2, to_lip_sync: 0, off_voice: 1 };
  assert.deepEqual(dialogueTag(d), { text: "all 2 lines recorded · all lip synced · 1 off the voice", done: false });
  assert.deepEqual(dialogueTag({ ...d, off_voice: 0 }), { text: "all 2 lines recorded · all lip synced", done: true });
  const shot = { approved: true, has_file: true, pending: 0, notes_open: 0, status: "ready", signed_off: null };
  assert.deepEqual(needsYou({ ...shot, dialogue: d }), ["1 lip sync off the voice"]);
  assert.deepEqual(needsYou({ ...shot, dialogue: { ...d, off_voice: 2 } }), ["2 lip syncs off the voice"]);
  assert.deepEqual(needsYou({ ...shot, has_file: false, approved: true, dialogue: d }), []);
});

test("a shot's motion issues read by kind on its card", () => {
  assert.deepEqual(motionKindsTag(3, null), { text: "3 motion issues", all: "3 motion issues" });
  assert.deepEqual(motionKindsTag(0, {}), { text: "", all: "" });
  assert.deepEqual(motionKindsTag(3, { foot_slap: 2, mouth_shut_loud: 1 }),
                   { text: "2 foot slaps · 1 mouth shut on a loud sound", all: "2 foot slaps, 1 mouth shut on a loud sound" });
  const many = motionKindsTag(7, { foot_slap: 2, toe_drag: 1, joint_pop: 1, stiff_joint: 3 });
  assert.equal(many.text, "3 stiff joints · 2 foot slaps · 1 joint pop · + 1 more");
  assert.equal(many.all, "3 stiff joints, 2 foot slaps, 1 joint pop, 1 toe drag");
  assert.deepEqual(motionKindsTag(5, { foot_slap: 2 }), { text: "2 foot slaps · + 3 more", all: "2 foot slaps, 3 others" });   // older sheets
});
