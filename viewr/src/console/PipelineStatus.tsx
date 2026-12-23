import React, { useState } from "react";
import { AgentId } from "./contracts";
import {
  AgentDisplayStatus,
  ALL_AGENTS,
  isTerminalState,
  RunStreamState,
} from "./events";

export interface PipelineStatusProps {
  stream: RunStreamState;
  onRequestCancel?: () => void;
  onReconcile?: () => void;
  retries?: Retry[];
  maxAttempts?: number;
  running?: boolean;
}

export interface Retry {
  attempt: number;
  from: "coder" | "reviewer" | "tester";
}

// Grid columns of the loop, from the Coder (column 5) back from the sender.
const LOOP_COLUMNS: Record<Retry["from"], string> = { coder: "5 / 6", reviewer: "5 / 6", tester: "5 / 7" };
const LOOP_REASON: Record<Retry["from"], string> = {
  coder: "The patch did not apply",
  reviewer: "Reviewer asked for changes",
  tester: "Tester found problems",
};
const COLUMNS = "repeat(7, minmax(96px, 1fr))";

const AGENT_LABELS: Record<AgentId, string> = {
  repo_analyzer: "Repo Analyzer",
  scanner: "Scanner",
  inspector: "Inspector",
  infra_analyzer: "Infra Analyzer",
  coder: "Coder",
  reviewer: "Reviewer",
  tester: "Tester",
};

const STATUS_STYLE: Record<AgentDisplayStatus, { bg: string; color: string; label: string }> = {
  unvisited: { bg: "var(--bg-card-hover, #1e0c0d)", color: "var(--fg-dim, #957775)", label: "unvisited" },
  queued: { bg: "var(--bg-card-active, #2d1012)", color: "var(--fg-muted, #bfa3a1)", label: "queued" },
  running: { bg: "var(--accent-soft, rgba(232, 180, 160, 0.10))", color: "var(--accent, #e8b4a0)", label: "running" },
  completed: { bg: "var(--emerald-soft, rgba(74, 222, 155, 0.10))", color: "var(--emerald, #4ade9b)", label: "completed" },
  incomplete: { bg: "var(--amber-soft, rgba(245, 192, 74, 0.10))", color: "var(--amber, #f5c04a)", label: "incomplete" },
  unavailable: { bg: "var(--bg-card-hover, #1e0c0d)", color: "var(--fg-dim, #957775)", label: "unavailable" },
  failed: { bg: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", color: "var(--crimson, #ff6b4a)", label: "failed" },
  skipped: { bg: "var(--bg-card-hover, #1e0c0d)", color: "var(--fg-muted, #bfa3a1)", label: "skipped" },
  cancelled: { bg: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", color: "var(--crimson, #ff6b4a)", label: "cancelled" },
};

const HEALTH_LABEL: Record<RunStreamState["stream_health"], string> = {
  live: "LIVE SSE",
  stale: "STALE — RECONCILE NEEDED",
  reconciling: "RECONCILING GAP",
  idle: "IDLE",
};

/** Why the work went back to the Coder, in words. */
export function RetrySummary({ retries, maxAttempts }: { retries: Retry[]; maxAttempts?: number }) {
  const latest = retries[retries.length - 1];
  if (!latest) return null;
  return (
    <div role="status" data-testid="retry-summary" style={{ fontSize: 12, color: "var(--fg-main, #f5e9e6)" }}>
      {LOOP_REASON[latest.from]}, so the work went back to the Coder for attempt {latest.attempt + 1}
      {maxAttempts ? ` of ${maxAttempts}` : ""}.
      {retries.length > 1 && (
        <ol style={{ margin: "6px 0 0", paddingLeft: 18, color: "var(--fg-muted, #bfa3a1)" }}>
          {retries.map(retry => <li key={retry.attempt}>{LOOP_REASON[retry.from]}</li>)}
        </ol>
      )}
    </div>
  );
}

export default function PipelineStatus({
  stream,
  onRequestCancel,
  onReconcile,
  retries = [],
  maxAttempts,
  running = false,
}: PipelineStatusProps) {
  const [showDetails, setShowDetails] = useState(false);
  const terminal = isTerminalState(stream.state);
  const latest = retries[retries.length - 1];

  return (
    <section
      aria-label="Live Pipeline Status"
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
      <header
        style={{
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
        }}
      >
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Live 7-Agent Pipeline Board</h3>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span
            data-testid="stream-health-badge"
            style={{
              fontSize: 12,
              fontWeight: 600,
              padding: "4px 10px",
              borderRadius: 999,
              background:
                stream.stream_health === "live"
                  ? "var(--emerald-soft, rgba(74, 222, 155, 0.10))"
                  : stream.stream_health === "stale"
                  ? "var(--amber-soft, rgba(245, 192, 74, 0.10))"
                  : stream.stream_health === "reconciling"
                  ? "var(--accent-soft, rgba(232, 180, 160, 0.10))"
                  : "var(--bg-card-hover, #1e0c0d)",
              color:
                stream.stream_health === "live"
                  ? "var(--emerald, #4ade9b)"
                  : stream.stream_health === "stale"
                  ? "var(--amber, #f5c04a)"
                  : stream.stream_health === "reconciling"
                  ? "var(--accent, #e8b4a0)"
                  : "var(--fg-muted, #bfa3a1)",
            }}
          >
            {HEALTH_LABEL[stream.stream_health]}
          </span>

          {onReconcile && stream.needs_reconcile && (
            <button
              type="button"
              onClick={onReconcile}
              style={{
                padding: "5px 12px",
                borderRadius: 999,
                border: "1px solid var(--accent-border, #712428)",
                background: "var(--button, #963238)",
                color: "var(--on-button, #fff4f1)",
                cursor: "pointer",
                fontSize: 12,
              }}
            >
              Reconcile Now
            </button>
          )}

          {onRequestCancel && !terminal && (
            <button
              type="button"
              onClick={onRequestCancel}
              disabled={stream.cancellation_pending}
              style={{
                padding: "5px 12px",
                borderRadius: 999,
                border: "1px solid var(--crimson-border, rgba(255, 107, 74, 0.30))",
                background: stream.cancellation_pending ? "var(--bg-card-active, #2d1012)" : "var(--crimson-soft, rgba(255, 107, 74, 0.10))",
                color: stream.cancellation_pending ? "var(--fg-dim, #957775)" : "var(--crimson, #ff6b4a)",
                cursor: stream.cancellation_pending ? "not-allowed" : "pointer",
                fontSize: 12,
              }}
            >
              {stream.cancellation_pending ? "Cancellation Pending..." : "Cancel Run"}
            </button>
          )}
        </div>
      </header>

      {stream.cancellation_pending && !stream.cancellation_confirmed && (
        <div
          role="status"
          data-testid="cancel-pending-banner"
          style={{ padding: 10, borderRadius: 12, background: "var(--amber-soft, rgba(245, 192, 74, 0.10))", border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))", color: "var(--amber, #f5c04a)", fontSize: 13 }}
        >
          Cancellation requested — awaiting authoritative terminal confirmation from backend.
        </div>
      )}

      {stream.cancellation_confirmed && (
        <div
          role="status"
          data-testid="cancel-confirmed-banner"
          style={{ padding: 10, borderRadius: 12, background: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", border: "1px solid var(--crimson-border, rgba(255, 107, 74, 0.30))", color: "var(--crimson, #ff6b4a)", fontSize: 13 }}
        >
          Cancellation confirmed by backend. Late events are discarded and work will not resume.
        </div>
      )}

      {stream.needs_reconcile && (
        <div
          role="alert"
          data-testid="gap-warning-banner"
          style={{ padding: 10, borderRadius: 12, background: "var(--amber-soft, rgba(245, 192, 74, 0.10))", border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))", color: "var(--amber, #f5c04a)", fontSize: 12 }}
        >
          {stream.missing_seqs.length > 0 ? (
            <>
              Sequence gap detected — missing seq{" "}
              <code>{stream.missing_seqs.join(", ")}</code>. Reconciliation required.
            </>
          ) : (
            <>Stream is stale (no heartbeat/event received). Reconciliation required.</>
          )}
        </div>
      )}

      <div style={{ overflowX: "auto", paddingTop: 8 }}>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: COLUMNS,
        }}
      >
        {ALL_AGENTS.map((agentId) => {
          const entry = stream.agents[agentId];
          const style = STATUS_STYLE[entry.status];
          return (
            <article
              key={agentId}
              data-testid={`agent-card-${agentId}`}
              style={{
                position: "relative",
                borderTop: "2px solid var(--border-subtle, #341416)",
                padding: "16px 10px 0 0",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <span
                aria-hidden="true"
                style={{ position: "absolute", top: -7, left: 0, width: 12, height: 12, borderRadius: "50%", background: style.color }}
              />
              <strong style={{ fontSize: 13 }}>{AGENT_LABELS[agentId]}</strong>
              <span
                data-testid={`agent-status-${agentId}`}
                style={{
                  alignSelf: "flex-start",
                  fontSize: 12,
                  padding: "2px 8px",
                  borderRadius: 999,
                  background: style.bg,
                  color: style.color,
                }}
              >
                {style.label}
              </span>
              <span hidden={!showDetails} style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
                {entry.last_summary}
                {entry.attempt !== null ? ` (attempt #${entry.attempt})` : ""}
              </span>
            </article>
          );
        })}
      </div>
      {latest && (
        <div aria-hidden="true" style={{ display: "grid", gridTemplateColumns: COLUMNS, marginTop: 8 }}>
          <div
            data-testid={`retry-loop-${latest.from}`}
            style={{
              gridColumn: LOOP_COLUMNS[latest.from],
              position: "relative",
              height: 24,
              marginLeft: 6,
              // Ends under the sender's dot; a Coder retry is a short loop under its own dot.
              ...(latest.from === "coder" ? { width: 40 } : { marginRight: -6 }),
              color: "var(--accent, #e8b4a0)",
            }}
          >
            <svg width="100%" height="24" viewBox="0 0 100 24" preserveAspectRatio="none" style={{ display: "block", overflow: "visible" }}>
              <path className={running ? "retry-flow" : undefined} d="M100 0 V22 H0 V4" fill="none" stroke="currentColor"
                strokeWidth="2" strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />
            </svg>
            <span style={{ position: "absolute", top: -3, left: -5, borderLeft: "5px solid transparent", borderRight: "5px solid transparent", borderBottom: "8px solid currentColor" }} />
          </div>
        </div>
      )}
      </div>
      <RetrySummary retries={retries} maxAttempts={maxAttempts} />

      <details onToggle={e => setShowDetails(e.currentTarget.open)} style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
        <summary style={{ cursor: "pointer" }}>Agent details</summary>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 8 }}>
          <span>Run <code>{stream.run_id}</code></span>
          <span>State: <strong data-testid="pipeline-state">{stream.state}</strong></span>
          <span>Last Seq: <code data-testid="pipeline-last-seq">{stream.last_seq}</code></span>
          <span>Events applied: {stream.events.length}</span>
          <span>Duplicates ignored: {stream.duplicate_count}</span>
          <span>Late/out-of-order ignored: {stream.ignored_late_count}</span>
        </div>
      </details>
    </section>
  );
}
