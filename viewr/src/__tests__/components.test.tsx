import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import PipelineBoard from "../components/PipelineBoard";
import RemediationWorkspace from "../components/RemediationWorkspace";
import PastRuns, { outcome } from "../components/PastRuns";
import RunHistoryPanel from "../components/RunHistoryPanel";
import ScannerHero from "../components/ScannerHero";
import * as api from "../lib/api";
import { Run } from "../lib/api";

afterEach(() => {
  cleanup();
});

function makeRun(overrides: Partial<Run> = {}): Run {
  return {
    id: "run-12345678",
    repo_url: "https://github.com/sgpushkar/Vulnerability-repo_test",
    base_sha: "abc123456789",
    attempts: 2,
    files: ["server/app.js"],
    demo: false,
    policy: { auto_pr: false, actions: [] },
    state: "awaiting_approval",
    verified: true,
    error: "",
    pr_url: null,
    history: [
      { state: "queued", at: "2026-12-05T10:00:00Z", note: "" },
      { state: "scanning", at: "2026-12-05T10:00:05Z", note: "" },
      { state: "patching", at: "2026-12-05T10:00:10Z", note: "" },
      { state: "reviewing", at: "2026-12-05T10:00:15Z", note: "" },
      { state: "testing", at: "2026-12-05T10:00:20Z", note: "" },
    ],
    scan: {
      status: "ok",
      note: "",
      findings: [
        {
          id: "F1",
          rule: "javascript.express.security.audit.eval",
          severity: "high",
          file: "server/app.js",
          line: 42,
          message: "Avoid eval with user input",
        },
      ],
    },
    patch: {
      status: "ok",
      diff: "--- a/server/app.js\n+++ b/server/app.js\n@@ -42,1 +42,1 @@\n-eval(req.body.code)\n+JSON.parse(req.body.code)\n",
      explanation: "Replaced eval with JSON.parse",
      note: "",
      changes: [
        {
          file: "server/app.js",
          before: "eval(req.body.code)",
          after: "JSON.parse(req.body.code)",
        },
      ],
    },
    patch_history: [
      {
        attempt: 1,
        diff: "--- a/server/app.js\n+++ b/server/app.js\n@@ -42,1 +42,1 @@\n-eval(req.body.code)\n+// attempt 1\n",
        explanation: "Initial draft",
        files: ["server/app.js"],
        review_verdict: "changes_requested",
        review_summary: "Did not parse payload",
      },
      {
        attempt: 2,
        diff: "--- a/server/app.js\n+++ b/server/app.js\n@@ -42,1 +42,1 @@\n-eval(req.body.code)\n+JSON.parse(req.body.code)\n",
        explanation: "Replaced eval with JSON.parse",
        files: ["server/app.js"],
        review_verdict: "approved",
        review_summary: "Minimal fix verified",
        tests_passed: true,
      },
    ],
    review: {
      status: "ok",
      verdict: "approved",
      approved: true,
      issues: [],
      summary: "Minimal fix verified",
    },
    tests: {
      checks: [
        { name: "security rescan", command: "semgrep scan", status: "passed", exit_code: 0, output: "1 resolved" },
        { name: "npm test", command: "npm test --silent", status: "skipped", exit_code: 127, output: "Skipped" },
      ],
    },
    ...overrides,
  };
}

describe("CONDUIT viewr components", () => {
  it("renders PipelineBoard live SSE badge for active run", () => {
    const active = makeRun({ state: "patching", verified: false });
    render(<PipelineBoard run={active} liveMode="sse" />);
    expect(screen.getByText("LIVE SSE")).toBeInTheDocument();
    expect(screen.getByText("Cancel")).toBeInTheDocument();
    expect(screen.getByLabelText("Agents at work, 2D view")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Agent pipeline"));
    expect(screen.getByText("Scanner")).toBeInTheDocument();
    expect(screen.getByText("Tester")).toBeInTheDocument();
  });

  it("says why each finding is left to a person", () => {
    const run = makeRun({ state: "completed", verified: false, files: [] });
    run.scan!.findings = [{ id: "F1", rule: "csurf", severity: "low", file: "app.js", line: 12, message: "No CSRF", manual: "it may need a CSRF package" }];
    render(<RemediationWorkspace run={run} onRunUpdate={vi.fn()} onReset={vi.fn()} />);
    expect(screen.getByText("These Need a Manual Check")).toBeInTheDocument();
    expect(screen.getByText(/it may need a CSRF package/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Before / After" })).toBeInTheDocument(); // no count without a patch
    expect(outcome(run).label).toBe("Check by hand");
    run.scan!.findings.push({ ...run.scan!.findings[0], id: "F2", manual: "" });
    expect(outcome(run).label).toBe("No fix made");
  });

  it("says when an attempt gave no usable edit", () => {
    const run = makeRun();
    run.patch_history![0] = { attempt: 1, diff: "", explanation: "No usable edit: reason", files: [] } as never;
    render(<RemediationWorkspace run={run} onRunUpdate={vi.fn()} onReset={vi.fn()} />);
    fireEvent.click(screen.getByText("Before / After"));
    expect(screen.getByText("Attempt #1 (no usable edit)")).toBeInTheDocument();
  });

  it("switches between multi-attempt diffs and sandbox test checks in RemediationWorkspace", () => {
    const run = makeRun();
    render(
      <RemediationWorkspace
        run={run}
        onRunUpdate={vi.fn()}
        onReset={vi.fn()}
      />
    );

    fireEvent.click(screen.getByText("Before / After"));
    expect(screen.getByText(/Replaced eval with JSON\.parse/)).toBeInTheDocument();
    expect(screen.getByText("Before (Original)")).toBeInTheDocument();
    expect(screen.getByText("After (Coder Edit)")).toBeInTheDocument();

    fireEvent.click(screen.getByText(/Attempt #1/));
    expect(screen.getByText(/Initial draft/)).toBeInTheDocument();

    fireEvent.click(screen.getByText("Sandbox Tests"));
    expect(screen.getByText("security rescan")).toBeInTheDocument();
    expect(screen.getByText("skipped")).toBeInTheDocument();
  });

  it("renders RunHistoryPanel and selects a clicked run", () => {
    const r1 = makeRun({ id: "r1" });
    const r2 = makeRun({ id: "r2", repo_url: "https://github.com/pallets/flask", state: "failed", verified: false });
    const onSelect = vi.fn();

    render(<RunHistoryPanel runs={[r1, r2]} activeRunId="r1" onSelectRun={onSelect} />);
    expect(screen.getByText("Recent Remediation Runs (2)")).toBeInTheDocument();
    fireEvent.click(screen.getByText("pallets/flask"));
    expect(onSelect).toHaveBeenCalledWith(r2);
  });

  it("submits generateRegressionTest option from ScannerHero", () => {
    const onLaunch = vi.fn().mockResolvedValue(undefined);
    render(
      <ScannerHero
        user={{ login: "analyst", csrf: "c", demo: false, has_token: false }}
        onLaunch={onLaunch}
        busy={false}
        onOpenAuth={vi.fn()}
      />
    );

    fireEvent.click(screen.getByText("Options & Credentials"));
    const checkbox = screen.getByLabelText(/Generate Regression Test/i);
    fireEvent.click(checkbox);
    fireEvent.click(screen.getByRole("button", { name: /Launch Remediation/i }));

    expect(onLaunch).toHaveBeenCalledWith(
      "https://github.com/sgpushkar/Vulnerability-repo_test",
      "main",
      false,
      undefined,
      true
    );
  });
});

it("sends only the bundled fixture during the release hold", () => {
  const launch = vi.fn().mockResolvedValue(undefined);
  render(<ScannerHero fixtureOnly user={null} onLaunch={launch} busy={false} onOpenAuth={vi.fn()} />);
  expect(screen.getByRole("button", {name:"Browse"})).toBeDisabled();
  expect(screen.getByRole("checkbox", {name:/Auto-raise/})).toBeDisabled();
  fireEvent.click(screen.getByRole("button", {name:/Launch Remediation/}));
  expect(launch).toHaveBeenCalledWith("https://github.com/conduit-demo/vulnerable-fixture","main",false,undefined,false);
});

it("attaches the sample server only when asked", () => {
  const launch = vi.fn().mockResolvedValue(undefined);
  render(<ScannerHero fixtureOnly user={null} onLaunch={launch} busy={false} onOpenAuth={vi.fn()} />);
  fireEvent.click(screen.getByRole("checkbox", {name:/sample server \(made-up data\)/}));
  fireEvent.click(screen.getByRole("button", {name:/Launch Remediation/}));
  expect(launch.mock.calls[0][5]).toBe("sample-server");
});

it("offers the pull request beside the verdict, but still asks before sending it", () => {
  const approve = vi.spyOn(api, "approve");
  render(<RemediationWorkspace run={makeRun({ artifact_digest: "b".repeat(64) })} onRunUpdate={vi.fn()} onReset={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "Confirm Create Pull Request" })).toBeNull();
  const open = screen.getByRole("button", { name: "Create pull request" });
  fireEvent.click(open);
  const confirm = screen.getByRole("button", { name: "Confirm Create Pull Request" });
  expect(confirm).toBeDisabled();
  expect(confirm.compareDocumentPosition(screen.getByText("Before / After")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  fireEvent.click(open);
  expect(screen.queryByRole("button", { name: "Confirm Create Pull Request" })).toBeNull();
  expect(approve).not.toHaveBeenCalled();
});

it("shows the server choice in the form and keeps it when the repository changes", async () => {
  const server = { target_id: "lab", label: "lab", repo_url: null, mode: "read_only", status: "active", last_heartbeat_at: null };
  vi.spyOn(api, "listTargets").mockResolvedValue([server] as unknown as Awaited<ReturnType<typeof api.listTargets>>);
  const launch = vi.fn().mockResolvedValue(undefined);
  render(<ScannerHero user={{ login: "a", user_id: "1", demo: false, has_token: true, csrf: "c" } as api.Me}
    onLaunch={launch} busy={false} onOpenAuth={vi.fn()} />);
  await screen.findByRole("option", { name: "lab" });
  fireEvent.change(screen.getByLabelText("Server to check"), { target: { value: "lab" } });
  fireEvent.change(screen.getByLabelText("Repository URL"), { target: { value: "https://github.com/a/b" } });
  fireEvent.click(screen.getByRole("button", { name: /Launch Remediation/ }));
  expect(launch.mock.calls[0][0]).toBe("https://github.com/a/b");
  expect(launch.mock.calls[0][5]).toBe("lab");
});

it("says if the scanned repository is what the server has installed", () => {
  const show = (deployment?: NonNullable<Run["infrastructure"]>["deployment"]) => {
    cleanup();
    render(<RemediationWorkspace run={makeRun({ target_id: "lab", infrastructure: { deployment } })} onRunUpdate={vi.fn()} onReset={vi.fn()} />);
  };
  show({ status: "same", repo: "a/b", commit: "abc1234" });
  expect(screen.getByRole("status")).toHaveTextContent("Installed on lab");
  show({ status: "other_version", repo: "a/b", commit: "fff1234567" });
  expect(screen.getByRole("status")).toHaveTextContent("commit fff1234 and you scanned abc1234");
  show({ status: "other_repo", repo: "x/other", commit: "f" });
  expect(screen.getByRole("status")).toHaveTextContent("It has x/other");
  show({ status: "unknown" });
  expect(screen.getByRole("status")).toHaveTextContent("Can't tell");
  show(undefined);
  expect(screen.queryByRole("status")).toBeNull();
});

it("warns before the scan when the server has another app", async () => {
  const server = { target_id: "lab", label: "lab", repo_url: null, mode: "read_only", status: "active", last_heartbeat_at: null, installed: "Me/Shop" };
  vi.spyOn(api, "listTargets").mockResolvedValue([server] as unknown as Awaited<ReturnType<typeof api.listTargets>>);
  render(<ScannerHero user={{ login: "a", user_id: "1", demo: false, has_token: true, csrf: "c" } as api.Me}
    onLaunch={vi.fn()} busy={false} onOpenAuth={vi.fn()} />);
  await screen.findByRole("option", { name: "lab" });
  fireEvent.change(screen.getByLabelText("Server to check"), { target: { value: "lab" } });
  expect(screen.getByText(/lab has Me\/Shop installed, not the repository above/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Repository URL"), { target: { value: "https://github.com/me/shop.git" } });
  expect(screen.getByText("This repository is installed on lab.")).toBeInTheDocument();
});

it("lists all past work with honest totals, failures included", () => {
  const onSelect = vi.fn();
  const failed = makeRun({ id: "f", repo_url: "https://github.com/a/broken", state: "failed", verified: false, error: "Tests failed" });
  const clean = makeRun({ id: "c", repo_url: "https://github.com/a/clean", state: "completed", verified: false, scan: { status: "ok", note: "", findings: [] } });
  const one = makeRun();
  render(<PastRuns runs={[one, failed, clean]} onSelectRun={onSelect} />);
  const found = 2 * one.scan!.findings.length;
  expect(screen.getByText(new RegExp(`^3 scans, ${found} problems? found, 1 verified fix, 0 pull requests, 1 failed scan$`))).toBeInTheDocument();
  expect(screen.getByText("Verified")).toBeInTheDocument();
  expect(screen.getByText("No problems")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /a\/broken Tests failed Failed/ }));
  expect(onSelect).toHaveBeenCalledWith(failed);
});

it("never calls a partial fix verified", () => {
  render(<RemediationWorkspace run={makeRun({ state: "awaiting_approval", verified: false, partial: true })}
    onRunUpdate={vi.fn()} onReset={vi.fn()} />);
  expect(screen.getByText("Partially Fixed, Not Verified")).toBeInTheDocument();
  expect(screen.queryByText(/Applied & Verified/)).toBeNull();
});
