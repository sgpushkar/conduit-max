import React, { useId, useMemo, useState } from "react";
import {
  Coverage,
  EvidenceRef,
  Finding,
  Proposal,
  RepoContext,
  Review,
  ReviewVerdict,
} from "./contracts";

export interface PatchAttempt {
  attempt: number;
  artifact_digest: string;
  label?: string;
  is_current?: boolean;
  review?: Review;
}

export interface ExportPayload {
  schema_version: string;
  run_id: string;
  attempt: number;
  artifact_digest: string;
  exported_kind: "repo_patch" | "host_instruction";
  inert_export_only: boolean;
  proposals: Proposal[];
}

export interface EvidencePanelProps {
  runId: string;
  schemaVersion?: string;
  repoContext: RepoContext;
  coverage: Coverage[];
  findings: Finding[];
  proposals: Proposal[];
  reviews: Review[];
  attempts?: PatchAttempt[];
  authorizeExport?: () => Promise<boolean>;
  initialAttemptDigest?: string;
  onCopyProposal?: (payload: ExportPayload, serialized: string) => Promise<void> | void;
  onDownloadProposal?: (payload: ExportPayload, filename: string, serialized: string) => void;
}

const VERDICT_STYLE: Record<ReviewVerdict, { bg: string; color: string; border: string }> = {
  approved: { bg: "#065f46", color: "#ecfdf5", border: "#059669" },
  changes_requested: { bg: "#78350f", color: "#fef3c7", border: "#d97706" },
  rejected: { bg: "#7f1d1d", color: "#fee2e2", border: "#dc2626" },
};

export function buildAttemptExportPayload(params: {
  schemaVersion: string;
  runId: string;
  attempt: number;
  artifactDigest: string;
  kind: "repo_patch" | "host_instruction";
  proposals: Proposal[];
}): ExportPayload {
  const boundProposals = params.proposals.filter(
    (p) => p.kind === params.kind && p.artifact_digest === params.artifactDigest
  );
  return {
    schema_version: params.schemaVersion,
    run_id: params.runId,
    attempt: params.attempt,
    artifact_digest: params.artifactDigest,
    exported_kind: params.kind,
    inert_export_only: params.kind === "host_instruction",
    proposals: boundProposals,
  };
}

function EvidenceChips({ refs }: { refs: EvidenceRef[] }) {
  if (refs.length === 0) {
    return <span style={{ fontSize: 11, color: "#94a3b8" }}>No evidence refs</span>;
  }
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
      {refs.map((ev) => (
        <span
          key={ev.id}
          title={ev.excerpt_redacted}
          style={{
            fontSize: 11,
            padding: "2px 6px",
            borderRadius: 6,
            background: "#1e293b",
            color: "#cbd5e1",
            border: "1px solid #334155",
          }}
        >
          <code>{ev.id}</code> · {ev.source_agent}
        </span>
      ))}
    </div>
  );
}

function defaultDownloadJson(filename: string, serialized: string) {
  if (typeof document === "undefined" || typeof URL === "undefined" || !URL.createObjectURL) {
    return;
  }
  const blob = new Blob([serialized], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export default function EvidencePanel({
  runId,
  schemaVersion = "1.0.0",
  repoContext,
  coverage,
  findings,
  proposals,
  reviews,
  attempts,
  authorizeExport,
  initialAttemptDigest,
  onCopyProposal,
  onDownloadProposal,
}: EvidencePanelProps) {
  const attemptSelectId = useId();
  const [exportStatus, setExportStatus] = useState<string>("");

  const normalizedAttempts = useMemo<PatchAttempt[]>(() => {
    if (attempts && attempts.length > 0) {
      return attempts;
    }
    const digests = Array.from(
      new Set([
        ...reviews.map((r) => r.artifact_digest),
        ...proposals.map((p) => p.artifact_digest),
      ])
    );
    return digests.map((digest, index) => ({
      attempt: index,
      artifact_digest: digest,
      label: `Attempt ${index} (${digest})`,
      is_current: index === digests.length - 1,
      review: reviews.find((r) => r.artifact_digest === digest),
    }));
  }, [attempts, reviews, proposals]);

  const defaultDigest = useMemo(() => {
    if (initialAttemptDigest) return initialAttemptDigest;
    const current = normalizedAttempts.find((a) => a.is_current);
    return current?.artifact_digest ?? normalizedAttempts[normalizedAttempts.length - 1]?.artifact_digest ?? "";
  }, [initialAttemptDigest, normalizedAttempts]);

  const [selectedDigest, setSelectedDigest] = useState<string>(defaultDigest);

  const displayedAttempt =
    normalizedAttempts.find((a) => a.artifact_digest === selectedDigest) ??
    normalizedAttempts[0] ?? {
      attempt: 0,
      artifact_digest: selectedDigest,
      label: selectedDigest || "none",
    };

  const displayedReview =
    displayedAttempt.review ??
    reviews.find((r) => r.artifact_digest === displayedAttempt.artifact_digest);

  const displayedRepoPatches = proposals.filter(
    (p) => p.kind === "repo_patch" && p.artifact_digest === displayedAttempt.artifact_digest
  );
  const displayedHostProposals = proposals.filter(
    (p) => p.kind === "host_instruction" && p.artifact_digest === displayedAttempt.artifact_digest
  );

  const allowExport = async () => {
    if (!authorizeExport) return true;
    try {
      if (await authorizeExport()) return true;
    } catch {
      // A failed check must leave the clipboard and filesystem untouched.
    }
    setExportStatus("Export blocked. Refresh the report and check your session.");
    return false;
  };

  const handleCopy = async (kind: "repo_patch" | "host_instruction") => {
    if (authorizeExport && !(await allowExport())) return;
    const payload = buildAttemptExportPayload({
      schemaVersion,
      runId,
      attempt: displayedAttempt.attempt,
      artifactDigest: displayedAttempt.artifact_digest,
      kind,
      proposals,
    });
    const serialized = JSON.stringify(payload, null, 2);
    try {
      if (onCopyProposal) {
        await onCopyProposal(payload, serialized);
      } else if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(serialized);
      } else {
        throw new Error("Clipboard unavailable");
      }
      setExportStatus(
        `Copied ${kind} export bound to attempt ${displayedAttempt.attempt} (digest ${displayedAttempt.artifact_digest}).`
      );
    } catch {
      setExportStatus(`Copy failed for ${kind} export. Clipboard unavailable or permission denied.`);
    }
  };

  const handleDownload = async (kind: "repo_patch" | "host_instruction") => {
    if (authorizeExport && !(await allowExport())) return;
    const payload = buildAttemptExportPayload({
      schemaVersion,
      runId,
      attempt: displayedAttempt.attempt,
      artifactDigest: displayedAttempt.artifact_digest,
      kind,
      proposals,
    });
    const serialized = JSON.stringify(payload, null, 2);
    const filename = `${runId}-${kind}-attempt-${displayedAttempt.attempt}-${displayedAttempt.artifact_digest}.json`;
    if (onDownloadProposal) {
      onDownloadProposal(payload, filename, serialized);
    } else {
      defaultDownloadJson(filename, serialized);
    }
    setExportStatus(
      `Downloaded ${filename} bound to attempt ${displayedAttempt.attempt} (digest ${displayedAttempt.artifact_digest}).`
    );
  };

  return (
    <section
      aria-label="Evidence and Proposals Panel"
      style={{
        border: "1px solid #334155",
        borderRadius: 10,
        padding: 16,
        background: "#0f172a",
        color: "#e2e8f0",
        display: "flex",
        flexDirection: "column",
        gap: 18,
      }}
    >
      <header>
        <h3 style={{ margin: 0, fontSize: 16 }}>Findings, Evidence & Proposals</h3>
        <p style={{ margin: "4px 0 0", fontSize: 12, color: "#94a3b8" }}>
          Run <code>{runId}</code> · Schema <code>{schemaVersion}</code> · Base SHA{" "}
          <code>{repoContext.base_sha}</code>
        </p>
      </header>

      {/* Repo Context */}
      <section
        aria-label="Repository Context"
        style={{
          border: "1px solid #334155",
          borderRadius: 8,
          padding: 12,
          background: "#020617",
          display: "flex",
          flexDirection: "column",
          gap: 8,
        }}
      >
        <h4 style={{ margin: 0, fontSize: 14 }}>RepoContext — {repoContext.repo_id} ({repoContext.ref})</h4>
        <dl
          style={{
            margin: 0,
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
            gap: 8,
            fontSize: 12,
          }}
        >
          <div>
            <dt style={{ color: "#94a3b8", fontSize: 11 }}>Languages</dt>
            <dd style={{ margin: "2px 0 0" }}>{repoContext.languages.join(", ") || "not reported"}</dd>
          </div>
          <div>
            <dt style={{ color: "#94a3b8", fontSize: 11 }}>Frameworks</dt>
            <dd style={{ margin: "2px 0 0" }}>{repoContext.frameworks.join(", ") || "not reported"}</dd>
          </div>
          <div>
            <dt style={{ color: "#94a3b8", fontSize: 11 }}>Manifests</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.manifests.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "#94a3b8", fontSize: 11 }}>Entry Points</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.entry_points.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "#94a3b8", fontSize: 11 }}>Routes</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.routes.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "#94a3b8", fontSize: 11 }}>Declared Ports</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.declared_ports.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "#94a3b8", fontSize: 11 }}>Configs</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.configs.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "#94a3b8", fontSize: 11 }}>Test Roots</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.test_roots.join(", ") || "not reported"}</code></dd>
          </div>
        </dl>
      </section>

      {/* Coverage */}
      <section aria-label="Coverage" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <h4 style={{ margin: 0, fontSize: 14 }}>Coverage & Explicit Gaps</h4>
        <div style={{ overflowX: "auto" }}>
          <table
            aria-label="Coverage table"
            style={{
              width: "100%",
              borderCollapse: "collapse",
              fontSize: 12,
              background: "#020617",
              border: "1px solid #334155",
            }}
          >
            <thead>
              <tr style={{ background: "#1e293b", textAlign: "left" }}>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Domain</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Tool</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Status</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Counts</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Gap Reason</th>
              </tr>
            </thead>
            <tbody>
              {coverage.map((c, idx) => {
                const isGap = c.status !== "completed";
                return (
                  <tr key={`${c.domain}-${c.tool}-${idx}`} style={{ borderBottom: "1px solid #1e293b" }}>
                    <td style={{ padding: "8px 10px" }}><code>{c.domain}</code></td>
                    <td style={{ padding: "8px 10px" }}>
                      {c.tool}{c.version ? ` v${c.version}` : ""}
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      <strong>{c.status}</strong>
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      {c.inspected_count !== undefined && c.expected_count !== undefined
                        ? `${c.inspected_count} / ${c.expected_count}`
                        : "unavailable"}
                    </td>
                    <td style={{ padding: "8px 10px", color: isGap ? "#fde68a" : "#94a3b8" }}>
                      {c.reason ?? (isGap ? "Coverage gap reason not provided." : "—")}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Findings */}
      <section aria-label="Findings" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <h4 style={{ margin: 0, fontSize: 14 }}>Findings ({findings.length})</h4>
        {findings.length === 0 ? (
          <p style={{ margin: 0, fontSize: 13, color: "#94a3b8" }}>No findings reported.</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {findings.map((finding) => (
              <article
                key={finding.id}
                data-testid={`finding-${finding.id}`}
                style={{
                  border: "1px solid #334155",
                  borderRadius: 8,
                  padding: 12,
                  background: "#020617",
                  display: "flex",
                  flexDirection: "column",
                  gap: 6,
                }}
              >
                <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}>
                  <div style={{ fontSize: 13 }}>
                    <strong>{finding.title}</strong> · <code>{finding.id}</code> · layer:{" "}
                    <strong>{finding.layer}</strong>
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6, fontSize: 11 }}>
                    <span
                      data-testid={`finding-severity-${finding.id}`}
                      style={{
                        padding: "2px 8px",
                        borderRadius: 999,
                        background: "#1e293b",
                        color: "#f8fafc",
                        border: "1px solid #475569",
                      }}
                    >
                      severity: <strong>{finding.severity}</strong>
                    </span>
                    <span
                      data-testid={`finding-confidence-${finding.id}`}
                      style={{
                        padding: "2px 8px",
                        borderRadius: 999,
                        background: "#0f172a",
                        color: "#cbd5e1",
                        border: "1px solid #334155",
                      }}
                    >
                      confidence: <strong>{finding.confidence}</strong>
                    </span>
                    <span
                      data-testid={`finding-status-${finding.id}`}
                      style={{
                        padding: "2px 8px",
                        borderRadius: 999,
                        background: "#1e293b",
                        color: "#e2e8f0",
                        border: "1px solid #334155",
                      }}
                    >
                      status: <strong>{finding.status}</strong>
                    </span>
                  </div>
                </div>

                <p style={{ margin: 0, fontSize: 12, color: "#cbd5e1" }}>{finding.description}</p>
                <div style={{ fontSize: 12, color: "#94a3b8" }}>
                  Affected resource: <code>{finding.affected_resource.kind}</code> ·{" "}
                  <code>{finding.affected_resource.locator}</code>
                  {finding.affected_resource.line !== undefined ? `:${finding.affected_resource.line}` : ""}
                  {" "}· rule: <code>{finding.rule}</code>
                </div>
                <div style={{ fontSize: 12 }}>
                  <strong>Impact:</strong> {finding.impact}
                </div>
                <div style={{ fontSize: 12 }}>
                  <strong>Remediation direction:</strong> {finding.remediation_direction}
                </div>
                <EvidenceChips refs={finding.evidence_refs} />
              </article>
            ))}
          </div>
        )}
      </section>

      {/* Attempts, Reviews & Proposals */}
      <section aria-label="Patch Attempts and Proposals" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
          <h4 style={{ margin: 0, fontSize: 14 }}>Patch Attempts, Independent Review & Proposals</h4>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <label htmlFor={attemptSelectId} style={{ fontSize: 12, color: "#cbd5e1" }}>
              Displayed attempt:
            </label>
            <select
              id={attemptSelectId}
              name="displayed_attempt"
              value={displayedAttempt.artifact_digest}
              onChange={(e) => {
                setSelectedDigest(e.target.value);
                setExportStatus("");
              }}
              style={{
                background: "#020617",
                color: "#e2e8f0",
                border: "1px solid #475569",
                borderRadius: 6,
                padding: "5px 8px",
                fontSize: 12,
              }}
            >
              {normalizedAttempts.map((att) => (
                <option key={att.artifact_digest} value={att.artifact_digest}>
                  {att.label ?? `Attempt ${att.attempt} (${att.artifact_digest})`}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div style={{ fontSize: 12, color: "#94a3b8" }}>
          Active export binding — Attempt: <strong data-testid="active-attempt-number">{displayedAttempt.attempt}</strong> ·
          Digest: <code data-testid="active-attempt-digest">{displayedAttempt.artifact_digest}</code>
        </div>

        {displayedReview ? (
          <div
            data-testid="displayed-review"
            style={{
              border: `1px solid ${VERDICT_STYLE[displayedReview.verdict].border}`,
              borderRadius: 8,
              padding: 12,
              background: "#020617",
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
              <strong style={{ fontSize: 13 }}>Independent Review Verdict:</strong>
              <span
                data-testid="displayed-review-verdict"
                style={{
                  fontSize: 11,
                  fontWeight: 600,
                  padding: "2px 8px",
                  borderRadius: 999,
                  background: VERDICT_STYLE[displayedReview.verdict].bg,
                  color: VERDICT_STYLE[displayedReview.verdict].color,
                  border: `1px solid ${VERDICT_STYLE[displayedReview.verdict].border}`,
                }}
              >
                {displayedReview.verdict}
              </span>
              <span style={{ fontSize: 11, color: "#94a3b8" }}>
                digest: <code>{displayedReview.artifact_digest}</code>
              </span>
            </div>
            <p style={{ margin: 0, fontSize: 12, color: "#cbd5e1" }}>{displayedReview.summary_redacted}</p>
            {displayedReview.issues.length > 0 && (
              <ul style={{ margin: "2px 0 0", paddingLeft: 18, fontSize: 12, color: "#fde68a" }}>
                {displayedReview.issues.map((issue, idx) => (
                  <li key={idx}>{issue}</li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <p style={{ margin: 0, fontSize: 12, color: "#94a3b8" }}>
            No review recorded for digest <code>{displayedAttempt.artifact_digest}</code>.
          </p>
        )}

        {/* Repo Patch Proposals */}
        <div
          style={{
            border: "1px solid #334155",
            borderRadius: 8,
            padding: 12,
            background: "#020617",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <h5 style={{ margin: 0, fontSize: 13 }}>Repository Patch Proposals (`repo_patch`)</h5>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                onClick={() => void handleCopy("repo_patch")}
                style={{
                  padding: "5px 10px",
                  borderRadius: 6,
                  border: "1px solid #475569",
                  background: "#1e293b",
                  color: "#e2e8f0",
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                Copy Patch JSON
              </button>
              <button
                type="button"
                onClick={() => handleDownload("repo_patch")}
                style={{
                  padding: "5px 10px",
                  borderRadius: 6,
                  border: "1px solid #3b82f6",
                  background: "#1e3a8a",
                  color: "#f8fafc",
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                Download Patch JSON
              </button>
            </div>
          </div>
          {displayedRepoPatches.length === 0 ? (
            <p style={{ margin: 0, fontSize: 12, color: "#94a3b8" }}>
              No repo_patch proposals bound to digest <code>{displayedAttempt.artifact_digest}</code>.
            </p>
          ) : (
            displayedRepoPatches.map((prop) => (
              <div
                key={prop.id}
                data-testid={`proposal-${prop.id}`}
                style={{ borderTop: "1px solid #1e293b", paddingTop: 8, fontSize: 12, display: "flex", flexDirection: "column", gap: 4 }}
              >
                <div>
                  <strong>{prop.id}</strong> · component: <code>{prop.component}</code> · digest:{" "}
                  <code>{prop.artifact_digest}</code> · status: <strong>{prop.status}</strong>
                </div>
                <div>{prop.change_redacted}</div>
                <div style={{ color: "#94a3b8" }}>
                  Impact: {prop.impact} · Risk: {prop.risk}
                </div>
                <EvidenceChips refs={prop.evidence_refs} />
              </div>
            ))
          )}
        </div>

        {/* Inert Host Instruction Proposals — EXPORT ONLY, NO HOST APPLY BUTTON */}
        <div
          aria-label="Inert Host Instruction Proposals"
          style={{
            border: "1px solid #b45309",
            borderRadius: 8,
            padding: 12,
            background: "#020617",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <div>
              <h5 style={{ margin: 0, fontSize: 13 }}>
                Inert Host Instructions (`host_instruction`) — Export-Only
              </h5>
              <p style={{ margin: "2px 0 0", fontSize: 11, color: "#fbbf24" }}>
                Inert operator instructions only. No host application or execution is supported in this console.
              </p>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                onClick={() => void handleCopy("host_instruction")}
                style={{
                  padding: "5px 10px",
                  borderRadius: 6,
                  border: "1px solid #475569",
                  background: "#1e293b",
                  color: "#e2e8f0",
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                Copy Host Instruction JSON
              </button>
              <button
                type="button"
                onClick={() => handleDownload("host_instruction")}
                style={{
                  padding: "5px 10px",
                  borderRadius: 6,
                  border: "1px solid #b45309",
                  background: "#451a03",
                  color: "#fef3c7",
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                Download Host Instruction JSON
              </button>
            </div>
          </div>

          {displayedHostProposals.length === 0 ? (
            <p style={{ margin: 0, fontSize: 12, color: "#94a3b8" }}>
              No host_instruction proposals bound to digest <code>{displayedAttempt.artifact_digest}</code>.
            </p>
          ) : (
            displayedHostProposals.map((prop) => (
              <div
                key={prop.id}
                data-testid={`proposal-${prop.id}`}
                style={{ borderTop: "1px solid #1e293b", paddingTop: 8, fontSize: 12, display: "flex", flexDirection: "column", gap: 4 }}
              >
                <div>
                  <strong>{prop.id}</strong> · component: <code>{prop.component}</code> · digest:{" "}
                  <code>{prop.artifact_digest}</code> · kind: <strong>{prop.kind}</strong>
                </div>
                <pre
                  style={{
                    margin: "4px 0",
                    padding: 8,
                    borderRadius: 6,
                    background: "#0f172a",
                    border: "1px solid #334155",
                    color: "#e2e8f0",
                    fontSize: 11,
                    whiteSpace: "pre-wrap",
                  }}
                >
                  {prop.change_redacted}
                </pre>
                <div style={{ color: "#cbd5e1" }}>
                  <strong>Pre-checks:</strong> {prop.pre_checks.join(" | ")}
                </div>
                <div style={{ color: "#cbd5e1" }}>
                  <strong>Rollback:</strong> {prop.rollback.join(" | ")}
                </div>
                <div style={{ color: "#cbd5e1" }}>
                  <strong>Manual verification:</strong> {prop.manual_verification.join(" | ")}
                </div>
                <EvidenceChips refs={prop.evidence_refs} />
              </div>
            ))
          )}
        </div>

        {exportStatus && (
          <div
            role="status"
            data-testid="export-status"
            style={{
              padding: 8,
              borderRadius: 6,
              background: "#064e3b",
              border: "1px solid #059669",
              color: "#ecfdf5",
              fontSize: 12,
            }}
          >
            {exportStatus}
          </div>
        )}
      </section>
    </section>
  );
}
