import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import AgentWork, { agentWork } from "../components/AgentWork";
import { pipelineSnapshot } from "../components/PipelineBoard";
import { screenLines, stepOf } from "../console/agentScreens";
import { Run } from "../lib/api";

afterEach(cleanup);

const finding = { file: "users.py", line: 6, severity: "high", message: "SQL built from input", rule_id: "sql" };
const history = (...states: string[]) => states.map((state, i) => ({ state, at: new Date(1e12 + i * 5000).toISOString(), note: "" }));
const run = (over: object) => ({
  id: "r", repo_url: "https://github.com/a/b", base_sha: "", state: "queued", attempts: 0, max_attempts: 6, files: [],
  history: [], patch_history: [], inventory: { status: "completed", languages: ["Python"] }, ...over,
}) as unknown as Run;
const scan = { status: "ok", findings: [finding] };
const first = { attempt: 1, diff: "-bad\n+first try", files: ["users.py"], review_verdict: "approved", review_summary: "Fine", tests_passed: false };
const step = (r: Run, key: string) => agentWork(r).find(s => s.key === key);

describe("agents at work", () => {
  it("shows one working agent and what it is working on", () => {
    render(<AgentWork steps={agentWork(run({ state: "patching", attempts: 1, scan, history: history("cloning", "scanning", "patching") }))} />);
    const coder = screen.getByTestId("work-coder-1");
    expect(coder).toHaveAttribute("aria-current", "step");
    expect(within(coder).getByText("SQL built from input")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Coder: Writing a fix for 1 problem");
    expect(screen.getByTestId("work-reviewer-next")).toHaveClass("waiting");
  });

  it("starts with the Repo Analyzer, before anything is known", () => {
    const steps = agentWork(run({ state: "cloning", inventory: { status: "pending" }, history: history("cloning") }));
    expect(steps.filter(s => s.status === "running").map(s => s.agent)).toEqual(["Repo Analyzer"]);
  });

  it("shows the Inspector and then the Infra Analyzer at work", () => {
    const base = { state: "scanning", target_id: "lab", scan, history: history("cloning", "scanning") };
    const working = (r: Run) => agentWork(r).filter(s => s.status === "running").map(s => s.agent);
    const board = (r: Run) => Object.entries(pipelineSnapshot(r).agents).filter(([, a]) => a.status === "running").map(([id]) => id);
    const coverage = [{ status: "completed" }];
    const inspector = run(base), infra = run({ ...base, infrastructure: { coverage } });
    const finished = run({ ...base, infrastructure: { coverage, findings: [] } });
    expect([inspector, infra, finished].map(working)).toEqual([["Inspector"], ["Infra Analyzer"], []]);
    expect([inspector, infra, finished].map(board)).toEqual([["inspector"], ["infra_analyzer"], []]);
  });

  it("does not pass off the last attempt's review and tests as the new attempt's", () => {
    const retry = run({ state: "reviewing", attempts: 2, scan, files: ["users.py"], patch: { status: "ok", diff: "+second try" },
      review: { status: "ok", verdict: "approved" }, patch_history: [first],
      tests: { checks: [{ name: "rescan", status: "failed", output: "" }], remaining_findings: [finding] },
      history: history("cloning", "scanning", "patching", "reviewing", "testing", "patching", "reviewing") });
    expect(step(retry, "tester-1")).toMatchObject({ status: "problem", title: "0 of 1 checks passed, 1 problem left, so it goes back to the Coder" });
    expect(step(retry, "reviewer-2")?.status).toBe("running");
    expect(step(retry, "tester-2")).toBeUndefined();
  });

  it("tells a new attempt what went wrong", () => {
    const retry = run({ state: "patching", attempts: 2, scan, patch_history: [first],
      tests: { checks: [], remaining_findings: [finding] }, history: history("cloning", "scanning", "patching", "reviewing", "testing", "patching") });
    expect(step(retry, "coder-2")?.evidence).toMatchObject({ label: "Problems still there" });
  });

  it("puts each agent's own work on its 3D screen", () => {
    const steps = agentWork(run({ state: "patching", attempts: 2, scan, patch_history: [first],
      history: history("cloning", "scanning", "patching", "reviewing", "testing", "patching") }));
    expect(stepOf(steps, "coder")?.key).toBe("coder-2");
    expect(stepOf(steps, "reviewer")?.key).toBe("reviewer-1"); // its last result stays up while it waits
    expect(screenLines(steps.find(s => s.key === "coder-1")).map(l => [l.text, l.tone])).toEqual([["-bad", "bad"], ["+first try", "good"]]);
    expect(screenLines(stepOf(steps, "scanner"))[0]).toMatchObject({ text: "high  users.py:6", tone: "bad" });
  });

  it("leaves nothing running or waiting once the run is over", () => {
    for (const state of ["failed", "cancelled", "awaiting_approval", "completed"]) {
      const steps = agentWork(run({ state, attempts: 1, scan, history: history("cloning", "scanning", "patching", state) }));
      expect(steps.filter(s => s.status === "running" || s.status === "waiting")).toEqual([]);
      expect(steps[steps.length - 1].agent).toBe("Result");
    }
  });

  it("never calls a partly scanned repository clean", () => {
    const note = "1 file(s) were not scanned: app.js";
    const steps = agentWork(run({ state: "completed", scan: { status: "ok", findings: [], note } }));
    expect(steps.find(s => s.key === "scanner")!.title).toBe(`Found no problems in what it read. ${note}`);
  });
});
