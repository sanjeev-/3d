// A job's estimated Modal spend on the Jobs page (src/cost.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { jobCost, jobMachine } from "../src/cost.ts";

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
