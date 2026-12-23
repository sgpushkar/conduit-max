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
  // Never preselect an action that cannot run: its controls are folded away.
  const [selectedAction, setSelectedAction] = useState<DeliveryAction>(() =>
    checkCandidateEligibility(candidate).canPublishRemote ? "pr" : "local");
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

  const foldRemote = !eligibility.canPublishRemote && eligibility.canChooseLocalOrDiscard && !isRemotePublish;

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
        border: "1px solid var(--border-subtle, #341416)",
        borderRadius: 18,
        padding: 16,
        background: "var(--bg-card, #170a0b)",
        color: "var(--fg-main, #f5e9e6)",
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Bound Delivery Approval</h3>
        </div>
        <span
          style={{
            fontSize: 12,
            padding: "4px 10px",
            borderRadius: 999,
            background: eligibility.isCurrentAttempt ? "var(--accent-soft, rgba(232, 180, 160, 0.10))" : "var(--bg-card-hover, #1e0c0d)",
            border: `1px solid ${eligibility.isCurrentAttempt ? "var(--accent-border, #712428)" : "var(--border-subtle, #341416)"}`,
            color: eligibility.isCurrentAttempt ? "var(--accent, #e8b4a0)" : "var(--fg-muted, #bfa3a1)",
          }}
        >
          {eligibility.isCurrentAttempt ? "Current Candidate" : "Past Attempt (Read-Only)"}
        </span>
      </header>

      <details style={{ fontSize: 12 }}>
        <summary style={{ cursor: "pointer", color: "var(--fg-muted, #bfa3a1)" }}>Candidate details</summary>
          <p style={{ margin: "8px 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
            Run <code>{candidate.runId}</code> · Attempt #{candidate.attempt} of #{candidate.currentAttempt}
          </p>
        <dl
          style={{
            display: "grid",
            gridTemplateColumns: "auto 1fr",
            gap: "4px 12px",
            margin: 0,
            fontSize: 13,
            background: "var(--bg-input, #0f0708)",
            border: "1px solid var(--border-subtle, #341416)",
            padding: 10,
            borderRadius: 12,
          }}
        >
          <dt style={{ color: "var(--fg-muted, #bfa3a1)" }}>Reviewed Base SHA</dt>
          <dd style={{ margin: 0 }}>
            <code data-testid="approval-base-sha">{candidate.baseSha || "missing"}</code>
          </dd>
          <dt style={{ color: "var(--fg-muted, #bfa3a1)" }}>Artifact Digest</dt>
          <dd style={{ margin: 0 }}>
            <code data-testid="approval-digest">{candidate.artifactDigest || "missing"}</code>
          </dd>
          <dt style={{ color: "var(--fg-muted, #bfa3a1)" }}>Schema Version</dt>
          <dd style={{ margin: 0 }}>
            <code>{candidate.isLegacy ? "legacy" : candidate.schemaVersion ?? "missing"}</code>
          </dd>
        </dl>
      </details>

      {!eligibility.isCurrentAttempt ? (
        <div role="status" style={{ padding: 10, borderRadius: 12, background: "var(--bg-card-hover, #1e0c0d)", border: "1px solid var(--border-subtle, #341416)", fontSize: 13 }}>
          Past attempts are read-only and expose no acceptance action. Select Attempt #
          {candidate.currentAttempt} to review the current candidate.
        </div>
      ) : (
        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {foldRemote ? (
            <>
              <fieldset style={{ border: "1px solid var(--border-subtle, #341416)", borderRadius: 12, padding: 10 }}>
                <legend style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)", padding: "0 4px" }}>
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
              <details>
                <summary style={{ cursor: "pointer", fontSize: 13, color: "var(--fg-muted, #bfa3a1)" }}>Remote delivery unavailable</summary>
                <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 8 }}>
                  <fieldset style={{ border: "1px solid var(--border-subtle, #341416)", borderRadius: 12, padding: 10 }}>
                    <legend style={{ fontSize: 12, color: "var(--accent, #e8b4a0)", padding: "0 4px" }}>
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
                            padding: "6px 10px",
                            borderRadius: 12,
                            border: "1px solid var(--border-subtle, #341416)",
                            background: "var(--bg-input, #0f0708)",
                            color: "var(--fg-main, #f5e9e6)",
                          }}
                        />
                      </label>
                    )}
                  </fieldset>
                  {eligibility.reasons.length > 0 && (
                    <div
                      role="alert"
                      data-testid="approval-block-reasons"
                      style={{ padding: 10, borderRadius: 12, background: "var(--amber-soft, rgba(245, 192, 74, 0.10))", border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))", color: "var(--amber, #f5c04a)", fontSize: 12 }}
                    >
                      <strong>Actions restricted:</strong> {eligibility.reasons.join(", ")}
                    </div>
                  )}
                </div>
              </details>
            </>
          ) : (
            <>
              <fieldset style={{ border: "1px solid var(--border-subtle, #341416)", borderRadius: 12, padding: 10 }}>
                <legend style={{ fontSize: 12, color: "var(--accent, #e8b4a0)", padding: "0 4px" }}>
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
                        padding: "6px 10px",
                        borderRadius: 12,
                        border: "1px solid var(--border-subtle, #341416)",
                        background: "var(--bg-input, #0f0708)",
                        color: "var(--fg-main, #f5e9e6)",
                      }}
                    />
                  </label>
                )}
              </fieldset>
              <fieldset style={{ border: "1px solid var(--border-subtle, #341416)", borderRadius: 12, padding: 10 }}>
                <legend style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)", padding: "0 4px" }}>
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
                  style={{ padding: 10, borderRadius: 12, background: "var(--amber-soft, rgba(245, 192, 74, 0.10))", border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))", color: "var(--amber, #f5c04a)", fontSize: 12 }}
                >
                  <strong>Actions restricted:</strong> {eligibility.reasons.join(", ")}
                </div>
              )}
            </>
          )}

          <label htmlFor={`approval-confirm-${candidate.runId}`} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            <input
              id={`approval-confirm-${candidate.runId}`}
              name="approval-confirm"
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              disabled={disabled || submitting || !actionAllowed}
              style={{ accentColor: "var(--accent, #e8b4a0)" }}
            />
            <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>I manually confirm <strong>{ACTION_LABELS[selectedAction].title}</strong> for base{" "}
            <code>{candidate.baseSha}</code> and digest <code>{candidate.artifactDigest}</code>.</span>
          </label>

          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="submit"
              disabled={disabled || submitting || !actionAllowed || !confirmed}
              style={{
                padding: "8px 16px",
                borderRadius: 999,
                border: "none",
                background: actionAllowed && confirmed ? "var(--button, #963238)" : "var(--bg-card-active, #2d1012)",
                color: actionAllowed && confirmed ? "var(--on-button, #fff4f1)" : "var(--fg-dim, #957775)",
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
            borderRadius: 12,
            fontSize: 13,
            background:
              statusMessage.kind === "accepted"
                ? "var(--emerald-soft, rgba(74, 222, 155, 0.10))"
                : statusMessage.kind === "conflict"
                ? "var(--amber-soft, rgba(245, 192, 74, 0.10))"
                : "var(--crimson-soft, rgba(255, 107, 74, 0.10))",
            border: `1px solid ${
              statusMessage.kind === "accepted"
                ? "var(--emerald-border, rgba(74, 222, 155, 0.30))"
                : statusMessage.kind === "conflict"
                ? "var(--amber-border, rgba(245, 192, 74, 0.30))"
                : "var(--crimson-border, rgba(255, 107, 74, 0.30))"
            }`,
            color:
              statusMessage.kind === "accepted"
                ? "var(--emerald, #4ade9b)"
                : statusMessage.kind === "conflict"
                ? "var(--amber, #f5c04a)"
                : "var(--crimson, #ff6b4a)",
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
            <span style={{ display: "block", fontSize: 12, marginTop: 4, opacity: 0.85 }}>
              Request ID: <code>{statusMessage.requestId}</code>
            </span>
          )}
        </div>
      )}
    </section>
  );
}
