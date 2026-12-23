import React from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import {
  Check,
  CONTRACT_SCHEMA_VERSION,
  Coverage,
  Finding,
  Observation,
  PipelineEvent,
  Proposal,
  RepoContext,
  ReportBundle,
  Review,
} from "../../console/contracts";
import { SessionStateManager } from "../../console/session";
import {
  buildApprovalIntent,
  checkCandidateEligibility,
} from "../../console/intent";
import {
  applyPipelineEvent,
  createInitialStreamState,
  reconcileFromSnapshot,
  requestCancellation,
} from "../../console/events";
import TargetSelector, {
  buildRunLaunchPayload,
  DeploymentTarget,
} from "../../console/TargetSelector";
import EvidencePanel, { PatchAttempt } from "../../console/EvidencePanel";
import InspectionFeed, { DisconnectGap } from "../../console/InspectionFeed";
import VerificationTable from "../../console/VerificationTable";
import {
  computeReportCounts,
  ReportAuthContext,
  serializeReportJson,
  serializeReportMarkdown,
} from "../../console/reports";
import ReportsDrawer from "../../console/ReportsDrawer";
import SceneAdapter, { mapStreamToSceneNodes } from "../../console/SceneAdapter";
import {
  calculateEvaluationMetrics,
  EvaluationDataset,
} from "../../console/metrics";
import EvaluationDashboard from "../../console/EvaluationDashboard";
import s01Fixture from "../../fixtures/s01_targets.json";
import u05Fixture from "../../fixtures/u05_evidence.json";
import reportFixture from "../../fixtures/report.json";
import outcomesFixture from "../../fixtures/outcomes.json";

afterEach(() => {
  cleanup();
});

const targetsFixture = s01Fixture as unknown as DeploymentTarget[];
const u05RepoContext = u05Fixture.repo_context as RepoContext;
const u05Coverage = u05Fixture.coverage as Coverage[];
const u05Findings = u05Fixture.findings as Finding[];
const u05Proposals = u05Fixture.proposals as Proposal[];
const u05Reviews = u05Fixture.reviews as Review[];
const u05Checks = u05Fixture.checks as Check[];
const u05Observations = u05Fixture.observations as Observation[];
const u05Attempts = u05Fixture.attempts as PatchAttempt[];
const u05DisconnectGap = u05Fixture.c2_scenario.disconnect_gap as DisconnectGap;
const c3ReportBundle = reportFixture as unknown as ReportBundle;
const evalDatasets = outcomesFixture.datasets as unknown as Record<
  "mixed" | "falsely_verified" | "empty",
  EvaluationDataset
>;

function makeEvent(overrides: Partial<PipelineEvent> & { seq: number }): PipelineEvent {
  return {
    schema_version: CONTRACT_SCHEMA_VERSION,
    run_id: "run-a",
    at: `2026-12-21T19:00:0${overrides.seq}Z`,
    type: "transition",
    state: "analyzing_repo",
    summary_redacted: `Event seq ${overrides.seq}`,
    evidence_refs: [],
    ...overrides,
  };
}

describe("End-to-End Acceptance Scenarios (C1–C4 & Cross-Cutting, U01–U08)", () => {
  it("C1: code-only (no target_id), zero findings, complete coverage → no inspector, no delivery", () => {
    const launch = buildRunLaunchPayload({
      repoUrl: "https://github.com/example/repo-c1",
      ref: "main",
      selectedTargetId: null,
      targets: targetsFixture,
      isGuest: false,
      isDemo: false,
    });
    expect("target_id" in launch.payload).toBe(false);
    expect(launch.payload.auto_pr).toBe(false);

    render(
      <TargetSelector
        repoUrl="https://github.com/example/repo-c1"
        refName="main"
        targets={targetsFixture}
        selectedTargetId={null}
        onSelectTarget={() => {}}
        onLaunch={() => {}}
        isGuest={false}
        isDemo={false}
      />
    );
    expect(screen.getByTestId("launch-payload-preview")).not.toHaveTextContent("target_id");
    cleanup();

    // Stream executes repo_analyzer and scanner only — inspector never visited
    let stream = createInitialStreamState("run-a");
    stream = applyPipelineEvent(
      stream,
      makeEvent({
        seq: 1,
        type: "agent_end",
        state: "scanning_app",
        agent_id: "repo_analyzer",
        agent_status: "completed",
      })
    );
    stream = applyPipelineEvent(
      stream,
      makeEvent({
        seq: 2,
        type: "agent_end",
        state: "completed",
        agent_id: "scanner",
        agent_status: "completed",
      })
    );

    expect(stream.agents.inspector.status).toBe("unvisited");
    const sceneNodes = mapStreamToSceneNodes(stream);
    expect(sceneNodes.find((n) => n.agent_id === "inspector")?.status).toBe("unvisited");

    const c1Bundle: ReportBundle = {
      schema_version: CONTRACT_SCHEMA_VERSION,
      run_id: "run-c1",
      generated_at: "2026-12-21T19:50:00Z",
      scope: {
        repo_id: "repo-c1",
        base_sha: "sha-c1",
        mode: "code_only",
      },
      application_security: {
        findings: [],
        coverage: [
          {
            domain: "static_app_scan",
            tool: "semgrep",
            status: "completed",
            expected_count: 10,
            inspected_count: 10,
          },
        ],
        evidence_refs: [],
        limitations: [],
      },
      infrastructure_security: {
        findings: [],
        coverage: [],
        evidence_refs: [],
        limitations: [],
      },
      remediation: {
        proposals: [],
        reviews: [],
        checks: [],
        outcomes: [],
      },
      execution_history: stream.events,
      executive_summary: {
        overall_risk: "none",
        counts_by_severity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
        counts_by_status: {
          observed: 0,
          suspected: 0,
          confirmed: 0,
          unresolved: 0,
          fixed_verified: 0,
        },
        coverage_gaps: [],
        missing_evidence_warnings: [],
      },
    };

    render(
      <EvidencePanel
        runId="run-c1"
        repoContext={u05RepoContext}
        coverage={c1Bundle.application_security.coverage}
        findings={[]}
        proposals={[]}
        reviews={[]}
      />
    );
    expect(screen.getByText(/No findings reported\./i)).toBeInTheDocument();
    expect(screen.getByText("completed")).toBeInTheDocument();
    cleanup();

    const ownerAuth: ReportAuthContext = {
      requestOwnerId: "alice",
      bundleOwnerId: "alice",
      sessionActive: true,
    };
    const counts = computeReportCounts(c1Bundle);
    expect(counts.total_findings).toBe(0);
    expect(counts.total_proposals).toBe(0);
    expect(counts.coverage_gaps_count).toBe(0);

    const jsonRes = serializeReportJson(c1Bundle, ownerAuth);
    const mdRes = serializeReportMarkdown(c1Bundle, ownerAuth);
    expect(jsonRes.ok).toBe(true);
    expect(mdRes.ok).toBe(true);
    if (jsonRes.ok && mdRes.ok) {
      const parsed = JSON.parse(jsonRes.content);
      expect(parsed.counts.total_findings).toBe(0);
      expect(parsed.remediation.proposals).toEqual([]);
      expect(mdRes.content).toContain("Total Findings: 0");
      expect(mdRes.content).toContain("Coverage Gaps: 0");
    }
  });

  it("C2: target-a (read_only), zero code findings, 1 masked observation, disconnect follow-up → gap visible, no host apply action", () => {
    const activeTarget = targetsFixture.find((t) => t.status === "active" && t.mode === "read_only");
    expect(activeTarget).toBeDefined();

    const launch = buildRunLaunchPayload({
      repoUrl: "https://github.com/example/repo-a",
      ref: "main",
      selectedTargetId: activeTarget!.target_id,
      targets: targetsFixture,
      isGuest: false,
      isDemo: false,
    });
    expect(launch.payload.target_id).toBe(activeTarget!.target_id);
    expect(launch.payload.auto_pr).toBe(false);

    render(
      <div>
        <InspectionFeed
          observations={[u05Observations[0]]}
          disconnectGap={u05DisconnectGap}
          zeroCodeFindings={true}
          scenarioLabel="C2 · target-a (read_only)"
        />
        <EvidencePanel
          runId="run-a"
          repoContext={u05RepoContext}
          coverage={u05Coverage}
          findings={[]}
          proposals={u05Proposals}
          reviews={u05Reviews}
          attempts={u05Attempts}
          initialAttemptDigest="d1"
        />
      </div>
    );

    expect(screen.getByTestId("zero-code-findings-notice")).toHaveTextContent("Code findings: 0");
    expect(screen.getByTestId(`observation-${u05Observations[0].id}`)).toHaveTextContent("[REDACTED]");

    const gapAlert = screen.getByTestId("c2-disconnect-gap");
    expect(gapAlert).toHaveAttribute("role", "alert");
    expect(gapAlert).toHaveTextContent("target-a");
    expect(gapAlert).toHaveTextContent(/no host action/i);

    // No host apply/execute action button exists anywhere across InspectionFeed + EvidencePanel
    const allButtons = screen.queryAllByRole("button");
    for (const button of allButtons) {
      expect(button.textContent).not.toMatch(/\bapply\b|\bexecute\b|\brun on host\b/i);
    }
  });

  it("C3: approved candidate d1 with 1 required check passed + 1 missing required check (not_performed) → unresolved, no push allowed, identical counts across DOM/JSON/Markdown", () => {
    render(
      <VerificationTable
        checks={u05Checks}
        findings={u05Findings}
        candidateDigest="d1"
        reviewVerdict="approved"
        missingRequiredCheckIds={u05Fixture.c3_scenario.missing_required_check_ids}
        pushAllowed={false}
      />
    );

    const warning = screen.getByTestId("c3-partial-verification-warning");
    expect(warning).toHaveAttribute("role", "alert");
    expect(warning).toHaveTextContent("unresolved");
    expect(warning).toHaveTextContent("No push allowed");
    expect(screen.getByTestId("check-status-check-c3-req-2")).toHaveTextContent("not_performed");
    cleanup();

    // U02 approval gate refuses remote push when required proof is missing even if review approved
    const eligibility = checkCandidateEligibility({
      runId: "run-a",
      attempt: 2,
      currentAttempt: 2,
      baseSha: "abc123def456",
      artifactDigest: "d1",
      schemaVersion: "1.0.0",
      isLegacy: false,
      targetRequired: false,
      targetActive: false,
      hasRequiredProof: false,
      reviewVerdict: "approved",
    });
    expect(eligibility.canPublishRemote).toBe(false);
    expect(eligibility.reasons).toContain("missing_required_proof");

    const pushAttempt = buildApprovalIntent(
      {
        runId: "run-a",
        attempt: 2,
        currentAttempt: 2,
        baseSha: "abc123def456",
        artifactDigest: "d1",
        schemaVersion: "1.0.0",
        isLegacy: false,
        targetRequired: false,
        targetActive: false,
        hasRequiredProof: false,
        reviewVerdict: "approved",
      },
      "pr",
      { confirmed: true }
    );
    expect(pushAttempt.ok).toBe(false);

    // U06 identical counts across DOM, JSON, and Markdown
    const ownerAuth: ReportAuthContext = {
      requestOwnerId: "alice",
      bundleOwnerId: "alice",
      sessionActive: true,
    };
    const canonical = computeReportCounts(c3ReportBundle);
    expect(canonical.required_checks_passed).toBe(1);
    expect(canonical.required_checks_missing).toBe(1);
    expect(canonical.counts_by_outcome.unresolved).toBeGreaterThanOrEqual(1);

    render(<ReportsDrawer bundle={c3ReportBundle} authContext={ownerAuth} />);
    expect(screen.getByTestId("count-total-findings")).toHaveTextContent(
      String(canonical.total_findings)
    );
    expect(screen.getByTestId("count-outcome-unresolved")).toHaveTextContent(
      String(canonical.counts_by_outcome.unresolved)
    );
    expect(screen.getByTestId("count-req-checks-passed")).toHaveTextContent(
      String(canonical.required_checks_passed)
    );
    expect(screen.getByTestId("count-req-checks-missing")).toHaveTextContent(
      String(canonical.required_checks_missing)
    );
    expect(screen.getByTestId("count-coverage-gaps")).toHaveTextContent(
      String(canonical.coverage_gaps_count)
    );
    expect(screen.getByTestId("count-evidence-warnings")).toHaveTextContent(
      String(canonical.missing_evidence_warnings_count)
    );

    const jsonRes = serializeReportJson(c3ReportBundle, ownerAuth);
    const mdRes = serializeReportMarkdown(c3ReportBundle, ownerAuth);
    expect(jsonRes.ok).toBe(true);
    expect(mdRes.ok).toBe(true);
    if (jsonRes.ok && mdRes.ok) {
      const jsonParsed = JSON.parse(jsonRes.content);
      expect(jsonParsed.counts).toEqual(canonical);
      expect(mdRes.content).toContain(`Total Findings: ${canonical.total_findings}`);
      expect(mdRes.content).toContain(`unresolved=${canonical.counts_by_outcome.unresolved}`);
      expect(mdRes.content).toContain(
        `Required Checks: passed=${canonical.required_checks_passed}, missing=${canonical.required_checks_missing}`
      );
      expect(mdRes.content).toContain(`Coverage Gaps: ${canonical.coverage_gaps_count}`);
      expect(mdRes.content).toContain(
        `Missing Evidence Warnings: ${canonical.missing_evidence_warnings_count}`
      );
    }
  });

  it("C4: replay seq 2, omit seq 3, receive seq 4 after cancel → gap detected, cancelled stays terminal, late seq 5 ignored, reconcile clears gap without resuming", () => {
    let stream = createInitialStreamState("run-a");
    stream = applyPipelineEvent(
      stream,
      makeEvent({
        seq: 1,
        type: "agent_start",
        state: "analyzing_repo",
        agent_id: "repo_analyzer",
        agent_status: "running",
      })
    );
    stream = applyPipelineEvent(
      stream,
      makeEvent({
        seq: 2,
        type: "agent_end",
        state: "scanning_app",
        agent_id: "repo_analyzer",
        agent_status: "completed",
      })
    );
    // Replay seq 2
    stream = applyPipelineEvent(
      stream,
      makeEvent({
        seq: 2,
        type: "agent_end",
        state: "scanning_app",
        agent_id: "repo_analyzer",
        agent_status: "completed",
      })
    );
    expect(stream.duplicate_count).toBe(1);

    // User requests cancel, omit seq 3, receive authoritative seq 4 cancellation
    stream = requestCancellation(stream);
    expect(stream.cancellation_pending).toBe(true);

    stream = applyPipelineEvent(
      stream,
      makeEvent({
        seq: 4,
        type: "cancellation",
        state: "cancelled",
        summary_redacted: "Authoritative cancel confirmed",
      })
    );
    expect(stream.missing_seqs).toEqual([3]);
    expect(stream.needs_reconcile).toBe(true);
    expect(stream.state).toBe("cancelled");
    expect(stream.cancellation_confirmed).toBe(true);

    // Late seq 5 attempting to resume patching must be ignored
    stream = applyPipelineEvent(
      stream,
      makeEvent({
        seq: 5,
        type: "agent_start",
        state: "patching",
        agent_id: "coder",
        agent_status: "running",
      })
    );
    expect(stream.ignored_late_count).toBe(1);
    expect(stream.state).toBe("cancelled");
    expect(stream.agents.coder.status).toBe("unvisited");

    // U07 SceneAdapter reflects exact cancelled state with 2D fallback
    render(
      <SceneAdapter
        stream={stream}
        webglSupported={false}
        prefersReducedMotion={true}
      />
    );
    expect(screen.getByTestId("scene-2d-fallback")).toBeInTheDocument();
    expect(screen.getByTestId("scene-run-state")).toHaveTextContent("cancelled");
    expect(screen.getByTestId("scene-node-status-coder")).toHaveTextContent("unvisited");
    cleanup();

    // Reconcile clears gap without resuming from terminal cancelled state
    stream = reconcileFromSnapshot(stream, {
      run_id: "run-a",
      state: "patching",
      last_seq: 5,
      cancelled: false,
    });
    expect(stream.missing_seqs).toEqual([]);
    expect(stream.needs_reconcile).toBe(false);
    expect(stream.state).toBe("cancelled");
    expect(stream.cancellation_confirmed).toBe(true);
  });

  it("Cross-cutting Session: Alice → Bob switch clears state & rejects Alice's late fetch", () => {
    const manager = new SessionStateManager<{ id: string }, { verdict: string }, { seq: number }>();
    manager.setIdentity({ login: "alice", user_id: "u-alice", demo: false, csrf: "csrf-a" });
    manager.setActiveRun("run-alice", 2);
    manager.setRuns([{ id: "run-alice" }]);
    manager.setApproval("run-alice", { verdict: "approved" });
    manager.setStreamResult("run-alice", { seq: 4 });

    const aliceReq = manager.beginRequest("run-alice");
    expect(manager.isCurrentRequest(aliceReq)).toBe(true);

    // Switch to Bob
    manager.setIdentity({ login: "bob", user_id: "u-bob", demo: false, csrf: "csrf-b" });
    const bobSnap = manager.getSnapshot();
    expect(bobSnap.user?.login).toBe("bob");
    expect(bobSnap.activeRunId).toBeNull();
    expect(bobSnap.runs).toEqual([]);
    expect(bobSnap.approvals).toEqual({});
    expect(bobSnap.streamResults).toEqual({});

    // Alice's late fetch must be rejected
    expect(manager.isCurrentRequest(aliceReq)).toBe(false);
    const applied = manager.applyIfCurrent(aliceReq, () => {
      manager.setRuns([{ id: "run-alice-stale" }]);
      return "applied";
    });
    expect(applied).toBeUndefined();
    expect(manager.getSnapshot().runs).toEqual([]);

    // U06 cross-account and logged-out export denials
    const bobExport = serializeReportJson(c3ReportBundle, {
      requestOwnerId: "bob",
      bundleOwnerId: "alice",
      sessionActive: true,
    });
    expect(bobExport.ok).toBe(false);
    if (!bobExport.ok) {
      expect(bobExport.reason).toBe("cross_account_denied");
    }

    const loggedOutExport = serializeReportMarkdown(c3ReportBundle, {
      requestOwnerId: "",
      bundleOwnerId: "alice",
      sessionActive: false,
    });
    expect(loggedOutExport.ok).toBe(false);
    if (!loggedOutExport.ok) {
      expect(loggedOutExport.reason).toBe("session_inactive");
    }
  });

  it("Cross-cutting Evaluation Gate: mixed passes, empty shows unavailable, falsely_verified fails gate even with high precision/recall", () => {
    // mixed passes
    const mixedMetrics = calculateEvaluationMetrics(evalDatasets.mixed);
    expect(mixedMetrics.gateStatus).toBe("passed");
    expect(mixedMetrics.gatePassed).toBe(true);

    render(<EvaluationDashboard dataset={evalDatasets.mixed} />);
    expect(screen.getByTestId("eval-gate-banner")).toHaveTextContent("PASSED");
    cleanup();

    // empty shows unavailable
    const emptyMetrics = calculateEvaluationMetrics(evalDatasets.empty);
    expect(emptyMetrics.gateStatus).toBe("unavailable");
    expect(emptyMetrics.gatePassed).toBe(false);
    expect(emptyMetrics.precision.status).toBe("unavailable");

    render(<EvaluationDashboard dataset={evalDatasets.empty} />);
    expect(screen.getByTestId("eval-gate-banner")).toHaveTextContent("UNAVAILABLE");
    expect(screen.getByTestId("eval-precision")).toHaveTextContent("unavailable");
    expect(screen.getByTestId("eval-recall")).toHaveTextContent("unavailable");
    cleanup();

    // falsely_verified fails gate even with high precision/recall
    const fvMetrics = calculateEvaluationMetrics(evalDatasets.falsely_verified);
    expect(fvMetrics.precision.status).toBe("ok");
    expect(fvMetrics.recall.status).toBe("ok");
    if (fvMetrics.precision.status === "ok" && fvMetrics.recall.status === "ok") {
      expect(fvMetrics.precision.value).toBeGreaterThanOrEqual(0.75);
      expect(fvMetrics.recall.value).toBe(1);
    }
    expect(fvMetrics.gateStatus).toBe("failed");
    expect(fvMetrics.gatePassed).toBe(false);

    render(<EvaluationDashboard dataset={evalDatasets.falsely_verified} />);
    const fvBanner = screen.getByTestId("eval-gate-banner");
    expect(fvBanner).toHaveTextContent("FAILED — FALSE VERIFICATION DETECTED");
    expect(
      within(fvBanner).getByText(/False verification detected: 1 independently adjudicated negative case/i)
    ).toBeInTheDocument();
  });
});
