import { useEffect, useRef, useState } from "react";
import { Maximize, ZoomIn, ZoomOut } from "lucide-react";
import AgentWork, { Step } from "../components/AgentWork";
import { AgentId } from "./contracts";
import { AgentDisplayStatus, ALL_AGENTS, RunStreamState } from "./events";
import { Retry, RetrySummary } from "./PipelineStatus";
import type { PipelineScene, SceneState } from "./pipelineScene";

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

export interface SceneEdge {
  from: AgentId;
  to: AgentId;
  /** idle: work has not come this way. active: it is on its way in now. done: it went through. */
  state: "idle" | "active" | "done";
}

export interface SceneAdapterProps {
  stream: RunStreamState;
  /** What each agent is doing and has produced. */
  steps?: Step[];
  webglSupported: boolean;
  prefersReducedMotion: boolean;
  retries?: Retry[];
  maxAttempts?: number;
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

// The Inspector and Infra Analyzer only work when a server is chosen, so they sit on a branch behind the main line.
const NODE_POSITIONS: Record<AgentId, [number, number, number]> = {
  repo_analyzer: [-6.6, 0, 0],
  scanner: [-3.9, 0, 0],
  inspector: [-2.7, 0, -3],
  infra_analyzer: [-0.3, 0, -3],
  coder: [1.8, 0, 0],
  reviewer: [4.2, 0, 0],
  tester: [6.6, 0, 0],
};

// Same routes as execute() in orchestr/app/services/team.py.
const ROUTES: readonly [AgentId, AgentId][] = [
  ["repo_analyzer", "scanner"],
  ["scanner", "coder"],
  ["scanner", "inspector"],
  ["inspector", "infra_analyzer"],
  ["infra_analyzer", "coder"],
  ["coder", "reviewer"],
  ["reviewer", "tester"],
];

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
 * for all 7 pipeline agents. The drawing itself is in pipelineScene.ts.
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

export function sceneEdges(stream: RunStreamState, retrying = false): SceneEdge[] {
  const codeOnly = stream.agents.inspector.status === "skipped";
  return ROUTES.map(([from, to]) => {
    const { status } = stream.agents[to];
    const wrongWay = to === "coder" && (from === "scanner") !== codeOnly;
    const reached = !["unvisited", "queued", "skipped"].includes(status) && !wrongWay;
    // On a retry the Coder's work comes back through the return pipe, not from the Scanner.
    const arriving = status === "running" && !(to === "coder" && retrying);
    return { from, to, state: !reached ? "idle" : arriving ? "active" : "done" };
  });
}

export default function SceneAdapter({
  stream,
  steps = [],
  webglSupported,
  prefersReducedMotion,
  retries = [],
  maxAttempts,
}: SceneAdapterProps) {
  const host = useRef<HTMLDivElement>(null);
  const scene = useRef<PipelineScene>();
  const [sceneFailed, setSceneFailed] = useState(false);
  const [picked, setPicked] = useState<SceneState["picked"]>(null);
  const look = (at: SceneState["picked"]) => { scene.current?.resetZoom(); setPicked(at); };
  const nodes = mapStreamToSceneNodes(stream);
  const use2DFallback = !webglSupported || prefersReducedMotion || sceneFailed;
  const fallbackReason = !webglSupported && prefersReducedMotion
    ? "WebGL is unavailable and reduced motion is preferred"
    : !webglSupported
    ? "WebGL is unavailable"
    : prefersReducedMotion
    ? "Reduced motion is preferred"
    : "The 3D view could not start";

  const retry = retries[retries.length - 1];
  const retrying = !!retry && stream.agents.coder.status === "running";
  const state: SceneState = {
    nodes, edges: sceneEdges(stream, retrying), steps, picked, retry, retrying,
    retryLabel: retry ? `Back for attempt ${retry.attempt + 1}${maxAttempts ? ` of ${maxAttempts}` : ""}` : "",
  };
  const current = steps.find(s => s.status === "running") ?? steps[steps.length - 1];
  const latest = useRef(state);
  latest.current = state;

  useEffect(() => {
    if (use2DFallback) return;
    let closed = false;
    // Three.js is large, so it is only downloaded when the map is opened.
    import("./pipelineScene").then(({ createPipelineScene }) => {
      if (closed || !host.current) return;
      scene.current = createPipelineScene(host.current, latest.current.nodes, latest.current.edges, () => setSceneFailed(true), setPicked);
      scene.current.update(latest.current);
    }).catch(() => { if (!closed) setSceneFailed(true); });
    return () => {
      closed = true;
      scene.current?.dispose();
      scene.current = undefined;
    };
  }, [use2DFallback]);

  useEffect(() => scene.current?.update(latest.current));

  return (
    <section
      aria-label={use2DFallback ? "Agents at work, 2D view" : "Agents at work, 3D view"}
      data-testid={use2DFallback ? "scene-2d-fallback" : "scene-adapter-active"}
      data-mode={use2DFallback ? "2d-fallback" : "3d"}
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
            Agents at work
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
          {use2DFallback ? "2D view" : <>3D view<span className="map-hint">, drag to turn, Ctrl + scroll to zoom</span></>}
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
          <strong>3D view is off:</strong> {fallbackReason}. This list shows the same information, and
          all pipeline details and operator actions remain available.
        </div>
      )}

      {!use2DFallback && (
        <div className="map-frame">
          {/* Screen readers get the list below instead of the drawing. */}
          <div className="map-scroll" aria-hidden="true">
            <div ref={host} className="map-canvas" data-testid="scene-canvas" />
          </div>
          <div className="map-zoom" role="group" aria-label="Zoom">
            <button type="button" aria-label="Zoom in" title="Zoom in" onClick={() => scene.current?.zoom(1.4)}><ZoomIn size={18} /></button>
            <button type="button" aria-label="Zoom out" title="Zoom out" onClick={() => scene.current?.zoom(1 / 1.4)}><ZoomOut size={18} /></button>
            <button type="button" aria-label="Reset zoom" title="Reset zoom" onClick={() => scene.current?.resetZoom()}><Maximize size={18} /></button>
          </div>
        </div>
      )}
      {!use2DFallback && current && (
        <p role="status" className="map-now"><b>{current.agent}</b> {current.title}</p>
      )}
      {!use2DFallback && (
        <div className="map-views" role="group" aria-label="Choose which agent to look at">
          <button type="button" aria-pressed={picked === null} onClick={() => look(null)}>Follow the work</button>
          <button type="button" aria-pressed={picked === "all"} onClick={() => look("all")}>Everyone</button>
          {nodes.map(node => (
            <button type="button" key={node.agent_id} aria-pressed={picked === node.agent_id} onClick={() => look(node.agent_id)}>{node.label}</button>
          ))}
        </div>
      )}

      <ul
        aria-label="Pipeline agents"
        className={use2DFallback ? undefined : "sr-only"}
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
          </li>
        ))}
      </ul>

      {use2DFallback && steps.length > 0 && <AgentWork steps={steps} />}

      <RetrySummary retries={retries} maxAttempts={maxAttempts} />
    </section>
  );
}
