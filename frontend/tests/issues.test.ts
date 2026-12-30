// A fix round's issues against the round before (src/issues.ts). Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { roundIssues } from "../src/issues.ts";

test("roundIssues says what the reviewer fixed, still finds and finds new", () => {
  assert.deepEqual(roundIssues(null, []), { text: "", title: "", worse: false });
  const issues = [{ aspect: "motion", what: "the knee is still bent" }, { aspect: "eyes", what: "eyes don't follow the head" }];
  const c = { status: ["still", "new"] as ("still" | "new")[], fixed: [{ aspect: "feet_contact", what: "left foot slides" }],
              counts: { fixed: 1, still: 1, new: 1 } };
  assert.deepEqual(roundIssues(c, issues), { text: "Issues: 1 fixed · 1 still there · 1 new", worse: true,
    title: "Fixed: left foot slides\nNew: eyes don't follow the head" });
  const clean = { status: [] as ("still" | "new")[], fixed: [{ aspect: "motion", what: "knees" }], counts: { fixed: 1, still: 0, new: 0 } };
  assert.deepEqual(roundIssues(clean, []), { text: "Issues: 1 fixed", title: "Fixed: knees", worse: false });
  assert.equal(roundIssues({ status: [], fixed: [], counts: { fixed: 0, still: 0, new: 0 } }, []).text, "Issues: none either time");
});
