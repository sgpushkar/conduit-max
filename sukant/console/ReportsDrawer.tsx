import React, { useMemo, useState } from "react";
import { ReportBundle, Severity, FindingStatus, FindingOutcome } from "./contracts";
import {
  buildExecutionHistoryAppendix,
  buildExecutiveSummaryReport,
  buildInfrastructureSecurityReport,
  buildRemediationVerificationReport,
  buildRepositorySecurityReport,
  computeReportCounts,
  ExportSuccess,
  ReportAuthContext,
  serializeReportJson,
  serializeReportMarkdown,
} from "./reports";

export interface ReportsDrawerProps {
  bundle: ReportBundle;
  authContext: ReportAuthContext;
  open?: boolean;
  onClose?: () => void;
  onExport?: (result: ExportSuccess) => void;
  authorizeExport?: () => Promise<boolean>;
}

type ReportTabId =
  | "executive_summary"
  | "repository_security"
  | "infrastructure_security"
  | "remediation_verification"
  | "execution_history";

const TAB_DEFS: readonly { id: ReportTabId; label: string }[] = [
  { id: "executive_summary", label: "Executive Summary" },
  { id: "repository_security", label: "Repository Security" },
  { id: "infrastructure_security", label: "Infrastructure Security" },
  { id: "remediation_verification", label: "Remediation & Verification" },
  { id: "execution_history", label: "Execution History" },
];

const SEVERITY_ORDER: readonly Severity[] = ["critical", "high", "medium", "low", "info"];
const STATUS_ORDER: readonly FindingStatus[] = [
  "observed",
  "suspected",
  "confirmed",
  "unresolved",
  "fixed_verified",
];
const OUTCOME_ORDER: readonly FindingOutcome["status"][] = [
  "fixed_verified",
  "unresolved",
  "partial",
  "not_applicable",
];

function severityBadgeStyle(severity: string): React.CSSProperties {
  if (severity === "critical" || severity === "high") {
    return { backgroundColor: "#450a0a", color: "#fca5a5", borderColor: "#991b1b" };
  }
  if (severity === "medium") {
    return { backgroundColor: "#451a03", color: "#fcd34d", borderColor: "#92400e" };
  }
  return { backgroundColor: "#1e293b", color: "#cbd5e1", borderColor: "#475569" };
}

function statusBadgeStyle(status: string): React.CSSProperties {
  if (status === "fixed_verified" || status === "passed" || status === "approved") {
    return { backgroundColor: "#052e16", color: "#86efac", borderColor: "#166534" };
  }
  if (status === "unresolved" || status === "not_performed" || status === "unavailable" || status === "failed") {
    return { backgroundColor: "#450a0a", color: "#fca5a5", borderColor: "#991b1b" };
  }
  if (status === "incomplete" || status === "partial" || status === "inconclusive") {
    return { backgroundColor: "#451a03", color: "#fcd34d", borderColor: "#92400e" };
  }
  return { backgroundColor: "#1e293b", color: "#cbd5e1", borderColor: "#475569" };
}

function badgeBase(): React.CSSProperties {
  return {
    display: "inline-block",
    padding: "2px 8px",
    fontSize: "11px",
    fontWeight: 600,
    borderRadius: "9999px",
    borderWidth: "1px",
    borderStyle: "solid",
    borderColor: "#334155",
  };
}

function cardStyle(): React.CSSProperties {
  return {
    backgroundColor: "#020617",
    borderWidth: "1px",
    borderStyle: "solid",
    borderColor: "#334155",
    borderRadius: "8px",
    padding: "12px",
  };
}

function triggerDownload(result: ExportSuccess): void {
  if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") return;
  const blob = new Blob([result.content], { type: result.contentType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = result.filename;
  anchor.rel = "noopener";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export default function ReportsDrawer({
  bundle,
  authContext,
  open = true,
  onClose,
  onExport,
  authorizeExport,
}: ReportsDrawerProps) {
  const [activeTab, setActiveTab] = useState<ReportTabId>("executive_summary");
  const [exportStatus, setExportStatus] = useState<{
    kind: "idle" | "success" | "denied";
    message: string;
    reason?: string;
  }>({ kind: "idle", message: "" });

  const counts = useMemo(() => computeReportCounts(bundle), [bundle]);
  const exec = useMemo(() => buildExecutiveSummaryReport(bundle), [bundle]);
  const repo = useMemo(() => buildRepositorySecurityReport(bundle), [bundle]);
  const infra = useMemo(() => buildInfrastructureSecurityReport(bundle), [bundle]);
  const remediation = useMemo(() => buildRemediationVerificationReport(bundle), [bundle]);
  const history = useMemo(() => buildExecutionHistoryAppendix(bundle), [bundle]);

  if (!open) return null;

  const handleExport = async (format: "json" | "markdown") => {
    if (authorizeExport && !(await authorizeExport().catch(() => false))) {
      setExportStatus({kind: "denied", message: "The session or report changed. Reload the run."});
      return;
    }
    const result =
      format === "json"
        ? serializeReportJson(bundle, authContext)
        : serializeReportMarkdown(bundle, authContext);

    if (!result.ok) {
      setExportStatus({
        kind: "denied",
        message: result.message,
        reason: result.reason,
      });
      return;
    }

    setExportStatus({
      kind: "success",
      message: `Exported ${result.filename} (${result.format.toUpperCase()}).`,
    });

    if (onExport) {
      onExport(result);
    } else {
      triggerDownload(result);
    }
  };

  return (
    <section
      id="reports-drawer"
      aria-label="Reports and exports"
      style={{
        backgroundColor: "#0f172a",
        color: "#e2e8f0",
        borderWidth: "1px",
        borderStyle: "solid",
        borderColor: "#334155",
        borderRadius: "10px",
        padding: "16px",
        fontFamily: "system-ui, -apple-system, sans-serif",
      }}
    >
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-start",
          gap: "12px",
          flexWrap: "wrap",
          marginBottom: "14px",
        }}
      >
        <div>
          <h2 style={{ margin: 0, fontSize: "18px", fontWeight: 700, color: "#f8fafc" }}>
            Reports &amp; Exports
          </h2>
          <p style={{ margin: "4px 0 0", fontSize: "12px", color: "#94a3b8" }}>
            Run <strong>{bundle.run_id}</strong> &middot; Repo <strong>{bundle.scope.repo_id}</strong>
            {bundle.scope.target_id ? ` · Target ${bundle.scope.target_id}` : ""} &middot; Schema{" "}
            <strong>{bundle.schema_version}</strong>
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
          <button
            id="export-json-btn"
            name="export_json"
            type="button"
            onClick={() => handleExport("json")}
            style={{
              backgroundColor: "#1e293b",
              color: "#e2e8f0",
              borderWidth: "1px",
              borderStyle: "solid",
              borderColor: "#475569",
              borderRadius: "6px",
              padding: "6px 12px",
              fontSize: "12px",
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            Export JSON
          </button>
          <button
            id="export-markdown-btn"
            name="export_markdown"
            type="button"
            onClick={() => handleExport("markdown")}
            style={{
              backgroundColor: "#1d4ed8",
              color: "#f8fafc",
              borderWidth: "1px",
              borderStyle: "solid",
              borderColor: "#3b82f6",
              borderRadius: "6px",
              padding: "6px 12px",
              fontSize: "12px",
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            Export Markdown
          </button>
          {onClose && (
            <button
              id="reports-drawer-close"
              name="close_reports"
              type="button"
              aria-label="Close reports drawer"
              onClick={onClose}
              style={{
                backgroundColor: "transparent",
                color: "#94a3b8",
                borderWidth: "1px",
                borderStyle: "solid",
                borderColor: "#334155",
                borderRadius: "6px",
                padding: "6px 10px",
                fontSize: "12px",
                cursor: "pointer",
              }}
            >
              Close
            </button>
          )}
        </div>
      </header>

      {exportStatus.kind === "denied" && (
        <div
          id="export-denial-alert"
          role="alert"
          style={{
            backgroundColor: "#450a0a",
            color: "#fecaca",
            borderWidth: "1px",
            borderStyle: "solid",
            borderColor: "#b91c1c",
            borderRadius: "8px",
            padding: "10px 12px",
            fontSize: "13px",
            marginBottom: "14px",
          }}
        >
          <strong>Export blocked:</strong> {exportStatus.message}
        </div>
      )}

      {exportStatus.kind === "success" && (
        <div
          id="export-success-status"
          role="status"
          style={{
            backgroundColor: "#052e16",
            color: "#bbf7d0",
            borderWidth: "1px",
            borderStyle: "solid",
            borderColor: "#15803d",
            borderRadius: "8px",
            padding: "10px 12px",
            fontSize: "13px",
            marginBottom: "14px",
          }}
        >
          {exportStatus.message}
        </div>
      )}

      {/* Canonical Counts Summary Strip */}
      <div
        aria-label="Report summary counts"
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))",
          gap: "8px",
          marginBottom: "14px",
        }}
      >
        <div style={cardStyle()}>
          <div style={{ fontSize: "11px", color: "#94a3b8" }}>Total Findings</div>
          <div data-testid="count-total-findings" style={{ fontSize: "20px", fontWeight: 700 }}>
            {counts.total_findings}
          </div>
        </div>
        <div style={cardStyle()}>
          <div style={{ fontSize: "11px", color: "#94a3b8" }}>Unresolved Outcomes</div>
          <div data-testid="count-outcome-unresolved" style={{ fontSize: "20px", fontWeight: 700, color: "#fca5a5" }}>
            {counts.counts_by_outcome.unresolved}
          </div>
        </div>
        <div style={cardStyle()}>
          <div style={{ fontSize: "11px", color: "#94a3b8" }}>Req. Checks Passed</div>
          <div data-testid="count-req-checks-passed" style={{ fontSize: "20px", fontWeight: 700, color: "#86efac" }}>
            {counts.required_checks_passed}
          </div>
        </div>
        <div style={cardStyle()}>
          <div style={{ fontSize: "11px", color: "#94a3b8" }}>Req. Checks Missing</div>
          <div data-testid="count-req-checks-missing" style={{ fontSize: "20px", fontWeight: 700, color: "#fcd34d" }}>
            {counts.required_checks_missing}
          </div>
        </div>
        <div style={cardStyle()}>
          <div style={{ fontSize: "11px", color: "#94a3b8" }}>Coverage Gaps</div>
          <div data-testid="count-coverage-gaps" style={{ fontSize: "20px", fontWeight: 700 }}>
            {counts.coverage_gaps_count}
          </div>
        </div>
        <div style={cardStyle()}>
          <div style={{ fontSize: "11px", color: "#94a3b8" }}>Evidence Warnings</div>
          <div data-testid="count-evidence-warnings" style={{ fontSize: "20px", fontWeight: 700, color: "#fcd34d" }}>
            {counts.missing_evidence_warnings_count}
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div
        role="tablist"
        aria-label="Report sections"
        style={{
          display: "flex",
          gap: "6px",
          flexWrap: "wrap",
          borderBottomWidth: "1px",
          borderBottomStyle: "solid",
          borderBottomColor: "#334155",
          paddingBottom: "8px",
          marginBottom: "14px",
        }}
      >
        {TAB_DEFS.map((tab) => {
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              id={`report-tab-${tab.id}`}
              role="tab"
              type="button"
              aria-selected={selected}
              aria-controls={`report-panel-${tab.id}`}
              onClick={() => setActiveTab(tab.id)}
              style={{
                backgroundColor: selected ? "#1e293b" : "transparent",
                color: selected ? "#f8fafc" : "#94a3b8",
                borderWidth: "1px",
                borderStyle: "solid",
                borderColor: selected ? "#64748b" : "#334155",
                borderRadius: "6px",
                padding: "6px 10px",
                fontSize: "12px",
                fontWeight: selected ? 600 : 500,
                cursor: "pointer",
              }}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* Tab Panels */}
      {activeTab === "executive_summary" && (
        <div
          id="report-panel-executive_summary"
          role="tabpanel"
          aria-labelledby="report-tab-executive_summary"
          style={{ display: "flex", flexDirection: "column", gap: "12px" }}
        >
          <div style={cardStyle()}>
            <h3 style={{ margin: "0 0 8px", fontSize: "14px" }}>Overall Risk &amp; Breakdown</h3>
            <p style={{ margin: "0 0 8px", fontSize: "13px" }}>
              Overall Risk:{" "}
              <span style={{ ...badgeBase(), ...severityBadgeStyle(exec.overall_risk) }}>
                {exec.overall_risk}
              </span>
            </p>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginBottom: "8px" }}>
              {SEVERITY_ORDER.map((sev) => (
                <span
                  key={sev}
                  data-testid={`count-severity-${sev}`}
                  style={{ ...badgeBase(), ...severityBadgeStyle(sev) }}
                >
                  {sev}: {counts.counts_by_severity[sev]}
                </span>
              ))}
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginBottom: "8px" }}>
              {STATUS_ORDER.map((st) => (
                <span
                  key={st}
                  data-testid={`count-status-${st}`}
                  style={{ ...badgeBase(), ...statusBadgeStyle(st) }}
                >
                  {st}: {counts.counts_by_status[st]}
                </span>
              ))}
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              {OUTCOME_ORDER.map((out) => (
                <span
                  key={out}
                  data-testid={`badge-outcome-${out}`}
                  style={{ ...badgeBase(), ...statusBadgeStyle(out) }}
                >
                  outcome {out}: {counts.counts_by_outcome[out]}
                </span>
              ))}
            </div>
          </div>

          <div
            aria-label="Missing evidence warnings"
            style={{
              backgroundColor: "#291802",
              borderWidth: "1px",
              borderStyle: "solid",
              borderColor: "#92400e",
              borderRadius: "8px",
              padding: "12px",
            }}
          >
            <h3 style={{ margin: "0 0 6px", fontSize: "14px", color: "#fde68a" }}>
              Missing Evidence Warnings ({counts.missing_evidence_warnings_count})
            </h3>
            {exec.missing_evidence_warnings.length === 0 ? (
              <p style={{ margin: 0, fontSize: "13px", color: "#cbd5e1" }}>None.</p>
            ) : (
              <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13px", color: "#fef3c7" }}>
                {exec.missing_evidence_warnings.map((w, idx) => (
                  <li key={idx} style={{ marginBottom: "4px" }}>
                    {w}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div style={cardStyle()} aria-label="Coverage gaps">
            <h3 style={{ margin: "0 0 6px", fontSize: "14px", color: "#e2e8f0" }}>
              Coverage Gaps ({counts.coverage_gaps_count})
            </h3>
            {exec.coverage_gaps.length === 0 ? (
              <p style={{ margin: 0, fontSize: "13px", color: "#94a3b8" }}>None.</p>
            ) : (
              <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13px", color: "#cbd5e1" }}>
                {exec.coverage_gaps.map((g, idx) => (
                  <li key={idx} style={{ marginBottom: "4px" }}>
                    {g}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}

      {activeTab === "repository_security" && (
        <div
          id="report-panel-repository_security"
          role="tabpanel"
          aria-labelledby="report-tab-repository_security"
          style={{ display: "flex", flexDirection: "column", gap: "10px" }}
        >
          <p style={{ margin: 0, fontSize: "12px", color: "#94a3b8" }}>
            Repo {repo.repo_id} &middot; Base SHA {repo.base_sha} &middot; Findings: {repo.findings.length}
          </p>
          {repo.findings.map((f) => (
            <div key={f.id} style={cardStyle()}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
                <strong style={{ fontSize: "13px" }}>
                  {f.id}: {f.title}
                </strong>
                <div style={{ display: "flex", gap: "6px" }}>
                  <span style={{ ...badgeBase(), ...severityBadgeStyle(f.severity) }}>{f.severity}</span>
                  <span style={{ ...badgeBase(), ...statusBadgeStyle(f.status) }}>{f.status}</span>
                </div>
              </div>
              <p style={{ margin: "6px 0", fontSize: "12px", color: "#cbd5e1" }}>{f.description}</p>
              <p style={{ margin: 0, fontSize: "11px", color: "#94a3b8" }}>
                {f.affected_resource.locator}
                {f.affected_resource.line ? `:${f.affected_resource.line}` : ""} &middot; Rule: {f.rule}
              </p>
            </div>
          ))}
          <div style={cardStyle()}>
            <h3 style={{ margin: "0 0 6px", fontSize: "13px" }}>Coverage</h3>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "12px", color: "#cbd5e1" }}>
              {repo.coverage.map((c, idx) => (
                <li key={idx}>
                  {c.domain} ({c.tool}): <strong>{c.status}</strong>
                  {c.expected_count !== undefined && c.inspected_count !== undefined
                    ? ` (${c.inspected_count}/${c.expected_count})`
                    : ""}
                  {c.reason ? ` - ${c.reason}` : ""}
                </li>
              ))}
            </ul>
          </div>
          {repo.limitations.length > 0 && (
            <div style={cardStyle()}>
              <h3 style={{ margin: "0 0 6px", fontSize: "13px" }}>Limitations</h3>
              <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "12px", color: "#cbd5e1" }}>
                {repo.limitations.map((l, idx) => (
                  <li key={idx}>{l}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {activeTab === "infrastructure_security" && (
        <div
          id="report-panel-infrastructure_security"
          role="tabpanel"
          aria-labelledby="report-tab-infrastructure_security"
          style={{ display: "flex", flexDirection: "column", gap: "10px" }}
        >
          <p style={{ margin: 0, fontSize: "12px", color: "#94a3b8" }}>
            Target {infra.target_id ?? "none"} &middot; Findings: {infra.findings.length}
          </p>
          {infra.findings.map((f) => (
            <div key={f.id} style={cardStyle()}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
                <strong style={{ fontSize: "13px" }}>
                  {f.id}: {f.title}
                </strong>
                <div style={{ display: "flex", gap: "6px" }}>
                  <span style={{ ...badgeBase(), ...severityBadgeStyle(f.severity) }}>{f.severity}</span>
                  <span style={{ ...badgeBase(), ...statusBadgeStyle(f.status) }}>{f.status}</span>
                </div>
              </div>
              <p style={{ margin: "6px 0", fontSize: "12px", color: "#cbd5e1" }}>{f.description}</p>
              <p style={{ margin: 0, fontSize: "11px", color: "#94a3b8" }}>
                Resource: {f.affected_resource.locator}
              </p>
            </div>
          ))}
          <div style={cardStyle()}>
            <h3 style={{ margin: "0 0 6px", fontSize: "13px" }}>Coverage</h3>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "12px", color: "#cbd5e1" }}>
              {infra.coverage.map((c, idx) => (
                <li key={idx}>
                  {c.domain} ({c.tool}): <strong>{c.status}</strong>
                  {c.reason ? ` - ${c.reason}` : ""}
                </li>
              ))}
            </ul>
          </div>
          {infra.observations.length > 0 && (
            <div style={cardStyle()}>
              <h3 style={{ margin: "0 0 6px", fontSize: "13px" }}>Observations</h3>
              <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "12px", color: "#cbd5e1" }}>
                {infra.observations.map((o) => (
                  <li key={o.id}>
                    <strong>{o.id}</strong> ({o.domain}): {o.summary}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {activeTab === "remediation_verification" && (
        <div
          id="report-panel-remediation_verification"
          role="tabpanel"
          aria-labelledby="report-tab-remediation_verification"
          style={{ display: "flex", flexDirection: "column", gap: "10px" }}
        >
          <div style={cardStyle()}>
            <h3 style={{ margin: "0 0 6px", fontSize: "13px" }}>
              Proposals ({remediation.proposals.length})
            </h3>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "12px", color: "#cbd5e1" }}>
              {remediation.proposals.map((p) => (
                <li key={p.id} style={{ marginBottom: "6px" }}>
                  <strong>{p.id}</strong>{" "}
                  <span style={{ ...badgeBase() }}>{p.kind}</span>
                  {p.kind === "host_instruction" && (
                    <span
                      style={{
                        ...badgeBase(),
                        marginLeft: "6px",
                        backgroundColor: "#1e293b",
                        color: "#fcd34d",
                        borderColor: "#92400e",
                      }}
                    >
                      inert manual proposal
                    </span>
                  )}{" "}
                  (digest: {p.artifact_digest}) &mdash; {p.change_redacted}
                </li>
              ))}
            </ul>
          </div>

          <div style={cardStyle()}>
            <h3 style={{ margin: "0 0 6px", fontSize: "13px" }}>
              Reviews ({remediation.reviews.length})
            </h3>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "12px", color: "#cbd5e1" }}>
              {remediation.reviews.map((r, idx) => (
                <li key={idx} style={{ marginBottom: "4px" }}>
                  digest <strong>{r.artifact_digest}</strong>:{" "}
                  <span style={{ ...badgeBase(), ...statusBadgeStyle(r.verdict) }}>{r.verdict}</span>{" "}
                  &mdash; {r.summary_redacted}
                </li>
              ))}
            </ul>
          </div>

          <div style={cardStyle()}>
            <h3 style={{ margin: "0 0 6px", fontSize: "13px" }}>
              Verification Checks (Required passed: {remediation.required_checks_passed}, missing:{" "}
              {remediation.required_checks_missing})
            </h3>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "12px", color: "#cbd5e1" }}>
              {remediation.checks.map((c) => (
                <li key={c.id} style={{ marginBottom: "4px" }}>
                  <strong>{c.id}</strong> (digest: {c.artifact_digest},{" "}
                  {c.required ? "required" : "optional"}):{" "}
                  <span style={{ ...badgeBase(), ...statusBadgeStyle(c.status) }}>{c.status}</span>
                  {c.reason ? ` — ${c.reason}` : ""}
                </li>
              ))}
            </ul>
          </div>

          <div style={cardStyle()}>
            <h3 style={{ margin: "0 0 6px", fontSize: "13px" }}>Outcomes</h3>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "12px", color: "#cbd5e1" }}>
              {remediation.outcomes.map((o) => (
                <li key={o.finding_id} style={{ marginBottom: "4px" }}>
                  <strong>{o.finding_id}</strong>:{" "}
                  <span style={{ ...badgeBase(), ...statusBadgeStyle(o.status) }}>{o.status}</span>{" "}
                  &mdash; {o.reason}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {activeTab === "execution_history" && (
        <div
          id="report-panel-execution_history"
          role="tabpanel"
          aria-labelledby="report-tab-execution_history"
          style={cardStyle()}
        >
          <h3 style={{ margin: "0 0 8px", fontSize: "13px" }}>
            Execution History Appendix ({history.events.length} events)
          </h3>
          <ol style={{ margin: 0, paddingLeft: "20px", fontSize: "12px", color: "#cbd5e1" }}>
            {history.events.map((ev) => (
              <li key={`${ev.seq}-${ev.at}`} style={{ marginBottom: "6px" }}>
                <strong>#{ev.seq}</strong> [{ev.at}] ({ev.type} &middot; {ev.state}
                {ev.agent_id ? ` · ${ev.agent_id}` : ""}): {ev.summary_redacted}
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}
