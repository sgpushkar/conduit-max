import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import PipelineStatus from "../console/PipelineStatus";
import { pipelineSnapshot, retryLoops } from "../components/PipelineBoard";
import { Run } from "../lib/api";

const run = (over: Partial<Run>) => ({
  id: "r", repo_url: "https://github.com/a/b", base_sha: "", state: "cloning", attempts: 0, files: [],
  history: [], inventory: { status: "pending" }, ...over,
}) as unknown as Run;
const status = (over: Partial<Run>) => {
  const { agents } = pipelineSnapshot(run(over));
  return [agents.repo_analyzer.status, agents.scanner.status];
};

afterEach(cleanup);

describe("pipeline board", () => {
  it("runs the early agents one after the other, never showing unavailable", () => {
    expect(status({ state: "cloning" })).toEqual(["running", "unvisited"]);
    expect(status({ state: "scanning" })).toEqual(["running", "queued"]);
    expect(status({ state: "scanning", inventory: { status: "completed" } })).toEqual(["completed", "running"]);
  });

  it("does not show the Coder as failed when there was nothing it could fix", () => {
    const coder = (state: Run["state"]) => pipelineSnapshot(run({ state, patch: { status: "failed" } as Run["patch"] })).agents.coder.status;
    expect([coder("completed"), coder("failed")]).toEqual(["skipped", "failed"]);
  });

  it("draws the loop back to the Coder", () => {
    const retried = run({ state: "patching", attempts: 3, patch_history: [
      { attempt: 1, review_verdict: "approved", tests_passed: false },
      { attempt: 2, review_verdict: "changes_requested" },
    ] as Run["patch_history"] });
    expect(retryLoops(retried).map(r => r.from)).toEqual(["tester", "reviewer"]);
    render(<PipelineStatus stream={pipelineSnapshot(retried)} retries={retryLoops(retried)} maxAttempts={6} running />);
    expect(screen.getByTestId("retry-loop-reviewer")).toBeTruthy();
    expect(screen.getByTestId("retry-summary").textContent).toContain("attempt 3 of 6");
  });
});
