import React, { useEffect, useRef, useState } from "react";
import {
  ApprovalCandidate,
  ApprovalSubmitResult,
  BoundApprovalPayload,
  buildApprovalIntent,
  checkCandidateEligibility,
  DeliveryAction,
  interpretApprovalResult,
} from "./intent";

export interface ApprovalPanelProps {
  candidate: ApprovalCandidate;
  onSubmitIntent: (
    payload: BoundApprovalPayload,
    paths: { legacyPath: string; proposedPath: string }
  ) => Promise<ApprovalSubmitResult>;
  onRefresh: () => Promise<void> | void;
  disabled?: boolean;
}

const ACTION_LABELS: Record<DeliveryAction, { title: string; group: "publish" | "local"; hint: string }> = {
  pr: {
    title: "Create Pull Request",
    group: "publish",
    hint: "Publishes a dedicated conduit/* branch and opens a PR on the reviewed base.",
  },
  branch: {
    title: "Push Branch Only",
    group: "publish",
    hint: "Pushes a dedicated conduit/* branch without opening a PR.",
  },
  local: {
    title: "Keep Local Patch",
    group: "local",
    hint: "No remote push. Keeps the patch locally for manual inspection.",
  },
  discard: {
    title: "Discard Patch",
    group: "local",
    hint: "No remote push. Discards this candidate without delivery.",
  },
};

export default function ApprovalPanel({
  candidate,
  onSubmitIntent,
  onRefresh,
  disabled = false,
}: ApprovalPanelProps) {
  const [selectedAction, setSelectedAction] = useState<DeliveryAction>("pr");
  const [branchName, setBranchName] = useState<string>(candidate.defaultBranch ?? `conduit/${candidate.runId}`);
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [statusMessage, setStatusMessage] = useState<{
    kind: "idle" | "accepted" | "conflict" | "denied" | "error";
    text: string;
    requestId?: string;
  }>({ kind: "idle", text: "" });

  const preserveConflictBannerRef = useRef(false);

  // Reset confirmation whenever the candidate changes, while preserving a conflict banner
  // triggered by the conflict's own refresh so the user can see why the approval did not replay.
  useEffect(() => {
    setConfirmed(false);
    setBranchName(candidate.defaultBranch ?? `conduit/${candidate.runId}`);
    if (preserveConflictBannerRef.current) {
      preserveConflictBannerRef.current = false;
      return;
    }
    setStatusMessage({ kind: "idle", text: "" });
  }, [candidate.runId, candidate.attempt, candidate.baseSha, candidate.artifactDigest, candidate.defaultBranch]);

  const eligibility = checkCandidateEligibility(candidate);
  const isRemotePublish = selectedAction === "pr" || selectedAction === "branch";
  const actionAllowed = isRemotePublish
    ? eligibility.canPublishRemote
    : eligibility.canChooseLocalOrDiscard;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (disabled || submitting || !eligibility.isCurrentAttempt) return;

    const intent = buildApprovalIntent(candidate, selectedAction, {
      confirmed,
      branch: isRemotePublish ? branchName : undefined,
    });

    if (!intent.ok) {
      setStatusMessage({
        kind: "error",
        text: `Blocked: ${intent.reasons.join(", ")}`,
      });
      return;
    }

    setSubmitting(true);
    setStatusMessage({ kind: "idle", text: "" });
    try {
      const result = await onSubmitIntent(intent.binding.payload, {
        legacyPath: intent.binding.legacyPath,
        proposedPath: intent.binding.proposedPath,
      });
      const handled = interpretApprovalResult(result);
      setStatusMessage({
        kind: handled.displayState,
        text: handled.message,
        requestId: "request_id" in result ? result.request_id : undefined,
      });
      setConfirmed(false);

      // Changed base / digest conflict triggers refresh without replaying approval
      if (handled.shouldRefresh) {
        preserveConflictBannerRef.current = true;
        await onRefresh();
      }
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Approval submission failed.",
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section
      aria-label="Bound Delivery Approval"
      style={{
        border: "1px solid #334155",
        borderRadius: 10,
        padding: 16,
        background: "#0f172a",
        color: "#e2e8f0",
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Bound Delivery Approval</h3>
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "#94a3b8" }}>
            Run <code>{candidate.runId}</code> · Attempt #{candidate.attempt} of #{candidate.currentAttempt}
          </p>
        </div>
        <span
          style={{
            fontSize: 12,
            padding: "4px 8px",
            borderRadius: 999,
            background: eligibility.isCurrentAttempt ? "#1e3a8a" : "#475569",
            color: "#f8fafc",
          }}
        >
          {eligibility.isCurrentAttempt ? "Current Candidate" : "Past Attempt (Read-Only)"}
        </span>
      </header>

      <dl
        style={{
          display: "grid",
          gridTemplateColumns: "auto 1fr",
          gap: "4px 12px",
          margin: 0,
          fontSize: 13,
          background: "#1e293b",
          padding: 10,
          borderRadius: 6,
        }}
      >
        <dt style={{ color: "#94a3b8" }}>Reviewed Base SHA</dt>
        <dd style={{ margin: 0 }}>
          <code data-testid="approval-base-sha">{candidate.baseSha || "missing"}</code>
        </dd>
        <dt style={{ color: "#94a3b8" }}>Artifact Digest</dt>
        <dd style={{ margin: 0 }}>
          <code data-testid="approval-digest">{candidate.artifactDigest || "missing"}</code>
        </dd>
        <dt style={{ color: "#94a3b8" }}>Schema Version</dt>
        <dd style={{ margin: 0 }}>
          <code>{candidate.isLegacy ? "legacy" : candidate.schemaVersion ?? "missing"}</code>
        </dd>
      </dl>

      {!eligibility.isCurrentAttempt ? (
        <div role="status" style={{ padding: 10, borderRadius: 6, background: "#334155", fontSize: 13 }}>
          Past attempts are read-only and expose no acceptance action. Select Attempt #
          {candidate.currentAttempt} to review the current candidate.
        </div>
      ) : (
        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <fieldset style={{ border: "1px solid #334155", borderRadius: 6, padding: 10 }}>
            <legend style={{ fontSize: 12, color: "#93c5fd", padding: "0 4px" }}>
              Remote Delivery (Requires Full Verification &amp; Review)
            </legend>
            {(["pr", "branch"] as DeliveryAction[]).map((action) => (
              <label key={action} style={{ display: "flex", gap: 8, marginBottom: 6, fontSize: 13 }}>
                <input
                  type="radio"
                  name="delivery-action"
                  value={action}
                  checked={selectedAction === action}
                  onChange={() => setSelectedAction(action)}
                />
                <span>
                  <strong>{ACTION_LABELS[action].title}</strong> — {ACTION_LABELS[action].hint}
                </span>
              </label>
            ))}
            {isRemotePublish && (
              <label htmlFor={`approval-branch-${candidate.runId}`} style={{ display: "flex", flexDirection: "column", gap: 4, marginTop: 8, fontSize: 12 }}>
                Target Branch Name
                <input
                  id={`approval-branch-${candidate.runId}`}
                  name="target-branch"
                  type="text"
                  value={branchName}
                  onChange={(e) => setBranchName(e.target.value)}
                  style={{
                    padding: "6px 8px",
                    borderRadius: 4,
                    border: "1px solid #475569",
                    background: "#020617",
                    color: "#f8fafc",
                  }}
                />
              </label>
            )}
          </fieldset>

          <fieldset style={{ border: "1px solid #334155", borderRadius: 6, padding: 10 }}>
            <legend style={{ fontSize: 12, color: "#cbd5e1", padding: "0 4px" }}>
              Local / No Remote Push (Distinct From Delivery)
            </legend>
            {(["local", "discard"] as DeliveryAction[]).map((action) => (
              <label key={action} style={{ display: "flex", gap: 8, marginBottom: 6, fontSize: 13 }}>
                <input
                  type="radio"
                  name="delivery-action"
                  value={action}
                  checked={selectedAction === action}
                  onChange={() => setSelectedAction(action)}
                />
                <span>
                  <strong>{ACTION_LABELS[action].title}</strong> — {ACTION_LABELS[action].hint}
                </span>
              </label>
            ))}
          </fieldset>

          {eligibility.reasons.length > 0 && (
            <div
              role="alert"
              data-testid="approval-block-reasons"
              style={{ padding: 10, borderRadius: 6, background: "#451a03", color: "#fde68a", fontSize: 12 }}
            >
              <strong>Actions restricted:</strong> {eligibility.reasons.join(", ")}
            </div>
          )}

          <label htmlFor={`approval-confirm-${candidate.runId}`} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            <input
              id={`approval-confirm-${candidate.runId}`}
              name="approval-confirm"
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              disabled={disabled || submitting || !actionAllowed}
            />
            I manually confirm <strong>{ACTION_LABELS[selectedAction].title}</strong> for base{" "}
            <code>{candidate.baseSha}</code> and digest <code>{candidate.artifactDigest}</code>.
          </label>

          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="submit"
              disabled={disabled || submitting || !actionAllowed || !confirmed}
              style={{
                padding: "8px 14px",
                borderRadius: 6,
                border: "none",
                background: actionAllowed && confirmed ? "#2563eb" : "#475569",
                color: "#f8fafc",
                cursor: actionAllowed && confirmed ? "pointer" : "not-allowed",
                fontWeight: 600,
              }}
            >
              {submitting ? "Submitting..." : `Confirm ${ACTION_LABELS[selectedAction].title}`}
            </button>
          </div>
        </form>
      )}

      {statusMessage.kind !== "idle" && (
        <div
          role={statusMessage.kind === "accepted" ? "status" : "alert"}
          data-testid="approval-status"
          style={{
            padding: 10,
            borderRadius: 6,
            fontSize: 13,
            background:
              statusMessage.kind === "accepted"
                ? "#064e3b"
                : statusMessage.kind === "conflict"
                ? "#7c2d12"
                : "#450a0a",
            color: "#f8fafc",
          }}
        >
          <strong>
            {statusMessage.kind === "conflict"
              ? "Conflict — Refreshing (Not Replayed): "
              : statusMessage.kind === "denied"
              ? "Denied: "
              : statusMessage.kind === "accepted"
              ? "Accepted: "
              : "Error: "}
          </strong>
          {statusMessage.text}
          {statusMessage.requestId && (
            <span style={{ display: "block", fontSize: 11, marginTop: 4, opacity: 0.85 }}>
              Request ID: <code>{statusMessage.requestId}</code>
            </span>
          )}
        </div>
      )}
    </section>
  );
}
