import { test } from "node:test";
import assert from "node:assert/strict";
import { artifacts, empty, filterRuns, group } from "../src/data.ts";
import type { Run } from "../src/data.ts";

const runs: Run[] = [
  "Inbox",
  "Verifying",
  "Ready for engineer review",
  "Verification failed",
].map((status, i) => ({
  status,
  id: "ticket-" + i,
  created: "",
  ticket: { ...empty, title: "Checkout total", key: "APP-" + i },
  result: {},
}));
test("verification is active until the review gate passes", () => {
  assert.equal(group("Verifying"), "Investigating");
  assert.deepEqual(
    filterRuns(runs, "Ready for review", "").map((r) => r.id),
    ["ticket-2"],
  );
});
test("issue search combines filter with tracker key, case-insensitively", () => {
  assert.deepEqual(filterRuns(runs, "Investigating", " app-1 "), [runs[1]]);
  assert.deepEqual(filterRuns(runs, "Open", "app-1"), []);
});
test("blocked and inconclusive cases remain visible in attention filter", () => {
  for (const s of [
    "Interrupted",
    "Could not reproduce",
    "Blocked",
    "Verification failed",
  ])
    assert.equal(group(s), "Needs attention");
});
test("download links encode each filename while keeping artifact folders", () => {
  assert.equal(
    artifacts("abc", "logs/after build.txt"),
    "/api/runs/abc/artifacts/logs/after%20build.txt",
  );
});
