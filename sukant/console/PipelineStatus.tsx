import React from "react";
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
}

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
  unvisited: { bg: "#1e293b", color: "#94a3b8", label: "unvisited" },
  queued: { bg: "#334155", color: "#cbd5e1", label: "queued" },
  running: { bg: "#1d4ed8", color: "#f8fafc", label: "running" },
  completed: { bg: "#065f46", color: "#ecfdf5", label: "completed" },
  incomplete: { bg: "#78350f", color: "#fef3c7", label: "incomplete" },
  unavailable: { bg: "#3f3f46", color: "#e4e4e7", label: "unavailable" },
  failed: { bg: "#7f1d1d", color: "#fee2e2", label: "failed" },
  skipped: { bg: "#334155", color: "#e2e8f0", label: "skipped" },
  cancelled: { bg: "#581c87", color: "#f3e8ff", label: "cancelled" },
};

const HEALTH_LABEL: Record<RunStreamState["stream_health"], string> = {
  live: "LIVE SSE",
  stale: "STALE — RECONCILE NEEDED",
  reconciling: "RECONCILING GAP",
  idle: "IDLE",
};

export default function PipelineStatus({
  stream,
  onRequestCancel,
  onReconcile,
}: PipelineStatusProps) {
  const terminal = isTerminalState(stream.state);

  return (
    <section
      aria-label="Live Pipeline Status"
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
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "#94a3b8" }}>
            Run <code>{stream.run_id}</code> · State:{" "}
            <strong data-testid="pipeline-state">{stream.state}</strong> · Last Seq:{" "}
            <code data-testid="pipeline-last-seq">{stream.last_seq}</code>
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span
            data-testid="stream-health-badge"
            style={{
              fontSize: 11,
              fontWeight: 600,
              padding: "4px 8px",
              borderRadius: 999,
              background:
                stream.stream_health === "live"
                  ? "#065f46"
                  : stream.stream_health === "stale"
                  ? "#7c2d12"
                  : stream.stream_health === "reconciling"
                  ? "#1e40af"
                  : "#334155",
              color: "#f8fafc",
            }}
          >
            {HEALTH_LABEL[stream.stream_health]}
          </span>

          {onReconcile && stream.needs_reconcile && (
            <button
              type="button"
              onClick={onReconcile}
              style={{
                padding: "5px 10px",
                borderRadius: 6,
                border: "1px solid #3b82f6",
                background: "#1e3a8a",
                color: "#f8fafc",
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
                padding: "5px 10px",
                borderRadius: 6,
                border: "1px solid #ef4444",
                background: stream.cancellation_pending ? "#475569" : "#991b1b",
                color: "#f8fafc",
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
          style={{ padding: 10, borderRadius: 6, background: "#78350f", color: "#fef3c7", fontSize: 13 }}
        >
          Cancellation requested — awaiting authoritative terminal confirmation from backend.
        </div>
      )}

      {stream.cancellation_confirmed && (
        <div
          role="status"
          data-testid="cancel-confirmed-banner"
          style={{ padding: 10, borderRadius: 6, background: "#581c87", color: "#f3e8ff", fontSize: 13 }}
        >
          Cancellation confirmed by backend. Late events are discarded and work will not resume.
        </div>
      )}

      {stream.needs_reconcile && (
        <div
          role="alert"
          data-testid="gap-warning-banner"
          style={{ padding: 10, borderRadius: 6, background: "#7c2d12", color: "#ffedd5", fontSize: 12 }}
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

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))",
          gap: 10,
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
                border: "1px solid #334155",
                borderRadius: 8,
                padding: 10,
                background: "#020617",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                <strong style={{ fontSize: 13 }}>{AGENT_LABELS[agentId]}</strong>
                <span
                  data-testid={`agent-status-${agentId}`}
                  style={{
                    fontSize: 11,
                    padding: "2px 6px",
                    borderRadius: 999,
                    background: style.bg,
                    color: style.color,
                  }}
                >
                  {style.label}
                </span>
              </div>
              <span style={{ fontSize: 11, color: "#94a3b8" }}>
                {entry.last_summary}
                {entry.attempt !== null ? ` (attempt #${entry.attempt})` : ""}
              </span>
            </article>
          );
        })}
      </div>

      <div style={{ fontSize: 11, color: "#94a3b8", display: "flex", gap: 16, flexWrap: "wrap" }}>
        <span>Events applied: {stream.events.length}</span>
        <span>Duplicates ignored: {stream.duplicate_count}</span>
        <span>Late/out-of-order ignored: {stream.ignored_late_count}</span>
      </div>
    </section>
  );
}
