import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ApprovalPanel from "../../console/ApprovalPanel";
import { ApprovalCandidate, buildApprovalIntent } from "../../console/intent";

afterEach(() => {
  cleanup();
});

function makeCandidate(overrides: Partial<ApprovalCandidate> = {}): ApprovalCandidate {
  return {
    runId: "run-a",
    attempt: 2,
    currentAttempt: 2,
    baseSha: "abc123def456",
    artifactDigest: "sha256:d1-canonical",
    schemaVersion: "1.0.0",
    isLegacy: false,
    targetRequired: false,
    targetActive: false,
    hasRequiredProof: true,
    reviewVerdict: "approved",
    defaultBranch: "conduit/run-a",
    ...overrides,
  };
}

describe("U02 bound approval interaction", () => {
  it("displays base SHA, artifact digest, and distinct publish vs local/discard options", () => {
    render(
      <ApprovalPanel
        candidate={makeCandidate()}
        onSubmitIntent={vi.fn()}
        onRefresh={vi.fn()}
      />
    );

    expect(screen.getByTestId("approval-base-sha")).toHaveTextContent("abc123def456");
    expect(screen.getByTestId("approval-digest")).toHaveTextContent("sha256:d1-canonical");
    expect(screen.getByText(/Remote Delivery/i)).toBeInTheDocument();
    expect(screen.getByText(/Local \/ No Remote Push/i)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Create Pull Request/i })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Push Branch Only/i })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Keep Local Patch/i })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Discard Patch/i })).toBeInTheDocument();
  });

  it("submits explicit manual intent bound to base SHA and artifact digest", async () => {
    const onSubmit = vi.fn().mockResolvedValue({ status: "accepted", detail: "PR queued" });
    const onRefresh = vi.fn();

    render(
      <ApprovalPanel
        candidate={makeCandidate()}
        onSubmitIntent={onSubmit}
        onRefresh={onRefresh}
      />
    );

    const submitBtn = screen.getByRole("button", { name: /Confirm Create Pull Request/i });
    expect(submitBtn).toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox"));
    expect(submitBtn).toBeEnabled();
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1);
    });
    expect(onSubmit).toHaveBeenCalledWith(
      {
        confirm: true,
        action: "pr",
        commit_sha: "abc123def456",
        diff_hash: "sha256:d1-canonical",
        branch: "conduit/run-a",
      },
      {
        legacyPath: "/api/runs/run-a/approve",
        proposedPath: "/api/runs/run-a/approval",
      }
    );
    expect(onRefresh).not.toHaveBeenCalled();
  });

  it("exposes no acceptance action on past/stale attempts", () => {
    render(
      <ApprovalPanel
        candidate={makeCandidate({ attempt: 1, currentAttempt: 2 })}
        onSubmitIntent={vi.fn()}
        onRefresh={vi.fn()}
      />
    );

    expect(screen.getByText(/Past Attempt \(Read-Only\)/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("handles changed base conflict by refreshing state without replaying approval", async () => {
    const onSubmit = vi.fn().mockResolvedValue({
      status: "conflict",
      code: "base_sha_mismatch",
      message: "Repository base moved to deadbeef.",
      request_id: "req-409",
    });
    const onRefresh = vi.fn().mockResolvedValue(undefined);

    render(
      <ApprovalPanel
        candidate={makeCandidate()}
        onSubmitIntent={onSubmit}
        onRefresh={onRefresh}
      />
    );

    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: /Confirm Create Pull Request/i }));

    await waitFor(() => {
      expect(screen.getByTestId("approval-status")).toHaveTextContent(/Conflict — Refreshing \(Not Replayed\)/i);
    });
    expect(screen.getByTestId("approval-status")).toHaveTextContent("req-409");
    expect(onRefresh).toHaveBeenCalledTimes(1);
    // Crucial gate: never replay after conflict
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("blocks remote publish when proof is missing while still keeping local/discard distinct", () => {
    render(
      <ApprovalPanel
        candidate={makeCandidate({ hasRequiredProof: false })}
        onSubmitIntent={vi.fn()}
        onRefresh={vi.fn()}
      />
    );

    expect(screen.getByTestId("approval-block-reasons")).toHaveTextContent("missing_required_proof");
    // A blocked action is never preselected: the local choice is, and still needs confirming
    expect(screen.getByRole("radio", { name: /Keep Local Patch/i })).toBeChecked();
    expect(screen.getByRole("checkbox")).toBeEnabled();
    expect(screen.getByRole("button", { name: /Confirm Keep Local Patch/i })).toBeDisabled();

    // Selecting a remote action stays blocked without proof
    fireEvent.click(screen.getByRole("radio", { name: /Create Pull Request/i }));
    expect(screen.getByRole("checkbox")).toBeDisabled();
  });

  it("blocks actions on unknown major schema, legacy history, and inactive target", () => {
    const legacyResult = buildApprovalIntent(makeCandidate({ isLegacy: true }), "pr", {
      confirmed: true,
    });
    expect(legacyResult.ok).toBe(false);

    const unknownMajor = buildApprovalIntent(makeCandidate({ schemaVersion: "2.0.0" }), "local", {
      confirmed: true,
    });
    expect(unknownMajor.ok).toBe(false);

    const inactiveTarget = buildApprovalIntent(
      makeCandidate({ targetRequired: true, targetActive: false }),
      "branch",
      { confirmed: true }
    );
    expect(inactiveTarget.ok).toBe(false);
    if (!inactiveTarget.ok) {
      expect(inactiveTarget.reasons).toContain("inactive_or_revoked_target");
    }
  });
});
