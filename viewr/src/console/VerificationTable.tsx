import React from "react";
import { Check, CheckStatus, Finding } from "./contracts";

export const CHECK_STATUS_LIST: readonly CheckStatus[] = [
  "passed",
  "failed",
  "skipped",
  "not_performed",
  "inconclusive",
] as const;

export interface VerificationTableProps {
  checks: Check[];
  findings?: Finding[];
  candidateDigest?: string;
  reviewVerdict?: "approved" | "changes_requested" | "rejected";
  missingRequiredCheckIds?: string[];
  pushAllowed?: boolean;
}

const STATUS_BADGE_STYLE: Record<CheckStatus, { bg: string; color: string; border: string }> = {
  passed: { bg: "var(--emerald-soft, rgba(74, 222, 155, 0.10))", color: "var(--emerald, #4ade9b)", border: "var(--emerald-border, rgba(74, 222, 155, 0.30))" },
  failed: { bg: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", color: "var(--crimson, #ff6b4a)", border: "var(--crimson-border, rgba(255, 107, 74, 0.30))" },
  skipped: { bg: "var(--bg-card-hover, #1e0c0d)", color: "var(--fg-muted, #bfa3a1)", border: "var(--border-subtle, #341416)" },
  not_performed: { bg: "var(--amber-soft, rgba(245, 192, 74, 0.10))", color: "var(--amber, #f5c04a)", border: "var(--amber-border, rgba(245, 192, 74, 0.30))" },
  inconclusive: { bg: "var(--accent-soft, rgba(232, 180, 160, 0.10))", color: "var(--accent, #e8b4a0)", border: "var(--accent-border, #712428)" },
};

export interface FindingVerificationRow {
  findingId: string;
  findingTitle: string;
  findingStatus: string;
  check: Check;
}

export function buildFindingVerificationRows(
  checks: Check[],
  findings: Finding[] = []
): FindingVerificationRow[] {
  const findingById = new Map(findings.map((f) => [f.id, f]));
  const rows: FindingVerificationRow[] = [];

  for (const check of checks) {
    if (check.finding_ids.length === 0) {
      rows.push({
        findingId: "unassigned",
        findingTitle: "General check",
        findingStatus: "unresolved",
        check,
      });
      continue;
    }
    for (const fid of check.finding_ids) {
      const finding = findingById.get(fid);
      rows.push({
        findingId: fid,
        findingTitle: finding?.title ?? fid,
        findingStatus: finding?.status ?? "unresolved",
        check,
      });
    }
  }
  return rows;
}

export default function VerificationTable({
  checks,
  findings = [],
  candidateDigest,
  reviewVerdict,
  missingRequiredCheckIds = [],
  pushAllowed,
}: VerificationTableProps) {
  const counts: Record<CheckStatus, number> = {
    passed: 0,
    failed: 0,
    skipped: 0,
    not_performed: 0,
    inconclusive: 0,
  };
  for (const check of checks) {
    counts[check.status] += 1;
  }

  const rows = buildFindingVerificationRows(checks, findings);

  const nonPassedRequired = checks.filter(
    (c) => c.required && c.status !== "passed"
  );
  const hasMissingRequired =
    missingRequiredCheckIds.length > 0 || nonPassedRequired.length > 0;
  const unresolvedFindings = findings.filter((f) => f.status === "unresolved");
  const effectivePushBlocked = pushAllowed === false || hasMissingRequired;

  return (
    <section
      aria-label="Verification Checks Table"
      style={{
        border: "1px solid var(--border-subtle, #341416)",
        borderRadius: 18,
        padding: 16,
        background: "var(--bg-card, #170a0b)",
        color: "var(--fg-main, #f5e9e6)",
        display: "flex",
        flexDirection: "column",
        gap: 14,
      }}
    >
      <header
        style={{
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "space-between",
          alignItems: "flex-start",
          gap: 10,
        }}
      >
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Per-Finding Verification Checks</h3>
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
            All check statuses are reported explicitly as text with reasons for every non-pass result.
            {candidateDigest ? (
              <>
                {" "}Candidate digest: <code>{candidateDigest}</code>
              </>
            ) : null}
          </p>
        </div>

        <div
          aria-label="Check status counts"
          style={{ display: "flex", flexWrap: "wrap", gap: 6 }}
        >
          {CHECK_STATUS_LIST.map((status) => {
            const st = STATUS_BADGE_STYLE[status];
            return (
              <span
                key={status}
                data-testid={`check-count-${status}`}
                style={{
                  fontSize: 12,
                  fontWeight: 600,
                  padding: "3px 8px",
                  borderRadius: 999,
                  background: st.bg,
                  color: st.color,
                  border: `1px solid ${st.border}`,
                }}
              >
                {status}: {counts[status]}
              </span>
            );
          })}
        </div>
      </header>

      {(hasMissingRequired || unresolvedFindings.length > 0) && (
        <div
          role="alert"
          data-testid="c3-partial-verification-warning"
          style={{
            padding: 12,
            borderRadius: 12,
            background: "var(--amber-soft, rgba(245, 192, 74, 0.10))",
            border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))",
            color: "var(--amber, #f5c04a)",
            display: "flex",
            flexDirection: "column",
            gap: 4,
          }}
        >
          <strong style={{ fontSize: 13 }}>
            Partial Verification — Outcome: unresolved
            {reviewVerdict ? ` (review: ${reviewVerdict})` : ""}
          </strong>
          <div style={{ fontSize: 12 }}>
            {missingRequiredCheckIds.length > 0 ? (
              <>
                Missing required check(s):{" "}
                <code>{missingRequiredCheckIds.join(", ")}</code>.{" "}
              </>
            ) : nonPassedRequired.length > 0 ? (
              <>
                Non-passed required check(s):{" "}
                <code>{nonPassedRequired.map((c) => c.id).join(", ")}</code>.{" "}
              </>
            ) : null}
            {effectivePushBlocked ? (
              <strong>No push allowed until all required checks pass.</strong>
            ) : null}
          </div>
          {candidateDigest && (
            <div style={{ fontSize: 12, color: "var(--amber, #f5c04a)" }}>
              Candidate <code>{candidateDigest}</code> remains unresolved despite review approval when required proof is incomplete.
            </div>
          )}
        </div>
      )}

      {rows.length === 0 ? (
        <p style={{ margin: 0, fontSize: 13, color: "var(--fg-muted, #bfa3a1)" }}>
          No verification checks recorded.
        </p>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table
            aria-label="Per-finding verification results"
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
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Finding</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Check ID</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Digest</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Requirement</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Status</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Reason</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle, #341416)" }}>Evidence</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ findingId, findingTitle, findingStatus, check }, idx) => {
                const st = STATUS_BADGE_STYLE[check.status];
                const isNonPass = check.status !== "passed";
                const reasonText =
                  check.reason ??
                  (isNonPass ? "Missing reason for non-pass check." : "—");
                return (
                  <tr
                    key={`${findingId}-${check.id}-${idx}`}
                    data-testid={`check-row-${check.id}-${findingId}`}
                    style={{ borderBottom: "1px solid var(--border-subtle, #341416)", verticalAlign: "top" }}
                  >
                    <td style={{ padding: "8px 10px" }}>
                      <div>
                        <code>{findingId}</code>
                      </div>
                      <div style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>{findingTitle}</div>
                      <div style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>
                        status: <strong>{findingStatus}</strong>
                      </div>
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      <code>{check.id}</code>
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      <code>{check.artifact_digest}</code>
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      <div>{check.required ? "required" : "optional"}</div>
                      <div style={{ color: "var(--fg-muted, #bfa3a1)", fontSize: 12 }}>
                        {check.applicable ? "applicable" : "not applicable"}
                      </div>
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      <span
                        data-testid={`check-status-${check.id}`}
                        style={{
                          display: "inline-block",
                          padding: "2px 8px",
                          borderRadius: 999,
                          fontWeight: 600,
                          fontSize: 12,
                          background: st.bg,
                          color: st.color,
                          border: `1px solid ${st.border}`,
                        }}
                      >
                        {check.status}
                      </span>
                    </td>
                    <td style={{ padding: "8px 10px", maxWidth: 260, color: isNonPass ? "var(--amber, #f5c04a)" : "var(--fg-muted, #bfa3a1)" }}>
                      {reasonText}
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      {check.evidence_refs.length === 0 ? (
                        <span style={{ color: "var(--fg-muted, #bfa3a1)" }}>none</span>
                      ) : (
                        <ul style={{ margin: 0, paddingLeft: 16, display: "flex", flexDirection: "column", gap: 4 }}>
                          {check.evidence_refs.map((ev) => (
                            <li key={ev.id} style={{ fontSize: 12 }}>
                              <code>{ev.id}</code> ({ev.ref_id})
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
