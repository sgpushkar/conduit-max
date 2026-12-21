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
  passed: { bg: "#065f46", color: "#ecfdf5", border: "#059669" },
  failed: { bg: "#7f1d1d", color: "#fee2e2", border: "#dc2626" },
  skipped: { bg: "#334155", color: "#e2e8f0", border: "#64748b" },
  not_performed: { bg: "#451a03", color: "#fef3c7", border: "#d97706" },
  inconclusive: { bg: "#312e81", color: "#e0e7ff", border: "#6366f1" },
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
        border: "1px solid #334155",
        borderRadius: 10,
        padding: 16,
        background: "#0f172a",
        color: "#e2e8f0",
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
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "#94a3b8" }}>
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
                  fontSize: 11,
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
            borderRadius: 8,
            background: "#451a03",
            border: "1px solid #d97706",
            color: "#fef3c7",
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
            <div style={{ fontSize: 11, color: "#fde68a" }}>
              Candidate <code>{candidateDigest}</code> remains unresolved despite review approval when required proof is incomplete.
            </div>
          )}
        </div>
      )}

      {rows.length === 0 ? (
        <p style={{ margin: 0, fontSize: 13, color: "#94a3b8" }}>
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
              background: "#020617",
              border: "1px solid #334155",
            }}
          >
            <thead>
              <tr style={{ background: "#1e293b", textAlign: "left" }}>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Finding</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Check ID</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Digest</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Requirement</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Status</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Reason</th>
                <th scope="col" style={{ padding: "8px 10px", borderBottom: "1px solid #334155" }}>Evidence</th>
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
                    style={{ borderBottom: "1px solid #1e293b", verticalAlign: "top" }}
                  >
                    <td style={{ padding: "8px 10px" }}>
                      <div>
                        <code>{findingId}</code>
                      </div>
                      <div style={{ color: "#94a3b8", fontSize: 11 }}>{findingTitle}</div>
                      <div style={{ color: "#cbd5e1", fontSize: 11 }}>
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
                      <div style={{ color: "#94a3b8", fontSize: 11 }}>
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
                          fontSize: 11,
                          background: st.bg,
                          color: st.color,
                          border: `1px solid ${st.border}`,
                        }}
                      >
                        {check.status}
                      </span>
                    </td>
                    <td style={{ padding: "8px 10px", maxWidth: 260, color: isNonPass ? "#fde68a" : "#94a3b8" }}>
                      {reasonText}
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      {check.evidence_refs.length === 0 ? (
                        <span style={{ color: "#94a3b8" }}>none</span>
                      ) : (
                        <ul style={{ margin: 0, paddingLeft: 16, display: "flex", flexDirection: "column", gap: 4 }}>
                          {check.evidence_refs.map((ev) => (
                            <li key={ev.id} style={{ fontSize: 11 }}>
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
