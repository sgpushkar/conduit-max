import "@testing-library/jest-dom/vitest";
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import reportFixture from "../../fixtures/report.json";
import { ReportBundle } from "../../console/contracts";
import {
  buildExecutionHistoryAppendix,
  buildExecutiveSummaryReport,
  buildInfrastructureSecurityReport,
  buildRemediationVerificationReport,
  buildRepositorySecurityReport,
  computeReportCounts,
  escapeMarkdown,
  ReportAuthContext,
  serializeReportJson,
  serializeReportMarkdown,
} from "../../console/reports";
import ReportsDrawer from "../../console/ReportsDrawer";

const bundle = reportFixture as unknown as ReportBundle;

const ownerAuth: ReportAuthContext = {
  requestOwnerId: "acct-owner-1",
  bundleOwnerId: "acct-owner-1",
  sessionActive: true,
};

afterEach(() => {
  cleanup();
});

describe("U06 Reports & Exports", () => {
  it("matches C3 fixture expectations (approved candidate d1, 1 required passed, 1 missing, unresolved)", () => {
    const remediation = buildRemediationVerificationReport(bundle);
    const d1Review = remediation.reviews.find((r) => r.artifact_digest === "d1");
    expect(d1Review?.verdict).toBe("approved");
    expect(remediation.required_checks_passed).toBe(1);
    expect(remediation.required_checks_missing).toBe(1);

    const d1Outcome = remediation.outcomes.find((o) => o.finding_id === "f-app-1");
    expect(d1Outcome?.status).toBe("unresolved");

    const hostProposal = remediation.proposals.find((p) => p.kind === "host_instruction");
    expect(hostProposal).toBeDefined();
    expect(remediation.host_proposals_inert).toBe(true);
  });

  it("produces identical counts across computeReportCounts, JSON export, Markdown export, and DOM", () => {
    const counts = computeReportCounts(bundle);
    const jsonRes = serializeReportJson(bundle, ownerAuth);
    const mdRes = serializeReportMarkdown(bundle, ownerAuth);

    expect(jsonRes.ok).toBe(true);
    expect(mdRes.ok).toBe(true);
    if (!jsonRes.ok || !mdRes.ok) return;

    const parsed = JSON.parse(jsonRes.content);
    expect(parsed.counts).toEqual(counts);
    expect(parsed.executive_summary.counts_by_severity).toEqual(counts.counts_by_severity);
    expect(parsed.executive_summary.counts_by_status).toEqual(counts.counts_by_status);
    expect(parsed.executive_summary.counts_by_outcome).toEqual(counts.counts_by_outcome);

    // Markdown reflects exact counts
    expect(mdRes.content).toContain(
      `Total Findings: ${counts.total_findings} (App: ${counts.app_findings}, Infra: ${counts.infra_findings})`
    );
    expect(mdRes.content).toContain(
      `Severity Counts: critical=${counts.counts_by_severity.critical}, high=${counts.counts_by_severity.high}, medium=${counts.counts_by_severity.medium}, low=${counts.counts_by_severity.low}, info=${counts.counts_by_severity.info}`
    );
    expect(mdRes.content).toContain(
      `Outcome Counts: fixed_verified=${counts.counts_by_outcome.fixed_verified}, unresolved=${counts.counts_by_outcome.unresolved}, partial=${counts.counts_by_outcome.partial}, not_applicable=${counts.counts_by_outcome.not_applicable}`
    );
    expect(mdRes.content).toContain(
      `Required Checks: passed=${counts.required_checks_passed}, missing=${counts.required_checks_missing}`
    );
    expect(mdRes.content).toContain(`Coverage Gaps: ${counts.coverage_gaps_count}`);
    expect(mdRes.content).toContain(
      `Missing Evidence Warnings: ${counts.missing_evidence_warnings_count}`
    );

    // Visible DOM matches exact counts
    render(<ReportsDrawer bundle={bundle} authContext={ownerAuth} />);
    expect(screen.getByTestId("count-total-findings")).toHaveTextContent(
      String(counts.total_findings)
    );
    expect(screen.getByTestId("count-outcome-unresolved")).toHaveTextContent(
      String(counts.counts_by_outcome.unresolved)
    );
    expect(screen.getByTestId("count-req-checks-passed")).toHaveTextContent(
      String(counts.required_checks_passed)
    );
    expect(screen.getByTestId("count-req-checks-missing")).toHaveTextContent(
      String(counts.required_checks_missing)
    );
    expect(screen.getByTestId("count-coverage-gaps")).toHaveTextContent(
      String(counts.coverage_gaps_count)
    );
    expect(screen.getByTestId("count-evidence-warnings")).toHaveTextContent(
      String(counts.missing_evidence_warnings_count)
    );
    expect(screen.getByTestId("count-severity-high")).toHaveTextContent(
      `high: ${counts.counts_by_severity.high}`
    );
    expect(screen.getByTestId("count-status-unresolved")).toHaveTextContent(
      `unresolved: ${counts.counts_by_status.unresolved}`
    );
  });

  it("escapes Markdown and HTML injection payloads in untrusted fields", () => {
    const rawPayload = "<script>alert(1)</script> [click](https://evil.example) `cmd` *bold* _it_ # h | col";
    const escaped = escapeMarkdown(rawPayload);
    expect(escaped).not.toContain("<script>");
    expect(escaped).toContain("\\<script\\>");
    expect(escaped).toContain("\\[click\\]\\(https://evil.example\\)");
    expect(escaped).toContain("\\`cmd\\`");
    expect(escaped).toContain("\\*bold\\*");
    expect(escaped).toContain("\\_it\\_");
    expect(escaped).toContain("\\# h");
    expect(escaped).toContain("\\| col");

    const injectedBundle: ReportBundle = {
      ...bundle,
      application_security: {
        ...bundle.application_security,
        findings: [
          {
            ...bundle.application_security.findings[0],
            title: rawPayload,
            description: "<img src=x onerror=alert(1)>",
          },
        ],
      },
      executive_summary: {
        ...bundle.executive_summary,
        missing_evidence_warnings: ["Warning with <script>bad()</script> | pipe"],
      },
    };

    const mdRes = serializeReportMarkdown(injectedBundle, ownerAuth);
    expect(mdRes.ok).toBe(true);
    if (!mdRes.ok) return;

    expect(mdRes.content).not.toContain("<script>");
    expect(mdRes.content).not.toContain("<img src=x onerror=alert(1)>");
    expect(mdRes.content).toContain("\\<script\\>alert\\(1\\)\\</script\\>");
    expect(mdRes.content).toContain("\\<img src=x onerror=alert\\(1\\)\\>");
    expect(mdRes.content).toContain("Warning with \\<script\\>bad\\(\\)\\</script\\> \\| pipe");
  });

  it("denies stale or cross-account exports in JSON, Markdown, and ReportsDrawer UI", () => {
    const crossAccountAuth: ReportAuthContext = {
      requestOwnerId: "acct-other-2",
      bundleOwnerId: "acct-owner-1",
      sessionActive: true,
    };
    const staleSessionAuth: ReportAuthContext = {
      requestOwnerId: "acct-owner-1",
      bundleOwnerId: "acct-owner-1",
      sessionActive: false,
    };

    const crossJson = serializeReportJson(bundle, crossAccountAuth);
    const crossMd = serializeReportMarkdown(bundle, crossAccountAuth);
    expect(crossJson.ok).toBe(false);
    expect(crossMd.ok).toBe(false);
    if (!crossJson.ok && !crossMd.ok) {
      expect(crossJson.reason).toBe("cross_account_denied");
      expect(crossMd.reason).toBe("cross_account_denied");
    }

    const staleJson = serializeReportJson(bundle, staleSessionAuth);
    expect(staleJson.ok).toBe(false);
    if (!staleJson.ok) {
      expect(staleJson.reason).toBe("session_inactive");
    }

    const onExport = vi.fn();
    render(<ReportsDrawer bundle={bundle} authContext={crossAccountAuth} onExport={onExport} />);
    fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    expect(onExport).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/not authorized/i);

    fireEvent.click(screen.getByRole("button", { name: "Export Markdown" }));
    expect(onExport).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/not authorized/i);
  });

  it("preserves missing-evidence warnings and coverage gaps across projections, exports, and DOM", () => {
    const exec = buildExecutiveSummaryReport(bundle);
    const repo = buildRepositorySecurityReport(bundle);
    const infra = buildInfrastructureSecurityReport(bundle);
    const history = buildExecutionHistoryAppendix(bundle);

    expect(exec.missing_evidence_warnings.length).toBeGreaterThanOrEqual(2);
    expect(exec.coverage_gaps.length).toBeGreaterThanOrEqual(2);
    expect(repo.coverage.some((c) => c.status === "incomplete")).toBe(true);
    expect(infra.coverage.some((c) => c.status === "unavailable")).toBe(true);
    expect(history.events.length).toBe(6);

    const mdRes = serializeReportMarkdown(bundle, ownerAuth);
    expect(mdRes.ok).toBe(true);
    if (!mdRes.ok) return;
    expect(mdRes.content).toContain("check-d1-sec-regression");
    expect(mdRes.content).toContain("not\\_performed");
    expect(mdRes.content).toContain("host\\_firewall");

    render(<ReportsDrawer bundle={bundle} authContext={ownerAuth} />);
    for (const warning of exec.missing_evidence_warnings) {
      expect(screen.getByText(warning)).toBeInTheDocument();
    }
    for (const gap of exec.coverage_gaps) {
      expect(screen.getByText(gap)).toBeInTheDocument();
    }
  });

  it("switches across all 4 reader tabs plus Execution History appendix and marks host proposal inert", () => {
    const onExport = vi.fn();
    render(<ReportsDrawer bundle={bundle} authContext={ownerAuth} onExport={onExport} />);

    fireEvent.click(screen.getByRole("tab", { name: "Repository Security" }));
    expect(screen.getByText(/sql-string-concat/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Infrastructure Security" }));
    expect(screen.getByText(/target-a:9090/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Remediation & Verification" }));
    expect(screen.getAllByText(/inert manual proposal/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/check-d1-sec-regression/i).length).toBeGreaterThanOrEqual(1);

    fireEvent.click(screen.getByRole("tab", { name: "Execution History" }));
    expect(screen.getByText(/Execution History Appendix \(6 events\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    expect(onExport).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("status")).toHaveTextContent(/conduit-report-run-a\.json/i);
  });
});
