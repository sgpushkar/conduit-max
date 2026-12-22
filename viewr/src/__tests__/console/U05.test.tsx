import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import fixture from "../../fixtures/u05_evidence.json";
import {
  Check,
  Coverage,
  Finding,
  Observation,
  Proposal,
  RepoContext,
  Review,
} from "../../console/contracts";
import EvidencePanel, {
  ExportPayload,
  PatchAttempt,
} from "../../console/EvidencePanel";
import InspectionFeed, { DisconnectGap } from "../../console/InspectionFeed";
import VerificationTable, { CHECK_STATUS_LIST } from "../../console/VerificationTable";

afterEach(() => {
  cleanup();
});

const repoContext = fixture.repo_context as RepoContext;
const coverage = fixture.coverage as Coverage[];
const findings = fixture.findings as Finding[];
const proposals = fixture.proposals as Proposal[];
const reviews = fixture.reviews as Review[];
const checks = fixture.checks as Check[];
const observations = fixture.observations as Observation[];
const attempts = fixture.attempts as PatchAttempt[];
const disconnectGap = fixture.c2_scenario.disconnect_gap as DisconnectGap;

describe("U05 VerificationTable", () => {
  it("renders all 5 check statuses strictly as text with reasons for every non-pass", () => {
    render(
      <VerificationTable
        checks={checks}
        findings={findings}
        candidateDigest={fixture.c3_scenario.candidate_digest}
        reviewVerdict="approved"
        missingRequiredCheckIds={fixture.c3_scenario.missing_required_check_ids}
        pushAllowed={fixture.c3_scenario.push_allowed}
      />
    );

    for (const status of CHECK_STATUS_LIST) {
      expect(screen.getByTestId(`check-count-${status}`)).toHaveTextContent(`${status}: 1`);
    }

    const passedBadges = screen.getAllByTestId("check-status-check-c3-req-1");
    expect(passedBadges.length).toBeGreaterThanOrEqual(1);
    for (const badge of passedBadges) {
      expect(badge).toHaveTextContent("passed");
    }
    expect(screen.getByTestId("check-status-check-a1-unit")).toHaveTextContent("failed");
    expect(screen.getByTestId("check-status-check-legacy-browser")).toHaveTextContent("skipped");
    expect(screen.getByTestId("check-status-check-c3-req-2")).toHaveTextContent("not_performed");
    expect(screen.getByTestId("check-status-check-infra-tls-reprobe")).toHaveTextContent("inconclusive");

    // Explicit reasons for every non-pass
    expect(
      screen.getByText(/TypeError: execute\(\) missing parameter tuple binding/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Not applicable to backend-only Python export route/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Required webhook integration check was not performed/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/TLS handshake verification yielded inconclusive output/i)
    ).toBeInTheDocument();
  });

  it("renders C3 partial verification warning for approved candidate d1 with missing required check", () => {
    const c3Checks = checks.filter((c) => c.artifact_digest === "d1" && c.required);
    const c3Findings = findings.filter((f) => f.id === "finding-c3-1");

    render(
      <VerificationTable
        checks={c3Checks}
        findings={c3Findings}
        candidateDigest="d1"
        reviewVerdict="approved"
        missingRequiredCheckIds={["check-c3-req-2"]}
        pushAllowed={false}
      />
    );

    const alert = screen.getByTestId("c3-partial-verification-warning");
    expect(alert).toHaveAttribute("role", "alert");
    expect(alert).toHaveTextContent(/unresolved/i);
    expect(alert).toHaveTextContent(/review: approved/i);
    expect(alert).toHaveTextContent(/check-c3-req-2/);
    expect(alert).toHaveTextContent(/No push allowed/i);

    // Evidence links present for both required checks
    expect(screen.getByTestId("check-row-check-c3-req-1-finding-c3-1")).toHaveTextContent("ev-chk-1");
    expect(screen.getByTestId("check-row-check-c3-req-2-finding-c3-1")).toHaveTextContent("ev-chk-4");
  });
});

describe("U05 InspectionFeed (C2)", () => {
  it("renders masked observations, evidence refs, limitations, and explicit C2 disconnect gap with no host action", () => {
    render(
      <InspectionFeed
        observations={observations}
        disconnectGap={disconnectGap}
        zeroCodeFindings={fixture.c2_scenario.zero_code_findings}
        scenarioLabel="C2"
      />
    );

    expect(screen.getByTestId("zero-code-findings-notice")).toHaveTextContent(/Code findings: 0/i);

    const gap = screen.getByTestId("c2-disconnect-gap");
    expect(gap).toHaveAttribute("role", "alert");
    expect(gap).toHaveTextContent(/target-a/);
    expect(gap).toHaveTextContent(/SSH read-only session closed unexpectedly/i);
    expect(gap).toHaveTextContent(/host_runtime_tls, firewall_rules/);
    expect(gap).toHaveTextContent(/no host action/i);

    const nginxObs = screen.getByTestId("observation-obs-target-a-nginx");
    expect(nginxObs).toHaveTextContent("masked");
    expect(nginxObs).toHaveTextContent("[REDACTED]");
    expect(nginxObs).toHaveTextContent("ev-obs-1");
    expect(nginxObs).toHaveTextContent(/No host commands were executed/i);

    // Strictly no host action buttons
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });
});

describe("U05 EvidencePanel", () => {
  it("renders RepoContext, Coverage gaps, code+infrastructure findings with separate severity and confidence, and no host apply button", () => {
    render(
      <EvidencePanel
        runId={fixture.run_id}
        schemaVersion={fixture.schema_version}
        repoContext={repoContext}
        coverage={coverage}
        findings={findings}
        proposals={proposals}
        reviews={reviews}
        attempts={attempts}
      />
    );

    // RepoContext
    const repoSection = screen.getByLabelText("Repository Context");
    expect(repoSection).toHaveTextContent("TypeScript, Python");
    expect(repoSection).toHaveTextContent("React, FastAPI");
    expect(repoSection).toHaveTextContent("package.json, pyproject.toml");
    expect(repoSection).toHaveTextContent("3000, 8000, 443");

    // Coverage gaps
    const coverageSection = screen.getByLabelText("Coverage");
    expect(coverageSection).toHaveTextContent("incomplete");
    expect(coverageSection).toHaveTextContent(/Offline mirror missing 26 transitive wheels/i);
    expect(coverageSection).toHaveTextContent("unavailable");
    expect(coverageSection).toHaveTextContent(/Target target-a disconnected before TLS cipher enumeration/i);

    // Independent severity and confidence
    expect(screen.getByTestId("finding-severity-finding-code-2")).toHaveTextContent("severity: high");
    expect(screen.getByTestId("finding-confidence-finding-code-2")).toHaveTextContent("confidence: low");
    expect(screen.getByTestId("finding-finding-infra-1")).toHaveTextContent("layer: infrastructure");

    // No host apply / execute / deploy button anywhere
    const allButtons = screen.getAllByRole("button");
    for (const btn of allButtons) {
      expect(btn.textContent).not.toMatch(/apply|execute|run on host|deploy|reconnect/i);
    }

    // Host instruction panel exists and explicitly states export-only
    const hostPanel = screen.getByLabelText("Inert Host Instruction Proposals");
    expect(hostPanel).toHaveTextContent(/Export-Only/i);
    expect(within(hostPanel).getByTestId("proposal-prop-host-tls-1")).toBeInTheDocument();
  });

  it("renders all 3 review verdicts and binds copy/download strictly to the currently displayed attempt", () => {
    const onCopyProposal = vi.fn<(payload: ExportPayload, serialized: string) => void>();
    const onDownloadProposal = vi.fn<
      (payload: ExportPayload, filename: string, serialized: string) => void
    >();

    render(
      <EvidencePanel
        runId={fixture.run_id}
        schemaVersion={fixture.schema_version}
        repoContext={repoContext}
        coverage={coverage}
        findings={findings}
        proposals={proposals}
        reviews={reviews}
        attempts={attempts}
        onCopyProposal={onCopyProposal}
        onDownloadProposal={onDownloadProposal}
      />
    );

    // Default current attempt is d1 (approved)
    expect(screen.getByTestId("active-attempt-digest")).toHaveTextContent("d1");
    expect(screen.getByTestId("displayed-review-verdict")).toHaveTextContent("approved");

    fireEvent.click(screen.getByRole("button", { name: "Copy Host Instruction JSON" }));
    expect(onCopyProposal).toHaveBeenCalledTimes(1);
    const d1HostPayload = onCopyProposal.mock.calls[0][0];
    expect(d1HostPayload.artifact_digest).toBe("d1");
    expect(d1HostPayload.inert_export_only).toBe(true);
    expect(d1HostPayload.proposals.map((p) => p.id)).toEqual(["prop-host-tls-1"]);

    fireEvent.click(screen.getByRole("button", { name: "Download Patch JSON" }));
    expect(onDownloadProposal).toHaveBeenCalledTimes(1);
    const d1PatchPayload = onDownloadProposal.mock.calls[0][0];
    expect(d1PatchPayload.artifact_digest).toBe("d1");
    expect(d1PatchPayload.proposals.map((p) => p.id)).toEqual(["prop-patch-d1"]);
    expect(onDownloadProposal.mock.calls[0][1]).toContain("d1");

    // Switch to attempt 1 (digest-a1 — changes_requested)
    const select = screen.getByLabelText("Displayed attempt:");
    fireEvent.change(select, { target: { value: "digest-a1" } });

    expect(screen.getByTestId("active-attempt-digest")).toHaveTextContent("digest-a1");
    expect(screen.getByTestId("displayed-review-verdict")).toHaveTextContent("changes_requested");
    expect(screen.getByTestId("displayed-review")).toHaveTextContent(
      /without passing bound parameter tuple/i
    );

    fireEvent.click(screen.getByRole("button", { name: "Copy Patch JSON" }));
    expect(onCopyProposal).toHaveBeenCalledTimes(2);
    const a1PatchPayload = onCopyProposal.mock.calls[1][0];
    expect(a1PatchPayload.attempt).toBe(1);
    expect(a1PatchPayload.artifact_digest).toBe("digest-a1");
    expect(a1PatchPayload.proposals.map((p) => p.id)).toEqual(["prop-patch-a1"]);

    // Switch to attempt 1 host export -> empty (must NOT leak d1's host instruction)
    fireEvent.click(screen.getByRole("button", { name: "Download Host Instruction JSON" }));
    expect(onDownloadProposal).toHaveBeenCalledTimes(2);
    const a1HostPayload = onDownloadProposal.mock.calls[1][0];
    expect(a1HostPayload.artifact_digest).toBe("digest-a1");
    expect(a1HostPayload.proposals).toHaveLength(0);

    // Switch to attempt 0 (digest-a0 — rejected)
    fireEvent.change(select, { target: { value: "digest-a0" } });
    expect(screen.getByTestId("displayed-review-verdict")).toHaveTextContent("rejected");
    expect(screen.getByTestId("displayed-review")).toHaveTextContent(
      /modified unrelated authentication middleware/i
    );
  });
});
