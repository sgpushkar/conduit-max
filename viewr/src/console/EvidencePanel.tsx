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
  approved: { bg: "var(--emerald-soft, rgba(74, 222, 155, 0.10))", color: "var(--emerald, #4ade9b)", border: "var(--emerald-border, rgba(74, 222, 155, 0.30))" },
  changes_requested: { bg: "var(--amber-soft, rgba(245, 192, 74, 0.10))", color: "var(--amber, #f5c04a)", border: "var(--amber-border, rgba(245, 192, 74, 0.30))" },
  rejected: { bg: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", color: "var(--crimson, #ff6b4a)", border: "var(--crimson-border, rgba(255, 107, 74, 0.30))" },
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
    return <span style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>No evidence refs</span>;
  }
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
      {refs.map((ev) => (
        <span
          key={ev.id}
          title={ev.excerpt_redacted}
          style={{
            fontSize: 12,
            padding: "2px 8px",
            borderRadius: 999,
            background: "var(--bg-card-hover, #1e0c0d)",
            color: "var(--fg-muted, #bfa3a1)",
            border: "1px solid var(--border-subtle, #341416)",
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
        border: "1px solid var(--border-subtle, #341416)",
        borderRadius: 18,
        padding: 16,
        background: "var(--bg-card, #170a0b)",
        color: "var(--fg-main, #f5e9e6)",
        display: "flex",
        flexDirection: "column",
        gap: 18,
      }}
    >
      <header>
        <h3 style={{ margin: 0, fontSize: 16 }}>Findings, Evidence & Proposals</h3>
        <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
          Run <code>{runId}</code> · Schema <code>{schemaVersion}</code> · Base SHA{" "}
          <code>{repoContext.base_sha}</code>
        </p>
      </header>

      {/* Repo Context */}
      <section
        aria-label="Repository Context"
        style={{
          border: "1px solid var(--border-subtle, #341416)",
          borderRadius: 12,
          padding: 12,
          background: "var(--bg-input, #0f0708)",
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
            <dt style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>Languages</dt>
            <dd style={{ margin: "2px 0 0" }}>{repoContext.languages.join(", ") || "not reported"}</dd>
          </div>
          <div>
            <dt style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>Frameworks</dt>
            <dd style={{ margin: "2px 0 0" }}>{repoContext.frameworks.join(", ") || "not reported"}</dd>
          </div>
          <div>
            <dt style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>Manifests</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.manifests.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>Entry Points</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.entry_points.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>Routes</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.routes.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>Declared Ports</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.declared_ports.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>Configs</dt>
            <dd style={{ margin: "2px 0 0" }}><code>{repoContext.configs.join(", ") || "not reported"}</code></dd>
          </div>
          <div>
            <dt style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>Test Roots</dt>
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
              background: "var(--bg-input, #0f0708)",
              border: "1px solid var(--border-subtle, #341416)",
            }}
          >
            <thead>
              <tr style={{ background: "var(--bg-card-hover, #1e0c0d)", textAlign: "left" }}>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Domain</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Tool</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Status</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Counts</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Gap Reason</th>
              </tr>
            </thead>
            <tbody>
              {coverage.map((c, idx) => {
                const isGap = c.status !== "completed";
                return (
                  <tr key={`${c.domain}-${c.tool}-${idx}`} style={{ borderBottom: "1px solid var(--border-subtle, #341416)" }}>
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
                    <td style={{ padding: "8px 10px", color: isGap ? "var(--amber, #f5c04a)" : "var(--fg-muted, #bfa3a1)" }}>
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
          <p style={{ margin: 0, fontSize: 13, color: "var(--fg-muted, #bfa3a1)" }}>No findings reported.</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {findings.map((finding) => (
              <article
                key={finding.id}
                data-testid={`finding-${finding.id}`}
                style={{
                  border: "1px solid var(--border-subtle, #341416)",
                  borderRadius: 12,
                  padding: 12,
                  background: "var(--bg-input, #0f0708)",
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
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6, fontSize: 12 }}>
                    <span
                      data-testid={`finding-severity-${finding.id}`}
                      style={{
                        padding: "2px 8px",
                        borderRadius: 999,
                        background: "var(--bg-card-hover, #1e0c0d)",
                        color: "var(--fg-main, #f5e9e6)",
                        border: "1px solid var(--border-hover, #551a1e)",
                      }}
                    >
                      severity: <strong>{finding.severity}</strong>
                    </span>
                    <span
                      data-testid={`finding-confidence-${finding.id}`}
                      style={{
                        padding: "2px 8px",
                        borderRadius: 999,
                        background: "var(--bg-card, #170a0b)",
                        color: "var(--fg-muted, #bfa3a1)",
                        border: "1px solid var(--border-subtle, #341416)",
                      }}
                    >
                      confidence: <strong>{finding.confidence}</strong>
                    </span>
                    <span
                      data-testid={`finding-status-${finding.id}`}
                      style={{
                        padding: "2px 8px",
                        borderRadius: 999,
                        background: "var(--bg-card-hover, #1e0c0d)",
                        color: "var(--fg-main, #f5e9e6)",
                        border: "1px solid var(--border-subtle, #341416)",
                      }}
                    >
                      status: <strong>{finding.status}</strong>
                    </span>
                  </div>
                </div>

                <p style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>{finding.description}</p>
                <div style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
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
            <label htmlFor={attemptSelectId} style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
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
                background: "var(--bg-input, #0f0708)",
                color: "var(--fg-main, #f5e9e6)",
                border: "1px solid var(--border-subtle, #341416)",
                borderRadius: 12,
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

        <div style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
          Active export binding — Attempt: <strong data-testid="active-attempt-number">{displayedAttempt.attempt}</strong> ·
          Digest: <code data-testid="active-attempt-digest">{displayedAttempt.artifact_digest}</code>
        </div>

        {displayedReview ? (
          <div
            data-testid="displayed-review"
            style={{
              border: `1px solid ${VERDICT_STYLE[displayedReview.verdict].border}`,
              borderRadius: 12,
              padding: 12,
              background: "var(--bg-input, #0f0708)",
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
                  fontSize: 12,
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
              <span style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
                digest: <code>{displayedReview.artifact_digest}</code>
              </span>
            </div>
            <p style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>{displayedReview.summary_redacted}</p>
            {displayedReview.issues.length > 0 && (
              <ul style={{ margin: "2px 0 0", paddingLeft: 18, fontSize: 12, color: "var(--amber, #f5c04a)" }}>
                {displayedReview.issues.map((issue, idx) => (
                  <li key={idx}>{issue}</li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <p style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
            No review recorded for digest <code>{displayedAttempt.artifact_digest}</code>.
          </p>
        )}

        {/* Repo Patch Proposals */}
        <div
          style={{
            border: "1px solid var(--border-subtle, #341416)",
            borderRadius: 12,
            padding: 12,
            background: "var(--bg-input, #0f0708)",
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
                  padding: "5px 12px",
                  borderRadius: 999,
                  border: "1px solid var(--border-subtle, #341416)",
                  background: "var(--bg-card-hover, #1e0c0d)",
                  color: "var(--fg-main, #f5e9e6)",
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
                  padding: "5px 12px",
                  borderRadius: 999,
                  border: "1px solid var(--accent-border, #712428)",
                  background: "var(--button, #963238)",
                  color: "var(--on-button, #fff4f1)",
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                Download Patch JSON
              </button>
            </div>
          </div>
          {displayedRepoPatches.length === 0 ? (
            <p style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
              No repo_patch proposals bound to digest <code>{displayedAttempt.artifact_digest}</code>.
            </p>
          ) : (
            displayedRepoPatches.map((prop) => (
              <div
                key={prop.id}
                data-testid={`proposal-${prop.id}`}
                style={{ borderTop: "1px solid var(--border-subtle, #341416)", paddingTop: 8, fontSize: 12, display: "flex", flexDirection: "column", gap: 4 }}
              >
                <div>
                  <strong>{prop.id}</strong> · component: <code>{prop.component}</code> · digest:{" "}
                  <code>{prop.artifact_digest}</code> · status: <strong>{prop.status}</strong>
                </div>
                <div>{prop.change_redacted}</div>
                <div style={{ color: "var(--fg-muted, #bfa3a1)" }}>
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
            border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))",
            borderRadius: 12,
            padding: 12,
            background: "var(--bg-input, #0f0708)",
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
              <p style={{ margin: "2px 0 0", fontSize: 12, color: "var(--amber, #f5c04a)" }}>
                Inert operator instructions only. No host application or execution is supported in this console.
              </p>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                onClick={() => void handleCopy("host_instruction")}
                style={{
                  padding: "5px 12px",
                  borderRadius: 999,
                  border: "1px solid var(--border-subtle, #341416)",
                  background: "var(--bg-card-hover, #1e0c0d)",
                  color: "var(--fg-main, #f5e9e6)",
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
                  padding: "5px 12px",
                  borderRadius: 999,
                  border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))",
                  background: "var(--amber-soft, rgba(245, 192, 74, 0.10))",
                  color: "var(--amber, #f5c04a)",
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                Download Host Instruction JSON
              </button>
            </div>
          </div>

          {displayedHostProposals.length === 0 ? (
            <p style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
              No host_instruction proposals bound to digest <code>{displayedAttempt.artifact_digest}</code>.
            </p>
          ) : (
            displayedHostProposals.map((prop) => (
              <div
                key={prop.id}
                data-testid={`proposal-${prop.id}`}
                style={{ borderTop: "1px solid var(--border-subtle, #341416)", paddingTop: 8, fontSize: 12, display: "flex", flexDirection: "column", gap: 4 }}
              >
                <div>
                  <strong>{prop.id}</strong> · component: <code>{prop.component}</code> · digest:{" "}
                  <code>{prop.artifact_digest}</code> · kind: <strong>{prop.kind}</strong>
                </div>
                <pre
                  style={{
                    margin: "4px 0",
                    padding: 8,
                    borderRadius: 12,
                    background: "var(--bg-card, #170a0b)",
                    border: "1px solid var(--border-subtle, #341416)",
                    color: "var(--fg-main, #f5e9e6)",
                    fontSize: 12,
                    whiteSpace: "pre-wrap",
                  }}
                >
                  {prop.change_redacted}
                </pre>
                <div style={{ color: "var(--fg-muted, #bfa3a1)" }}>
                  <strong>Pre-checks:</strong> {prop.pre_checks.join(" | ")}
                </div>
                <div style={{ color: "var(--fg-muted, #bfa3a1)" }}>
                  <strong>Rollback:</strong> {prop.rollback.join(" | ")}
                </div>
                <div style={{ color: "var(--fg-muted, #bfa3a1)" }}>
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
              borderRadius: 12,
              background: "var(--emerald-soft, rgba(74, 222, 155, 0.10))",
              border: "1px solid var(--emerald-border, rgba(74, 222, 155, 0.30))",
              color: "var(--emerald, #4ade9b)",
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
