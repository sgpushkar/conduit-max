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
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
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
                border: "1px solid var(--border-subtle, #341416)",
                borderRadius: 12,
                padding: 10,
                background: "var(--bg-input, #0f0708)",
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
                    padding: "2px 8px",
                    borderRadius: 999,
                    background: style.bg,
                    color: style.color,
                  }}
                >
                  {style.label}
                </span>
              </div>
              <span style={{ fontSize: 11, color: "var(--fg-muted, #bfa3a1)" }}>
                {entry.last_summary}
                {entry.attempt !== null ? ` (attempt #${entry.attempt})` : ""}
              </span>
            </article>
          );
        })}
      </div>

      <div style={{ fontSize: 11, color: "var(--fg-muted, #bfa3a1)", display: "flex", gap: 16, flexWrap: "wrap" }}>
        <span>Events applied: {stream.events.length}</span>
        <span>Duplicates ignored: {stream.duplicate_count}</span>
        <span>Late/out-of-order ignored: {stream.ignored_late_count}</span>
      </div>
    </section>
  );
}
