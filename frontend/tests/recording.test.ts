// The recording sheet (src/recording.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { dialogueLine, dialogueSinceLine, lipSyncAllText, lipSyncLine, recordingSheet, toLipSync, voiceLine, lipVoiceLine, lipSyncAgainText, type SheetLine } from "../src/recording.ts";

const line = (o: Partial<SheetLine>): SheetLine => ({ scene_number: 1, heading: "INT. LOUNGE - NIGHT", element: 0, cue: "VIKTOR",
  extension: "", parenthetical: "", text: "", before: null, shot: null, takes: [], ...o });

const lines = [
  line({ element: 4, parenthetical: "(quietly)", text: "Leave it on the table.", shot: { slug: "sh010", seconds: 2, timed: false } }),
  line({ element: 8, text: "The red one.", before: { cue: "MIRA", text: "Which one?" }, shot: { slug: "sc01_sh020", seconds: 3, timed: true }, takes: [{ heard: 0.9 }] }),
  line({ element: 9, text: "Please.", shot: { slug: "sc01_sh020", seconds: 3, timed: true } }),
  line({ scene_number: 2, heading: "EXT. STREET - DAY", element: 1, extension: "VO", text: "I knew." }),
];

test("the sheet lists the lines without a take, by scene and shot, with the line each answers", () => {
  assert.equal(recordingSheet("Viktor", lines, { project: "The Stranger" }), [
    "Viktor · recording sheet · The Stranger",
    "3 lines without a recorded take (of 4)",
    "",
    "SCENE 1 · INT. LOUNGE - NIGHT",
    "",
    "  sh010 · about 2.0 s",
    "",
    "    VIKTOR (quietly)",
    "    Leave it on the table.",
    "",
    "  sc01_sh020 · 3.0 s",
    "",
    "    VIKTOR",
    "    Please.",
    "",
    "SCENE 2 · EXT. STREET - DAY",
    "",
    "  (not in a shot yet)",
    "",
    "    VIKTOR (VO)",
    "    I knew.",
    ""].join("\n"));
});

test("all lines, the recorded ones marked; nothing left to record", () => {
  const all = recordingSheet("Viktor", lines, { all: true });
  assert.ok(all.startsWith("Viktor · recording sheet\n4 lines, 1 already recorded\n"));
  assert.ok(all.includes("      MIRA: Which one?\n    VIKTOR  [recorded]\n    The red one.\n"));
  assert.ok(recordingSheet("Viktor", [lines[1]]).includes("Every line has a recorded take."));
});

test("the Characters list says each character's voice and lines recorded in a line", () => {
  assert.equal(voiceLine(null, { ready: false, missing: ["a voice"] }), "No voice yet");
  assert.equal(voiceLine({ kind: "converted" }, { ready: false, missing: ["a provider", "a recording"] }),
               "Recorded and converted voice · needs a provider, a recording");
  assert.equal(voiceLine({ kind: "synthetic" }, { ready: true, missing: [] }), "Synthetic voice · ready");
  assert.deepEqual(dialogueLine({ lines: 30, recorded: 12, takes: 14, takes_off: 2, takes_near: 1 }),
                   { text: "12 of 30 lines recorded · 2 takes don't fit · 1 close to a cut", off: true });
  assert.deepEqual(dialogueLine({ lines: 1, recorded: 0, takes: 1, takes_off: 1, takes_near: 0 }),
                   { text: "0 of 1 line recorded · 1 take doesn't fit", off: true });
  assert.deepEqual(dialogueLine({ lines: 0, recorded: 0, takes: 0, takes_off: 0, takes_near: 0 }), { text: "No lines in the script", off: false });
});

test("a scene's recording sheet names each line's speaker and doesn't repeat a line it answers", () => {
  const l = (o: Partial<SheetLine>): SheetLine => ({ scene_number: 1, heading: "INT. LOUNGE - NIGHT", element: 0, cue: "", extension: "",
    parenthetical: "", text: "", before: null, shot: { slug: "sh010", seconds: 2, timed: true }, takes: [], ...o });
  const lines = [l({ element: 4, character: { name: "Viktor" }, text: "Leave it on the table." }),
                 l({ element: 6, character: { name: "Mira" }, text: "Which one?", before: { cue: "VIKTOR", text: "Leave it on the table." } }),
                 l({ element: 9, character: { name: "Viktor" }, text: "The red one.", before: { cue: "MIRA", text: "Which one?" }, takes: [{ heard: 0.9 }] }),
                 l({ element: 10, character: { name: "Viktor" }, text: "Please.", before: { cue: "MIRA", text: "Which one?" } })];
  assert.deepEqual(recordingSheet("Scene 1 · INT. LOUNGE - NIGHT", lines).split("\n"), [
    "Scene 1 · INT. LOUNGE - NIGHT · recording sheet", "3 lines without a recorded take (of 4)", "",
    "SCENE 1 · INT. LOUNGE - NIGHT", "", "  sh010 · 2.0 s", "",
    "    VIKTOR", "    Leave it on the table.", "",
    "    MIRA", "    Which one?", "",
    "    VIKTOR", "    Please.", ""]);           // the line it answers was just printed above it: not repeated
});

test("What changed says each character's takes and how many more lines are recorded", () => {
  const v = { character: { slug: "viktor", name: "Viktor" }, takes: 3, shots: ["sh010", "sc01_sh020"], at: "",
              recorded_before: 7, recorded: 12, lines: 30 };
  assert.deepEqual(dialogueSinceLine(v), { main: "Viktor: 3 takes in sh010, sc01_sh020", sub: "5 more lines recorded (12 of 30)",
                                           to: "../characters/viktor#dialogue" });
  assert.equal(dialogueSinceLine({ ...v, takes: 1, shots: ["sh010"], recorded_before: 11 }).main, "Viktor: 1 take in sh010");
  assert.equal(dialogueSinceLine({ ...v, recorded_before: 11 }).sub, "1 more line recorded (12 of 30)");
  assert.equal(dialogueSinceLine({ ...v, recorded_before: 12 }).sub, "no new lines recorded (12 of 30)");   // a retake
  assert.equal(dialogueSinceLine({ ...v, shots: ["a", "b", "c", "d", "e"] }).main, "Viktor: 3 takes in a, b, c and 2 more");
  assert.equal(dialogueSinceLine({ ...v, recorded: null, lines: null }).sub, "the script isn't imported, so no lines to count");
  const ghost = dialogueSinceLine({ ...v, character: { slug: null, name: "Ghost" }, recorded: null, lines: null, recorded_before: null });
  assert.deepEqual([ghost.sub, ghost.to], ["not a character in this project", "../scenes/sh010"]);
});

test("each take's lip sync in a line, and the list counts the takes still to lip sync", () => {
  assert.deepEqual(lipSyncLine({ state: "approved", start_frame: 1010 }), { text: "Lip synced at frame 1010", todo: false });
  assert.deepEqual(lipSyncLine({ state: "pending", start_frame: 1010 }), { text: "Lip sync at frame 1010, waiting for you", todo: false });
  assert.deepEqual(lipSyncLine({ state: "applying", start_frame: 1010 }), { text: "Lip syncing…", todo: false });
  assert.deepEqual(lipSyncLine({ state: "rejected", start_frame: 1010 }), { text: "Lip sync at frame 1010 rejected", todo: true });
  assert.equal(lipSyncLine({ state: "conflict", start_frame: 1 }).todo, true);
  assert.deepEqual(lipSyncLine({ state: "none", start_frame: null }), { text: "No lip sync yet", todo: true });
  assert.equal(lipSyncLine({ state: "none", start_frame: null }, false).text, "No lip sync yet: it needs its transcript first");
  assert.equal(dialogueLine({ lines: 30, recorded: 12, takes: 14, takes_off: 0, takes_near: 0, no_lip_sync: 3 }).text,
               "12 of 30 lines recorded · 3 not lip synced");
});

test("lip sync every take that has none: which takes, and what it says before it starts them", () => {
  const t = (state: "none" | "approved" | "rejected" | "pending", transcribed = true) => ({ transcribed, lip_sync: { state, start_frame: null } });
  assert.equal(toLipSync([t("none"), t("approved"), t("rejected"), t("pending"), t("none", false)]).length, 2);
  assert.equal(lipSyncAllText(3, 0.012),
    "Lip sync 3 takes at their start frames? On Modal, about $0.04 in all ($0.01 each, from recent lip syncs). Each comes back as a change to its shot for you to approve; nothing is applied until you do.");
  assert.equal(lipSyncAllText(1, null),
    "Lip sync 1 take at its start frame? On Modal (CPU), a few cents each. Each comes back as a change to its shot for you to approve; nothing is applied until you do.");
});

test("a take's lip sync against its voice reads in one line", () => {
  assert.equal(lipVoiceLine(undefined), null);
  assert.deepEqual(lipVoiceLine({ ok: true, from: "audio", issues: 0, first: "" }), { text: "In sync with the voice", off: false });
  assert.deepEqual(lipVoiceLine({ ok: false, from: "audio", issues: 3, first: "mouth shut on a loud sound, frames 1030–1040 (0.46 s)" }),
                   { text: "Mouth shut on a loud sound, frames 1030–1040 (0.46 s) and 2 more", off: true });
  assert.equal(lipVoiceLine({ ok: true, from: "words", issues: 0, first: "" })!.text, "In sync with the voice (against the words; no audio)");
  assert.equal(lipVoiceLine({ ok: true, from: "audio", issues: 0, first: "", skipped: "too little range" }), null);
});

test("Lip sync again says what it starts and what it costs", () => {
  assert.equal(lipSyncAgainText("take_1.wav", "sh010", 0.012),
    "Lip sync take_1.wav in sh010 again, at its start frame? The new one follows the take's audio where the words alone didn't. On Modal, about $0.01 (from recent lip syncs)."
    + " It comes back as a change to the shot for you to approve; the current one stays until you do.");
  assert.match(lipSyncAgainText("a.wav", "sh020", null), /On Modal \(CPU\), a few cents\./);
});
