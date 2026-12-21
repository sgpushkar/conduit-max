import {
  AgentId,
  ExecutionState,
  LifecycleEventStatus,
  PipelineEvent,
  TERMINAL_STATES,
} from "./contracts";

export const ALL_AGENTS: readonly AgentId[] = [
  "repo_analyzer",
  "scanner",
  "inspector",
  "infra_analyzer",
  "coder",
  "reviewer",
  "tester",
] as const;

export type AgentDisplayStatus = LifecycleEventStatus | "unvisited";

export type StreamHealth = "idle" | "live" | "stale" | "reconciling";

export interface AgentBoardEntry {
  agent_id: AgentId;
  status: AgentDisplayStatus;
  attempt: number | null;
  request_id: string | null;
  last_summary: string;
}

export interface RunStreamState {
  run_id: string;
  state: ExecutionState;
  last_seq: number;
  seen_seqs: number[];
  missing_seqs: number[];
  needs_reconcile: boolean;
  reconciling: boolean;
  stream_health: StreamHealth;
  last_event_at_ms: number | null;
  cancellation_pending: boolean;
  cancellation_confirmed: boolean;
  ignored_late_count: number;
  duplicate_count: number;
  agents: Record<AgentId, AgentBoardEntry>;
  events: PipelineEvent[];
}

export interface AuthoritativeSnapshot {
  run_id: string;
  state: ExecutionState;
  last_seq: number;
  cancelled?: boolean;
  agents?: Partial<Record<AgentId, { status: AgentDisplayStatus; attempt?: number; summary?: string }>>;
}

export function isTerminalState(state: ExecutionState): boolean {
  return TERMINAL_STATES.includes(state);
}

export function createInitialAgents(): Record<AgentId, AgentBoardEntry> {
  return {
    repo_analyzer: { agent_id: "repo_analyzer", status: "unvisited", attempt: null, request_id: null, last_summary: "Not visited" },
    scanner: { agent_id: "scanner", status: "unvisited", attempt: null, request_id: null, last_summary: "Not visited" },
    inspector: { agent_id: "inspector", status: "unvisited", attempt: null, request_id: null, last_summary: "Not visited" },
    infra_analyzer: { agent_id: "infra_analyzer", status: "unvisited", attempt: null, request_id: null, last_summary: "Not visited" },
    coder: { agent_id: "coder", status: "unvisited", attempt: null, request_id: null, last_summary: "Not visited" },
    reviewer: { agent_id: "reviewer", status: "unvisited", attempt: null, request_id: null, last_summary: "Not visited" },
    tester: { agent_id: "tester", status: "unvisited", attempt: null, request_id: null, last_summary: "Not visited" },
  };
}

export function createInitialStreamState(runId: string): RunStreamState {
  return {
    run_id: runId,
    state: "queued",
    last_seq: 0,
    seen_seqs: [],
    missing_seqs: [],
    needs_reconcile: false,
    reconciling: false,
    stream_health: "idle",
    last_event_at_ms: null,
    cancellation_pending: false,
    cancellation_confirmed: false,
    ignored_late_count: 0,
    duplicate_count: 0,
    agents: createInitialAgents(),
    events: [],
  };
}

export function applyPipelineEvent(
  prev: RunStreamState,
  event: PipelineEvent,
  nowMs: number = Date.now()
): RunStreamState {
  // Ignore events belonging to another run
  if (event.run_id !== prev.run_id) {
    return prev;
  }

  // Deduplicate already-seen sequence numbers
  if (prev.seen_seqs.includes(event.seq)) {
    return {
      ...prev,
      duplicate_count: prev.duplicate_count + 1,
    };
  }

  // Check for sequence gap (only for forward jumps)
  const expectedNext = prev.last_seq + 1;
  const newMissing: number[] = [];
  if (event.seq > expectedNext) {
    for (let s = expectedNext; s < event.seq; s++) {
      if (!prev.seen_seqs.includes(s) && !prev.missing_seqs.includes(s)) {
        newMissing.push(s);
      }
    }
  }

  const isOutOfOrder = event.seq < prev.last_seq;
  const wasTerminal = isTerminalState(prev.state);

  // Never regress a terminal state or apply an out-of-order event that rewinds lifecycle
  if (wasTerminal && !isTerminalState(event.state)) {
    const remainingMissing = prev.missing_seqs.filter((m) => m !== event.seq);
    const updatedMissing = [...remainingMissing, ...newMissing].sort((a, b) => a - b);
    return {
      ...prev,
      seen_seqs: [...prev.seen_seqs, event.seq].sort((a, b) => a - b),
      missing_seqs: updatedMissing,
      needs_reconcile: prev.needs_reconcile || updatedMissing.length > 0,
      ignored_late_count: prev.ignored_late_count + 1,
    };
  }

  if (isOutOfOrder) {
    // Track that the gap was filled without regressing current state or agent status
    const remainingMissing = prev.missing_seqs.filter((m) => m !== event.seq);
    const mergedEvents = [...prev.events, event].sort((a, b) => a.seq - b.seq);
    return {
      ...prev,
      seen_seqs: [...prev.seen_seqs, event.seq].sort((a, b) => a - b),
      missing_seqs: remainingMissing,
      needs_reconcile: remainingMissing.length > 0,
      ignored_late_count: prev.ignored_late_count + 1,
      events: mergedEvents,
    };
  }

  // Forward event — apply state transition and optional agent status update
  const nextAgents: Record<AgentId, AgentBoardEntry> = { ...prev.agents };
  if (event.agent_id && event.agent_status && event.agent_id in nextAgents) {
    const currentAgent = nextAgents[event.agent_id];
    nextAgents[event.agent_id] = {
      ...currentAgent,
      status: event.agent_status,
      attempt: event.attempt ?? currentAgent.attempt,
      request_id: event.request_id ?? currentAgent.request_id,
      last_summary: event.summary_redacted,
    };
  }

  const nextState: ExecutionState =
    prev.cancellation_confirmed && !isTerminalState(event.state) ? "cancelled" : event.state;

  const cancellationConfirmed = prev.cancellation_confirmed || nextState === "cancelled";
  const cancellationPending = cancellationConfirmed
    ? false
    : prev.cancellation_pending || (event.type === "cancellation" && !isTerminalState(nextState));

  const mergedMissing = [...prev.missing_seqs.filter((m) => m !== event.seq), ...newMissing].sort(
    (a, b) => a - b
  );
  const nextStreamHealth: StreamHealth = isTerminalState(nextState)
    ? "idle"
    : mergedMissing.length > 0
    ? "reconciling"
    : "live";

  return {
    ...prev,
    state: nextState,
    last_seq: Math.max(prev.last_seq, event.seq),
    seen_seqs: [...prev.seen_seqs, event.seq].sort((a, b) => a - b),
    missing_seqs: mergedMissing,
    needs_reconcile: mergedMissing.length > 0,
    reconciling: mergedMissing.length > 0 ? true : prev.reconciling,
    stream_health: nextStreamHealth,
    last_event_at_ms: nowMs,
    cancellation_pending: cancellationPending,
    cancellation_confirmed: cancellationConfirmed,
    agents: nextAgents,
    events: [...prev.events, event].sort((a, b) => a.seq - b.seq),
  };
}

export function requestCancellation(prev: RunStreamState): RunStreamState {
  if (isTerminalState(prev.state) || prev.cancellation_confirmed) {
    return prev;
  }
  return {
    ...prev,
    cancellation_pending: true,
  };
}

export function detectSilentStream(
  prev: RunStreamState,
  nowMs: number,
  thresholdMs = 15000
): RunStreamState {
  if (isTerminalState(prev.state) || prev.state === "awaiting_approval") {
    return prev;
  }
  if (prev.last_event_at_ms === null) {
    return prev;
  }
  if (nowMs - prev.last_event_at_ms >= thresholdMs) {
    return {
      ...prev,
      stream_health: "stale",
      needs_reconcile: true,
    };
  }
  return prev;
}

export function reconcileFromSnapshot(
  prev: RunStreamState,
  snapshot: AuthoritativeSnapshot,
  nowMs: number = Date.now()
): RunStreamState {
  if (snapshot.run_id !== prev.run_id) {
    return prev;
  }

  // Never regress an already-confirmed terminal state back to active
  const nextState: ExecutionState =
    isTerminalState(prev.state) && !isTerminalState(snapshot.state) ? prev.state : snapshot.state;

  const cancellationConfirmed = prev.cancellation_confirmed || Boolean(snapshot.cancelled) || nextState === "cancelled";

  const nextAgents: Record<AgentId, AgentBoardEntry> = { ...prev.agents };
  if (snapshot.agents) {
    for (const agentId of ALL_AGENTS) {
      const incoming = snapshot.agents[agentId];
      if (incoming) {
        nextAgents[agentId] = {
          ...nextAgents[agentId],
          status: incoming.status,
          attempt: incoming.attempt ?? nextAgents[agentId].attempt,
          last_summary: incoming.summary ?? nextAgents[agentId].last_summary,
        };
      }
    }
  }

  return {
    ...prev,
    state: nextState,
    last_seq: Math.max(prev.last_seq, snapshot.last_seq),
    missing_seqs: [],
    needs_reconcile: false,
    reconciling: false,
    stream_health: isTerminalState(nextState) ? "idle" : "live",
    last_event_at_ms: nowMs,
    cancellation_pending: cancellationConfirmed ? false : prev.cancellation_pending,
    cancellation_confirmed: cancellationConfirmed,
    agents: nextAgents,
  };
}
