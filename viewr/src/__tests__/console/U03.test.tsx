import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CONTRACT_SCHEMA_VERSION, PipelineEvent } from "../../console/contracts";
import {
  applyPipelineEvent,
  createInitialStreamState,
  detectSilentStream,
  reconcileFromSnapshot,
  requestCancellation,
} from "../../console/events";
import PipelineStatus from "../../console/PipelineStatus";

afterEach(() => {
  cleanup();
});

function makeEvent(overrides: Partial<PipelineEvent> & { seq: number }): PipelineEvent {
  return {
    schema_version: CONTRACT_SCHEMA_VERSION,
    run_id: "run-a",
    at: "2026-12-22T01:00:00Z",
    type: "transition",
    state: "analyzing_repo",
    summary_redacted: `Event seq ${overrides.seq}`,
    evidence_refs: [],
    ...overrides,
  };
}

describe("U03 event reducer and live 7-agent board", () => {
  it("renders all 7 agents defaulting to unvisited (never successful)", () => {
    const stream = createInitialStreamState("run-a");
    render(<PipelineStatus stream={stream} />);

    for (const id of [
      "repo_analyzer",
      "scanner",
      "inspector",
      "infra_analyzer",
      "coder",
      "reviewer",
      "tester",
    ]) {
      expect(screen.getByTestId(`agent-status-${id}`)).toHaveTextContent("unvisited");
    }
  });

  it("handles C4: replay seq 2, omit seq 3, receive seq 4 after cancellation without resuming", () => {
    let s = createInitialStreamState("run-a");
    s = applyPipelineEvent(
      s,
      makeEvent({ seq: 1, type: "agent_start", state: "analyzing_repo", agent_id: "repo_analyzer", agent_status: "running", request_id: "r1", attempt: 1 })
    );
    s = applyPipelineEvent(
      s,
      makeEvent({ seq: 2, type: "agent_end", state: "scanning_app", agent_id: "repo_analyzer", agent_status: "completed", request_id: "r1", attempt: 1 })
    );

    // Duplicate replay of seq 2 must not duplicate effects
    s = applyPipelineEvent(
      s,
      makeEvent({ seq: 2, type: "agent_end", state: "scanning_app", agent_id: "repo_analyzer", agent_status: "completed", request_id: "r1", attempt: 1 })
    );
    expect(s.duplicate_count).toBe(1);
    expect(s.events.length).toBe(2);

    // User requests cancel -> stays pending until authoritative terminal event
    s = requestCancellation(s);
    expect(s.cancellation_pending).toBe(true);
    expect(s.cancellation_confirmed).toBe(false);

    // Skip seq 3, receive seq 4 confirming cancellation
    s = applyPipelineEvent(
      s,
      makeEvent({ seq: 4, type: "cancellation", state: "cancelled", summary_redacted: "Run cancelled" })
    );
    expect(s.missing_seqs).toEqual([3]);
    expect(s.needs_reconcile).toBe(true);
    expect(s.state).toBe("cancelled");
    expect(s.cancellation_pending).toBe(false);
    expect(s.cancellation_confirmed).toBe(true);

    // Late non-terminal event after cancel must NOT resume work
    s = applyPipelineEvent(
      s,
      makeEvent({ seq: 5, type: "agent_start", state: "patching", agent_id: "coder", agent_status: "running", request_id: "r2", attempt: 1 })
    );
    expect(s.state).toBe("cancelled");
    expect(s.agents.coder.status).toBe("unvisited");
    expect(s.ignored_late_count).toBe(1);

    // Reconcile clears gap without regressing cancelled terminal state
    s = reconcileFromSnapshot(s, { run_id: "run-a", state: "cancelled", last_seq: 5, cancelled: true });
    expect(s.state).toBe("cancelled");
    expect(s.missing_seqs).toEqual([]);
    expect(s.needs_reconcile).toBe(false);
  });

  it("never regresses state on out-of-order late updates", () => {
    let s = createInitialStreamState("run-a");
    s = applyPipelineEvent(s, makeEvent({ seq: 1, state: "analyzing_repo" }));
    s = applyPipelineEvent(s, makeEvent({ seq: 3, state: "patching", agent_id: "coder", agent_status: "running", request_id: "r1", attempt: 1 }));
    expect(s.missing_seqs).toEqual([2]);

    // Late seq 2 arrives — fills gap record without rewinding state from patching
    s = applyPipelineEvent(s, makeEvent({ seq: 2, state: "scanning_app" }));
    expect(s.state).toBe("patching");
    expect(s.missing_seqs).toEqual([]);
    expect(s.needs_reconcile).toBe(false);
    expect(s.ignored_late_count).toBe(1);
  });

  it("detects silent streams and keeps failed/unvisited agents distinct from completed", () => {
    let s = createInitialStreamState("run-a");
    s = applyPipelineEvent(
      s,
      makeEvent({ seq: 1, state: "scanning_app", agent_id: "scanner", agent_status: "failed", request_id: "r1", attempt: 1, summary_redacted: "Semgrep error" }),
      1000
    );
    s = detectSilentStream(s, 20000, 15000);
    expect(s.stream_health).toBe("stale");
    expect(s.needs_reconcile).toBe(true);

    const onReconcile = vi.fn();
    render(<PipelineStatus stream={s} onReconcile={onReconcile} />);
    expect(screen.getByTestId("stream-health-badge")).toHaveTextContent("STALE — RECONCILE NEEDED");
    expect(screen.getByTestId("agent-status-scanner")).toHaveTextContent("failed");
    expect(screen.getByTestId("agent-status-inspector")).toHaveTextContent("unvisited");

    fireEvent.click(screen.getByRole("button", { name: /Reconcile Now/i }));
    expect(onReconcile).toHaveBeenCalledTimes(1);
  });

  it("shows pending cancellation banner until confirmed", () => {
    let s = createInitialStreamState("run-a");
    s = applyPipelineEvent(s, makeEvent({ seq: 1, state: "scanning_app" }));
    s = requestCancellation(s);

    render(<PipelineStatus stream={s} onRequestCancel={vi.fn()} />);
    expect(screen.getByTestId("cancel-pending-banner")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Cancellation Pending/i })).toBeDisabled();
  });
});
