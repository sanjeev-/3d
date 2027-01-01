// A job's estimated Modal spend on the Jobs page (src/cost.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { jobCost, jobMachine, paceLine, refusingLine } from "../src/cost.ts";

test("a job's cost, short, and what it ran on", () => {
  assert.equal(jobCost({ usd: 0.08, minutes: 6 }), "~$0.08");
  assert.equal(jobCost({ usd: 0.001, minutes: 0.4 }), "<$0.01");
  assert.equal(jobCost({ usd: 0, minutes: 0 }), "—");               // queued: nothing spent yet
  assert.equal(jobCost(undefined), "—");
  assert.equal(jobMachine({ minutes: 6, gpus: 1, cores: 0 }), "6.0 min on 1 GPU (estimate)");
  assert.equal(jobMachine({ minutes: 3, gpus: 8, cores: 4 }), "3.0 min on 8 GPUs (estimate)");
  assert.equal(jobMachine({ minutes: 2.5, gpus: 0, cores: 4 }), "2.5 min on 4 CPU cores (estimate)");
  assert.equal(jobMachine({ minutes: 0.2, gpus: 0, cores: 0.125 }), "0.2 min on a small CPU (estimate)");
  assert.equal(jobMachine({ minutes: 0, gpus: 1, cores: 0 }), "not run yet");
});

test("paceLine says where the month's spend is heading", () => {
  assert.equal(paceLine(undefined, 100), "");
  assert.equal(paceLine({ projected_usd: 84.2, days_gone: 15.5, days: 31, month_end: "2026-12-31", over: false }, 100), "At this pace about $84 by Dec 31");
  assert.equal(paceLine({ projected_usd: 168, days_gone: 10, days: 28, month_end: "2027-02-28", over: true }, 100),
               "At this pace about $168 by Feb 28, over the $100 budget");
  assert.equal(paceLine({ projected_usd: null, days_gone: 0.4, days: 31, month_end: "2027-01-31", over: false }, 100),
               "Too early in the month to say where it's heading (by Jan 31)");
  assert.equal(paceLine({ projected_usd: 34.21, days_gone: 29.3, days: 31, month_end: "2026-12-31", over: true }, 33.5),
               "At this pace about $34.21 by Dec 31, over the $33.50 budget");             // cents when dollars would hide the gap
});

test("refusingLine says Modal is refusing jobs for its spend limit, and since when", () => {
  assert.deepEqual(refusingLine(null), { text: "", detail: "" });
  const r = refusingLine({ since: "2027-01-01T02:10:00", last: "2027-01-01T06:45:00", jobs: 3, error: "could not start: spend limit" });
  assert.equal(r.text, "Modal is refusing jobs: its spend limit is reached");
  assert.equal(r.detail, "Last at Jan 1, 06:45; 3 jobs refused since Jan 1, 02:10. Raise the limit in Modal's settings; this clears once a job starts.");
  assert.match(refusingLine({ since: "2027-01-01T02:10:00", last: "2027-01-01T02:10:00", jobs: 1, error: "" }).detail, /; 1 job refused since/);
});
