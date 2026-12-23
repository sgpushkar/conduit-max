import React from "react";
import { AgentId } from "./contracts";
import { AgentDisplayStatus, ALL_AGENTS, RunStreamState } from "./events";

export interface SceneNodeDescriptor {
  agent_id: AgentId;
  label: string;
  status: AgentDisplayStatus;
  attempt: number | null;
  request_id: string | null;
  summary: string;
  position: [number, number, number];
  color: string;
  badgeBg: string;
  badgeColor: string;
  pulse: boolean;
}

export interface SceneDeferralRecord {
  readonly feature: string;
  readonly status: "deferred";
  readonly renderer: "adapter_only";
  readonly reasons: readonly string[];
  readonly fallback: string;
  readonly actions_affected: false;
}

export const SCENE_DEFERRAL_RECORD: SceneDeferralRecord = {
  feature: "optional_3d_pipeline_scene",
  status: "deferred",
  renderer: "adapter_only",
  reasons: [
    "No direct three or @react-three/fiber dependency is bundled in the console core.",
    "WebGL may be unavailable, disabled, or software-limited in operator browsers.",
    "Users with prefers-reduced-motion must receive a static, accessible 2D status view.",
  ],
  fallback: "Complete accessible 2D agent status list synchronized 1-to-1 with RunStreamState.",
  actions_affected: false,
} as const;

export interface SceneAdapterProps {
  stream: RunStreamState;
  webglSupported: boolean;
  prefersReducedMotion: boolean;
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

const NODE_POSITIONS: Record<AgentId, [number, number, number]> = {
  repo_analyzer: [-6, 0, 0],
  scanner: [-4, 1, 0],
  inspector: [-2, -1, 0],
  infra_analyzer: [0, 0, 0],
  coder: [2, 0, 0],
  reviewer: [4, 1, 0],
  tester: [6, 0, 0],
};

const STATUS_VISUALS: Record<
  AgentDisplayStatus,
  { color: string; badgeBg: string; badgeColor: string; label: string }
> = {
  unvisited: { color: "var(--fg-dim, #957775)", badgeBg: "var(--bg-card-hover, #1e0c0d)", badgeColor: "var(--fg-dim, #957775)", label: "unvisited" },
  queued: { color: "var(--fg-muted, #bfa3a1)", badgeBg: "var(--bg-card-active, #2d1012)", badgeColor: "var(--fg-muted, #bfa3a1)", label: "queued" },
  running: { color: "var(--accent, #e8b4a0)", badgeBg: "var(--accent-soft, rgba(232, 180, 160, 0.10))", badgeColor: "var(--accent, #e8b4a0)", label: "running" },
  completed: { color: "var(--emerald, #4ade9b)", badgeBg: "var(--emerald-soft, rgba(74, 222, 155, 0.10))", badgeColor: "var(--emerald, #4ade9b)", label: "completed" },
  incomplete: { color: "var(--amber, #f5c04a)", badgeBg: "var(--amber-soft, rgba(245, 192, 74, 0.10))", badgeColor: "var(--amber, #f5c04a)", label: "incomplete" },
  unavailable: { color: "var(--fg-dim, #957775)", badgeBg: "var(--bg-card-hover, #1e0c0d)", badgeColor: "var(--fg-dim, #957775)", label: "unavailable" },
  failed: { color: "var(--crimson, #ff6b4a)", badgeBg: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", badgeColor: "var(--crimson, #ff6b4a)", label: "failed" },
  skipped: { color: "var(--fg-muted, #bfa3a1)", badgeBg: "var(--bg-card-hover, #1e0c0d)", badgeColor: "var(--fg-muted, #bfa3a1)", label: "skipped" },
  cancelled: { color: "var(--crimson, #ff6b4a)", badgeBg: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", badgeColor: "var(--crimson, #ff6b4a)", label: "cancelled" },
};

/**
 * Pure event-driven adapter mapping RunStreamState 1-to-1 to scene node descriptors
 * for all 7 pipeline agents without importing any 3D runtime library.
 */
export function mapStreamToSceneNodes(stream: RunStreamState): SceneNodeDescriptor[] {
  return ALL_AGENTS.map((agentId) => {
    const entry = stream.agents[agentId];
    const visual = STATUS_VISUALS[entry.status];
    return {
      agent_id: agentId,
      label: AGENT_LABELS[agentId],
      status: entry.status,
      attempt: entry.attempt,
      request_id: entry.request_id,
      summary: entry.last_summary,
      position: NODE_POSITIONS[agentId],
      color: visual.color,
      badgeBg: visual.badgeBg,
      badgeColor: visual.badgeColor,
      pulse: entry.status === "running",
    };
  });
}

export default function SceneAdapter({
  stream,
  webglSupported,
  prefersReducedMotion,
}: SceneAdapterProps) {
  const nodes = mapStreamToSceneNodes(stream);
  const use2DFallback = !webglSupported || prefersReducedMotion;
  const fallbackReason = !webglSupported && prefersReducedMotion
    ? "WebGL is unavailable and reduced motion is preferred"
    : !webglSupported
    ? "WebGL is unavailable"
    : "Reduced motion is preferred";

  return (
    <section
      aria-label={use2DFallback ? "Accessible 2D Pipeline Scene Fallback" : "3D Pipeline Scene Adapter"}
      data-testid={use2DFallback ? "scene-2d-fallback" : "scene-adapter-active"}
      data-mode={use2DFallback ? "2d-fallback" : "adapter-ready"}
      style={{
        border: "1px solid var(--border-subtle, #341416)",
        borderRadius: 18,
        padding: 16,
        background: "var(--bg-card, #170a0b)",
        color: "var(--fg-main, #f5e9e6)",
        display: "flex",
        flexDirection: "column",
        gap: 12,
        minWidth: 0,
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
        <div style={{ minWidth: 0 }}>
          <h3 style={{ margin: 0, fontSize: 16 }}>
            {use2DFallback ? "2D Pipeline Status Fallback" : "Optional 3D Scene Adapter"}
          </h3>
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)", overflowWrap: "anywhere" }}>
            Run <code>{stream.run_id}</code> · State:{" "}
            <strong data-testid="scene-run-state">{stream.state}</strong> · Seq:{" "}
            <code data-testid="scene-last-seq">{stream.last_seq}</code>
          </p>
        </div>

        <span
          data-testid="scene-mode-badge"
          style={{
            fontSize: 12,
            fontWeight: 600,
            padding: "4px 10px",
            borderRadius: 999,
            background: use2DFallback ? "var(--bg-card-hover, #1e0c0d)" : "var(--accent-soft, rgba(232, 180, 160, 0.10))",
            border: `1px solid ${use2DFallback ? "var(--border-subtle, #341416)" : "var(--accent-border, #712428)"}`,
            color: use2DFallback ? "var(--fg-muted, #bfa3a1)" : "var(--accent, #e8b4a0)",
          }}
        >
          {use2DFallback ? "2D Fallback (3D Deferred)" : "Adapter Active (No WebGL Bundle)"}
        </span>
      </header>

      {use2DFallback && (
        <div
          role="status"
          data-testid="scene-deferral-notice"
          style={{
            padding: 10,
            borderRadius: 12,
            background: "var(--bg-card-hover, #1e0c0d)",
            border: "1px solid var(--border-subtle, #341416)",
            color: "var(--fg-main, #f5e9e6)",
            fontSize: 12,
          }}
        >
          <strong>Optional 3D scene deferred/disabled:</strong> {fallbackReason}. Showing complete
          accessible 2D status list — all pipeline details and operator actions remain available.
        </div>
      )}

      {!use2DFallback && (
        <div
          role="status"
          data-testid="scene-adapter-notice"
          style={{
            padding: 10,
            borderRadius: 12,
            background: "var(--bg-input, #0f0708)",
            border: "1px solid var(--border-subtle, #341416)",
            color: "var(--fg-muted, #bfa3a1)",
            fontSize: 12,
          }}
        >
          Event-driven scene adapter synced 1-to-1 with board state (optional 3D renderer deferred;
          all node statuses remain readable as text).
        </div>
      )}

      <ul
        aria-label="Pipeline agent scene nodes"
        style={{
          listStyle: "none",
          margin: 0,
          padding: 0,
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
          gap: 10,
        }}
      >
        {nodes.map((node) => (
          <li
            key={node.agent_id}
            data-testid={`scene-node-${node.agent_id}`}
            data-status={node.status}
            data-pulse={String(node.pulse)}
            style={{
              border: "1px solid var(--border-subtle, #341416)",
              borderRadius: 12,
              padding: 10,
              background: "var(--bg-input, #0f0708)",
              display: "flex",
              flexDirection: "column",
              gap: 6,
              minWidth: 0,
            }}
          >
            <div
              style={{
                display: "flex",
                flexWrap: "wrap",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 6,
              }}
            >
              <strong style={{ fontSize: 13 }}>{node.label}</strong>
              <span
                data-testid={`scene-node-status-${node.agent_id}`}
                style={{
                  fontSize: 12,
                  padding: "2px 8px",
                  borderRadius: 999,
                  background: node.badgeBg,
                  color: node.badgeColor,
                }}
              >
                {node.status}
              </span>
            </div>
            <span style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)", overflowWrap: "anywhere" }}>
              {node.summary}
              {node.attempt !== null ? ` (attempt #${node.attempt})` : ""}
            </span>
            {!use2DFallback && (
              <span style={{ fontSize: 12, color: "var(--fg-dim, #957775)" }}>
                coords: [{node.position.join(", ")}] · pulse: {node.pulse ? "active" : "static"}
              </span>
            )}
          </li>
        ))}
      </ul>

      <footer
        style={{
          fontSize: 12,
          color: "var(--fg-muted, #bfa3a1)",
          display: "flex",
          flexWrap: "wrap",
          gap: 12,
        }}
      >
        <span>Deferral status: {SCENE_DEFERRAL_RECORD.status}</span>
        <span>Actions affected: {SCENE_DEFERRAL_RECORD.actions_affected ? "yes" : "no"}</span>
        <span>Nodes mapped: {nodes.length} / {ALL_AGENTS.length}</span>
      </footer>
    </section>
  );
}
