import {
  Check,
  Coverage,
  EvidenceRef,
  Finding,
  FindingOutcome,
  FindingStatus,
  Observation,
  PipelineEvent,
  Proposal,
  ReportBundle,
  Review,
  Severity,
} from "./contracts";

export interface ReportAuthContext {
  requestOwnerId: string;
  bundleOwnerId: string;
  sessionActive: boolean;
}

export type ExportDenialReason =
  | "session_inactive"
  | "missing_owner_id"
  | "cross_account_denied";

export interface ReportCounts {
  total_findings: number;
  app_findings: number;
  infra_findings: number;
  counts_by_severity: Record<Severity, number>;
  counts_by_status: Record<FindingStatus, number>;
  counts_by_outcome: Record<FindingOutcome["status"], number>;
  total_proposals: number;
  repo_proposals: number;
  host_proposals: number;
  total_reviews: number;
  approved_reviews: number;
  total_checks: number;
  required_checks: number;
  required_checks_passed: number;
  required_checks_missing: number;
  coverage_gaps_count: number;
  missing_evidence_warnings_count: number;
  execution_history_count: number;
}

export type ExportSuccess = {
  ok: true;
  format: "json" | "markdown";
  contentType: string;
  filename: string;
  content: string;
  counts: ReportCounts;
};

export type ExportDenial = {
  ok: false;
  denied: true;
  reason: ExportDenialReason;
  message: string;
};

export type ExportResult = ExportSuccess | ExportDenial;

export interface ExecutiveSummaryReport {
  id: "executive_summary";
  title: string;
  schema_version: string;
  run_id: string;
  generated_at: string;
  scope: ReportBundle["scope"];
  overall_risk: ReportBundle["executive_summary"]["overall_risk"];
  counts: ReportCounts;
  coverage_gaps: string[];
  missing_evidence_warnings: string[];
}

export interface RepositorySecurityReport {
  id: "repository_security";
  title: string;
  run_id: string;
  repo_id: string;
  base_sha: string;
  findings: Finding[];
  coverage: Coverage[];
  evidence_refs: EvidenceRef[];
  limitations: string[];
}

export interface InfrastructureSecurityReport {
  id: "infrastructure_security";
  title: string;
  run_id: string;
  target_id?: string;
  findings: Finding[];
  coverage: Coverage[];
  observations: Observation[];
  evidence_refs: EvidenceRef[];
  limitations: string[];
}

export interface RemediationVerificationReport {
  id: "remediation_verification";
  title: string;
  run_id: string;
  proposals: Proposal[];
  host_proposals_inert: boolean;
  reviews: Review[];
  checks: Check[];
  outcomes: FindingOutcome[];
  required_checks_passed: number;
  required_checks_missing: number;
}

export interface ExecutionHistoryAppendix {
  id: "execution_history";
  title: string;
  run_id: string;
  events: PipelineEvent[];
}

const SEVERITY_KEYS: readonly Severity[] = ["critical", "high", "medium", "low", "info"];
const STATUS_KEYS: readonly FindingStatus[] = [
  "observed",
  "suspected",
  "confirmed",
  "unresolved",
  "fixed_verified",
];

/**
 * Escapes Markdown and HTML special characters in untrusted text so embedded
 * repository, finding, warning, or log content cannot inject markup or scripts.
 */
export function escapeMarkdown(input: unknown): string {
  const text = String(input ?? "");
  return text.replace(/[\\<>[\]()*_`#|]/g, (ch) => `\\${ch}`);
}

function escapeInline(input: unknown): string {
  return escapeMarkdown(String(input ?? "").replace(/\r?\n/g, " "));
}

/**
 * Computes exact canonical counts directly from the ReportBundle arrays so
 * DOM, JSON, and Markdown exports always report identical numbers.
 */
export function computeReportCounts(bundle: ReportBundle): ReportCounts {
  const appFindings = bundle.application_security.findings;
  const infraFindings = bundle.infrastructure_security.findings;
  const allFindings = [...appFindings, ...infraFindings];

  const counts_by_severity: Record<Severity, number> = {
    critical: 0,
    high: 0,
    medium: 0,
    low: 0,
    info: 0,
  };
  const counts_by_status: Record<FindingStatus, number> = {
    observed: 0,
    suspected: 0,
    confirmed: 0,
    unresolved: 0,
    fixed_verified: 0,
  };

  for (const finding of allFindings) {
    if (SEVERITY_KEYS.includes(finding.severity)) {
      counts_by_severity[finding.severity] += 1;
    }
    if (STATUS_KEYS.includes(finding.status)) {
      counts_by_status[finding.status] += 1;
    }
  }

  const counts_by_outcome: Record<FindingOutcome["status"], number> = {
    fixed_verified: 0,
    unresolved: 0,
    partial: 0,
    not_applicable: 0,
  };
  for (const outcome of bundle.remediation.outcomes) {
    counts_by_outcome[outcome.status] += 1;
  }

  const proposals = bundle.remediation.proposals;
  const repo_proposals = proposals.filter((p) => p.kind === "repo_patch").length;
  const host_proposals = proposals.filter((p) => p.kind === "host_instruction").length;

  const reviews = bundle.remediation.reviews;
  const approved_reviews = reviews.filter((r) => r.verdict === "approved").length;

  const checks = bundle.remediation.checks;
  const requiredChecks = checks.filter((c) => c.required && c.applicable);
  const required_checks_passed = requiredChecks.filter((c) => c.status === "passed").length;
  const required_checks_missing = requiredChecks.filter((c) => c.status !== "passed").length;

  return {
    total_findings: allFindings.length,
    app_findings: appFindings.length,
    infra_findings: infraFindings.length,
    counts_by_severity,
    counts_by_status,
    counts_by_outcome,
    total_proposals: proposals.length,
    repo_proposals,
    host_proposals,
    total_reviews: reviews.length,
    approved_reviews,
    total_checks: checks.length,
    required_checks: requiredChecks.length,
    required_checks_passed,
    required_checks_missing,
    coverage_gaps_count: bundle.executive_summary.coverage_gaps.length,
    missing_evidence_warnings_count: bundle.executive_summary.missing_evidence_warnings.length,
    execution_history_count: bundle.execution_history.length,
  };
}

export function buildExecutiveSummaryReport(bundle: ReportBundle): ExecutiveSummaryReport {
  return {
    id: "executive_summary",
    title: "Executive Summary",
    schema_version: bundle.schema_version,
    run_id: bundle.run_id,
    generated_at: bundle.generated_at,
    scope: bundle.scope,
    overall_risk: bundle.executive_summary.overall_risk,
    counts: computeReportCounts(bundle),
    coverage_gaps: [...bundle.executive_summary.coverage_gaps],
    missing_evidence_warnings: [...bundle.executive_summary.missing_evidence_warnings],
  };
}

export function buildRepositorySecurityReport(bundle: ReportBundle): RepositorySecurityReport {
  return {
    id: "repository_security",
    title: "Repository Security",
    run_id: bundle.run_id,
    repo_id: bundle.scope.repo_id,
    base_sha: bundle.scope.base_sha,
    findings: [...bundle.application_security.findings],
    coverage: [...bundle.application_security.coverage],
    evidence_refs: [...bundle.application_security.evidence_refs],
    limitations: [...bundle.application_security.limitations],
  };
}

export function buildInfrastructureSecurityReport(
  bundle: ReportBundle
): InfrastructureSecurityReport {
  return {
    id: "infrastructure_security",
    title: "Infrastructure Security",
    run_id: bundle.run_id,
    target_id: bundle.scope.target_id,
    findings: [...bundle.infrastructure_security.findings],
    coverage: [...bundle.infrastructure_security.coverage],
    observations: [...(bundle.infrastructure_security.extra?.observations ?? [])],
    evidence_refs: [...bundle.infrastructure_security.evidence_refs],
    limitations: [...bundle.infrastructure_security.limitations],
  };
}

export function buildRemediationVerificationReport(
  bundle: ReportBundle
): RemediationVerificationReport {
  const counts = computeReportCounts(bundle);
  return {
    id: "remediation_verification",
    title: "Remediation & Verification",
    run_id: bundle.run_id,
    proposals: [...bundle.remediation.proposals],
    host_proposals_inert: true,
    reviews: [...bundle.remediation.reviews],
    checks: [...bundle.remediation.checks],
    outcomes: [...bundle.remediation.outcomes],
    required_checks_passed: counts.required_checks_passed,
    required_checks_missing: counts.required_checks_missing,
  };
}

export function buildExecutionHistoryAppendix(bundle: ReportBundle): ExecutionHistoryAppendix {
  const events = [...bundle.execution_history].sort((a, b) => {
    if (a.seq !== b.seq) return a.seq - b.seq;
    return a.at.localeCompare(b.at);
  });
  return {
    id: "execution_history",
    title: "Execution History Appendix",
    run_id: bundle.run_id,
    events,
  };
}

function authorizeReportExport(authContext: ReportAuthContext): ExportDenial | null {
  if (!authContext.sessionActive) {
    return {
      ok: false,
      denied: true,
      reason: "session_inactive",
      message: "Export denied: session is inactive or stale. Sign in again to export this report.",
    };
  }
  const reqOwner = authContext.requestOwnerId.trim();
  const bundleOwner = authContext.bundleOwnerId.trim();
  if (!reqOwner || !bundleOwner) {
    return {
      ok: false,
      denied: true,
      reason: "missing_owner_id",
      message: "Export denied: missing owner authorization context.",
    };
  }
  if (reqOwner !== bundleOwner) {
    return {
      ok: false,
      denied: true,
      reason: "cross_account_denied",
      message: `Export denied: account '${reqOwner}' is not authorized to export reports owned by '${bundleOwner}'.`,
    };
  }
  return null;
}

export function serializeReportJson(
  bundle: ReportBundle,
  authContext: ReportAuthContext
): ExportResult {
  const denial = authorizeReportExport(authContext);
  if (denial) return denial;

  const counts = computeReportCounts(bundle);
  const exec = buildExecutiveSummaryReport(bundle);
  const repo = buildRepositorySecurityReport(bundle);
  const infra = buildInfrastructureSecurityReport(bundle);
  const remediation = buildRemediationVerificationReport(bundle);
  const history = buildExecutionHistoryAppendix(bundle);

  const payload = {
    schema_version: bundle.schema_version,
    run_id: bundle.run_id,
    generated_at: bundle.generated_at,
    scope: bundle.scope,
    counts,
    executive_summary: {
      overall_risk: exec.overall_risk,
      counts_by_severity: counts.counts_by_severity,
      counts_by_status: counts.counts_by_status,
      counts_by_outcome: counts.counts_by_outcome,
      coverage_gaps: exec.coverage_gaps,
      missing_evidence_warnings: exec.missing_evidence_warnings,
    },
    application_security: {
      findings: repo.findings,
      coverage: repo.coverage,
      evidence_refs: repo.evidence_refs,
      limitations: repo.limitations,
    },
    infrastructure_security: {
      findings: infra.findings,
      coverage: infra.coverage,
      observations: infra.observations,
      evidence_refs: infra.evidence_refs,
      limitations: infra.limitations,
    },
    remediation: {
      proposals: remediation.proposals,
      host_proposals_inert: remediation.host_proposals_inert,
      reviews: remediation.reviews,
      checks: remediation.checks,
      outcomes: remediation.outcomes,
    },
    execution_history: history.events,
  };

  return {
    ok: true,
    format: "json",
    contentType: "application/json",
    filename: `conduit-report-${bundle.run_id}.json`,
    content: JSON.stringify(payload, null, 2),
    counts,
  };
}

function renderFindingsMarkdown(findings: Finding[]): string[] {
  if (findings.length === 0) {
    return ["_None reported._"];
  }
  const lines: string[] = [
    "| ID | Severity | Status | Resource | Title |",
    "| --- | --- | --- | --- | --- |",
  ];
  for (const f of findings) {
    const loc = f.affected_resource.line
      ? `${f.affected_resource.locator}:${f.affected_resource.line}`
      : f.affected_resource.locator;
    lines.push(
      `| ${escapeInline(f.id)} | ${escapeInline(f.severity)} | ${escapeInline(f.status)} | ${escapeInline(loc)} | ${escapeInline(f.title)} |`
    );
  }
  lines.push("");
  for (const f of findings) {
    lines.push(`### ${escapeInline(f.id)} - ${escapeInline(f.title)}`);
    lines.push(`- Description: ${escapeInline(f.description)}`);
    lines.push(`- Impact: ${escapeInline(f.impact)}`);
    lines.push(`- Remediation: ${escapeInline(f.remediation_direction)}`);
    lines.push(`- Rule: ${escapeInline(f.rule)} (Source: ${escapeInline(f.source_agent)})`);
    lines.push("");
  }
  return lines;
}

function renderCoverageMarkdown(coverage: Coverage[]): string[] {
  if (coverage.length === 0) {
    return ["_No coverage records._"];
  }
  const lines: string[] = [
    "| Domain | Tool | Status | Inspected / Expected | Reason |",
    "| --- | --- | --- | --- | --- |",
  ];
  for (const c of coverage) {
    const ratio =
      c.expected_count !== undefined && c.inspected_count !== undefined
        ? `${c.inspected_count}/${c.expected_count}`
        : "n/a";
    lines.push(
      `| ${escapeInline(c.domain)} | ${escapeInline(c.tool)} | ${escapeInline(c.status)} | ${escapeInline(ratio)} | ${escapeInline(c.reason ?? "")} |`
    );
  }
  return lines;
}

export function serializeReportMarkdown(
  bundle: ReportBundle,
  authContext: ReportAuthContext
): ExportResult {
  const denial = authorizeReportExport(authContext);
  if (denial) return denial;

  const exec = buildExecutiveSummaryReport(bundle);
  const repo = buildRepositorySecurityReport(bundle);
  const infra = buildInfrastructureSecurityReport(bundle);
  const remediation = buildRemediationVerificationReport(bundle);
  const history = buildExecutionHistoryAppendix(bundle);
  const counts = exec.counts;

  const lines: string[] = [
    `# Conduit Report: ${escapeInline(bundle.run_id)}`,
    "",
    `- Schema Version: ${escapeInline(bundle.schema_version)}`,
    `- Generated At: ${escapeInline(bundle.generated_at)}`,
    `- Repository: ${escapeInline(bundle.scope.repo_id)} (${escapeInline(bundle.scope.base_sha)})`,
    `- Target: ${escapeInline(bundle.scope.target_id ?? "none")}`,
    `- Mode: ${escapeInline(bundle.scope.mode ?? "unspecified")}`,
    `- Overall Risk: ${escapeInline(exec.overall_risk)}`,
    "",
    "## Executive Summary",
    "",
    `- Total Findings: ${counts.total_findings} (App: ${counts.app_findings}, Infra: ${counts.infra_findings})`,
    `- Severity Counts: critical=${counts.counts_by_severity.critical}, high=${counts.counts_by_severity.high}, medium=${counts.counts_by_severity.medium}, low=${counts.counts_by_severity.low}, info=${counts.counts_by_severity.info}`,
    `- Status Counts: observed=${counts.counts_by_status.observed}, suspected=${counts.counts_by_status.suspected}, confirmed=${counts.counts_by_status.confirmed}, unresolved=${counts.counts_by_status.unresolved}, fixed_verified=${counts.counts_by_status.fixed_verified}`,
    `- Outcome Counts: fixed_verified=${counts.counts_by_outcome.fixed_verified}, unresolved=${counts.counts_by_outcome.unresolved}, partial=${counts.counts_by_outcome.partial}, not_applicable=${counts.counts_by_outcome.not_applicable}`,
    `- Required Checks: passed=${counts.required_checks_passed}, missing=${counts.required_checks_missing} (total required=${counts.required_checks})`,
    `- Coverage Gaps: ${counts.coverage_gaps_count}`,
    `- Missing Evidence Warnings: ${counts.missing_evidence_warnings_count}`,
    `- Execution History Events: ${counts.execution_history_count}`,
    "",
    "### Missing Evidence Warnings",
    "",
    ...(exec.missing_evidence_warnings.length > 0
      ? exec.missing_evidence_warnings.map((w) => `- ${escapeInline(w)}`)
      : ["- None"]),
    "",
    "### Coverage Gaps",
    "",
    ...(exec.coverage_gaps.length > 0
      ? exec.coverage_gaps.map((g) => `- ${escapeInline(g)}`)
      : ["- None"]),
    "",
    "## Repository Security",
    "",
    ...renderFindingsMarkdown(repo.findings),
    "### Coverage",
    "",
    ...renderCoverageMarkdown(repo.coverage),
    "",
    "### Limitations",
    "",
    ...(repo.limitations.length > 0
      ? repo.limitations.map((l) => `- ${escapeInline(l)}`)
      : ["- None"]),
    "",
    "## Infrastructure Security",
    "",
    ...renderFindingsMarkdown(infra.findings),
    "### Coverage",
    "",
    ...renderCoverageMarkdown(infra.coverage),
    "",
    "### Observations",
    "",
    ...(infra.observations.length > 0
      ? infra.observations.map(
          (o) =>
            `- ${escapeInline(o.id)} (${escapeInline(o.target_id)} / ${escapeInline(o.domain)}): ${escapeInline(o.summary)}`
        )
      : ["- None"]),
    "",
    "### Limitations",
    "",
    ...(infra.limitations.length > 0
      ? infra.limitations.map((l) => `- ${escapeInline(l)}`)
      : ["- None"]),
    "",
    "## Remediation & Verification",
    "",
    "### Proposals",
    "",
    ...(remediation.proposals.length > 0
      ? remediation.proposals.map((p) => {
          const inertTag = p.kind === "host_instruction" ? " (inert manual proposal)" : "";
          return `- ${escapeInline(p.id)} [${escapeInline(p.kind)}${inertTag}] digest=${escapeInline(p.artifact_digest)} component=${escapeInline(p.component)}: ${escapeInline(p.change_redacted)}`;
        })
      : ["- None"]),
    "",
    "### Reviews",
    "",
    ...(remediation.reviews.length > 0
      ? remediation.reviews.map(
          (r) =>
            `- digest=${escapeInline(r.artifact_digest)} verdict=${escapeInline(r.verdict)}: ${escapeInline(r.summary_redacted)}`
        )
      : ["- None"]),
    "",
    "### Checks",
    "",
    ...(remediation.checks.length > 0
      ? [
          "| ID | Digest | Required | Status | Reason |",
          "| --- | --- | --- | --- | --- |",
          ...remediation.checks.map(
            (c) =>
              `| ${escapeInline(c.id)} | ${escapeInline(c.artifact_digest)} | ${c.required ? "yes" : "no"} | ${escapeInline(c.status)} | ${escapeInline(c.reason ?? "")} |`
          ),
        ]
      : ["- None"]),
    "",
    "### Outcomes",
    "",
    ...(remediation.outcomes.length > 0
      ? remediation.outcomes.map(
          (o) =>
            `- ${escapeInline(o.finding_id)}: ${escapeInline(o.status)} - ${escapeInline(o.reason)}`
        )
      : ["- None"]),
    "",
    "## Execution History Appendix",
    "",
    ...(history.events.length > 0
      ? [
          "| Seq | At | Type | State | Agent | Summary |",
          "| --- | --- | --- | --- | --- | --- |",
          ...history.events.map(
            (ev) =>
              `| ${ev.seq} | ${escapeInline(ev.at)} | ${escapeInline(ev.type)} | ${escapeInline(ev.state)} | ${escapeInline(ev.agent_id ?? "system")} | ${escapeInline(ev.summary_redacted)} |`
          ),
        ]
      : ["- None"]),
    "",
  ];

  return {
    ok: true,
    format: "markdown",
    contentType: "text/markdown",
    filename: `conduit-report-${bundle.run_id}.md`,
    content: lines.join("\n"),
    counts,
  };
}
