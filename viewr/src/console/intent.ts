import { ActionGateInput, evaluateActionGate } from "./contracts";

export type DeliveryAction = "pr" | "branch" | "local" | "discard";
export type PublishAction = "pr" | "branch";

export const PUBLISH_ACTIONS: readonly PublishAction[] = ["pr", "branch"] as const;
export const NON_PUBLISH_ACTIONS: readonly DeliveryAction[] = ["local", "discard"] as const;

export interface BoundApprovalPayload {
  confirm: true;
  action: DeliveryAction;
  commit_sha: string;
  diff_hash: string;
  branch?: string;
  message?: string;
}

export interface ApprovalCandidate {
  runId: string;
  attempt: number;
  currentAttempt: number;
  baseSha: string;
  artifactDigest: string;
  schemaVersion: string | null | undefined;
  isLegacy: boolean;
  targetRequired: boolean;
  targetActive: boolean;
  hasRequiredProof: boolean;
  reviewVerdict: "approved" | "changes_requested" | "rejected" | null;
  defaultBranch?: string;
}

export type ApprovalSubmitResult =
  | { status: "accepted"; detail?: string; pr_url?: string; branch?: string }
  | { status: "conflict"; code: string; message: string; request_id?: string }
  | { status: "denied"; code: string; message: string; request_id?: string }
  | { status: "error"; code: string; message: string; request_id?: string };

export interface ApprovalEndpointBinding {
  legacyPath: string;
  proposedPath: string;
  payload: BoundApprovalPayload;
}

export interface CandidateEligibility {
  isCurrentAttempt: boolean;
  canPublishRemote: boolean;
  canChooseLocalOrDiscard: boolean;
  reasons: string[];
}

export function checkCandidateEligibility(candidate: ApprovalCandidate): CandidateEligibility {
  const isCurrentAttempt = candidate.attempt === candidate.currentAttempt;
  const reasons: string[] = [];

  if (!isCurrentAttempt) {
    reasons.push("stale_attempt_readonly");
  }
  if (!candidate.baseSha || !candidate.baseSha.trim()) {
    reasons.push("missing_base_sha");
  }
  if (!candidate.artifactDigest || !candidate.artifactDigest.trim()) {
    reasons.push("missing_artifact_digest");
  }

  const gateInput: ActionGateInput = {
    schemaVersion: candidate.schemaVersion,
    isLegacy: candidate.isLegacy,
    isStaleAttempt: !isCurrentAttempt,
    targetRequired: candidate.targetRequired,
    targetActive: candidate.targetActive,
    hasRequiredProof: candidate.hasRequiredProof,
  };
  const gate = evaluateActionGate(gateInput);
  for (const r of gate.reasons) {
    if (!reasons.includes(r)) reasons.push(r);
  }

  if (candidate.reviewVerdict !== "approved") {
    reasons.push(`review_not_approved:${candidate.reviewVerdict ?? "none"}`);
  }

  // Publishing remotely (branch/PR) requires full gate + approved review + bound base/digest
  const canPublishRemote = reasons.length === 0;

  // Keeping local or discarding is only allowed for the current, non-legacy, valid-schema candidate
  const canChooseLocalOrDiscard =
    isCurrentAttempt &&
    !candidate.isLegacy &&
    Boolean(candidate.baseSha?.trim()) &&
    Boolean(candidate.artifactDigest?.trim()) &&
    !reasons.some((r) => r.includes("Unsupported schema major") || r.includes("Invalid or missing schema_version"));

  return {
    isCurrentAttempt,
    canPublishRemote,
    canChooseLocalOrDiscard,
    reasons,
  };
}

export function buildApprovalIntent(
  candidate: ApprovalCandidate,
  action: DeliveryAction,
  options: { confirmed: boolean; branch?: string; message?: string }
): { ok: true; binding: ApprovalEndpointBinding } | { ok: false; reasons: string[] } {
  if (!options.confirmed) {
    return { ok: false, reasons: ["explicit_confirmation_required"] };
  }

  const eligibility = checkCandidateEligibility(candidate);
  const isRemotePublish = action === "pr" || action === "branch";

  if (isRemotePublish && !eligibility.canPublishRemote) {
    return { ok: false, reasons: eligibility.reasons };
  }
  if (!isRemotePublish && !eligibility.canChooseLocalOrDiscard) {
    return { ok: false, reasons: eligibility.reasons };
  }

  const payload: BoundApprovalPayload = {
    confirm: true,
    action,
    commit_sha: candidate.baseSha.trim(),
    diff_hash: candidate.artifactDigest.trim(),
    ...(options.branch?.trim() ? { branch: options.branch.trim() } : {}),
    ...(options.message?.trim() ? { message: options.message.trim() } : {}),
  };

  return {
    ok: true,
    binding: {
      // Keep POST /approve under run path compatible with proposed /approval policy
      legacyPath: `/api/runs/${candidate.runId}/approve`,
      proposedPath: `/api/runs/${candidate.runId}/approval`,
      payload,
    },
  };
}

export interface ApprovalOutcomeHandling {
  displayState: "accepted" | "conflict" | "denied" | "error";
  shouldRefresh: boolean;
  replayAllowed: false;
  message: string;
}

export function interpretApprovalResult(result: ApprovalSubmitResult): ApprovalOutcomeHandling {
  if (result.status === "accepted") {
    return {
      displayState: "accepted",
      shouldRefresh: false,
      replayAllowed: false,
      message: result.detail ?? "Delivery intent accepted by backend.",
    };
  }
  if (result.status === "conflict") {
    return {
      displayState: "conflict",
      shouldRefresh: true,
      replayAllowed: false,
      message: result.message || "Base commit or artifact digest changed. Refresh required; approval was not replayed.",
    };
  }
  if (result.status === "denied") {
    return {
      displayState: "denied",
      shouldRefresh: false,
      replayAllowed: false,
      message: result.message || "Approval denied by server policy. Do not retry automatically.",
    };
  }
  return {
    displayState: "error",
    shouldRefresh: false,
    replayAllowed: false,
    message: result.message || "Approval request failed.",
  };
}
