import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { CONTRACT_SCHEMA_VERSION, PipelineEvent } from "../../console/contracts";
import { ALL_AGENTS, applyPipelineEvent, createInitialStreamState } from "../../console/events";
import SceneAdapter, { mapStreamToSceneNodes, SCENE_DEFERRAL_RECORD } from "../../console/SceneAdapter";

afterEach(() => {
  cleanup();
});

function makeEvent(overrides: Partial<PipelineEvent> & { seq: number }): PipelineEvent {
  return {
    schema_version: CONTRACT_SCHEMA_VERSION,
    run_id: "run-u07",
    at: "2026-12-22T01:00:00Z",
    type: "agent_end",
    state: "scanning_app",
    summary_redacted: `Event seq ${overrides.seq}`,
    evidence_refs: [],
    ...overrides,
  };
}

describe("U07 accessible console and optional 3D scene adapter", () => {
  it("maps RunStreamState 1-to-1 to scene nodes across all 7 agents and statuses", () => {
    let stream = createInitialStreamState("run-u07");
    stream = applyPipelineEvent(
      stream,
      makeEvent({ seq: 1, state: "analyzing_repo", agent_id: "repo_analyzer", agent_status: "completed", attempt: 1, request_id: "req-1", summary_redacted: "Repo mapped" })
    );
    stream = applyPipelineEvent(
      stream,
      makeEvent({ seq: 2, state: "scanning_app", agent_id: "scanner", agent_status: "running", attempt: 1, request_id: "req-2", summary_redacted: "Scanning code" })
    );
    stream = applyPipelineEvent(
      stream,
      makeEvent({ seq: 3, state: "inspecting_infra", agent_id: "inspector", agent_status: "failed", attempt: 2, request_id: "req-3", summary_redacted: "SSH unavailable" })
    );
    stream = applyPipelineEvent(
      stream,
      makeEvent({ seq: 4, state: "cancelled", type: "cancellation", agent_id: "infra_analyzer", agent_status: "cancelled", attempt: 1, request_id: "req-4", summary_redacted: "Cancelled by user" })
    );

    const nodes = mapStreamToSceneNodes(stream);
    expect(nodes).toHaveLength(7);

    // Every agent matches RunStreamState 1-to-1
    for (const agentId of ALL_AGENTS) {
      const node = nodes.find((n) => n.agent_id === agentId);
      expect(node).toBeDefined();
      expect(node!.status).toBe(stream.agents[agentId].status);
      expect(node!.attempt).toBe(stream.agents[agentId].attempt);
      expect(node!.request_id).toBe(stream.agents[agentId].request_id);
      expect(node!.summary).toBe(stream.agents[agentId].last_summary);
    }

    expect(nodes.find((n) => n.agent_id === "repo_analyzer")!.status).toBe("completed");
    expect(nodes.find((n) => n.agent_id === "scanner")!.status).toBe("running");
    expect(nodes.find((n) => n.agent_id === "scanner")!.pulse).toBe(true);
    expect(nodes.find((n) => n.agent_id === "inspector")!.status).toBe("failed");
    expect(nodes.find((n) => n.agent_id === "infra_analyzer")!.status).toBe("cancelled");
    expect(nodes.find((n) => n.agent_id === "coder")!.status).toBe("unvisited");
    expect(nodes.find((n) => n.agent_id === "reviewer")!.status).toBe("unvisited");
    expect(nodes.find((n) => n.agent_id === "tester")!.status).toBe("unvisited");
  });

  it("renders complete accessible 2D fallback when webglSupported=false", () => {
    const stream = createInitialStreamState("run-u07");
    render(<SceneAdapter stream={stream} webglSupported={false} prefersReducedMotion={false} />);

    expect(screen.getByTestId("scene-2d-fallback")).toBeInTheDocument();
    expect(screen.getByTestId("scene-deferral-notice")).toHaveTextContent(/deferred\/disabled/i);
    expect(screen.getByTestId("scene-deferral-notice")).toHaveTextContent(/WebGL is unavailable/i);
    expect(screen.getByTestId("scene-deferral-notice")).toHaveTextContent(/all pipeline details and operator actions remain available/i);

    for (const agentId of ALL_AGENTS) {
      expect(screen.getByTestId(`scene-node-status-${agentId}`)).toHaveTextContent("unvisited");
    }
  });

  it("renders complete accessible 2D fallback when prefersReducedMotion=true", () => {
    let stream = createInitialStreamState("run-u07");
    stream = applyPipelineEvent(
      stream,
      makeEvent({ seq: 1, state: "scanning_app", agent_id: "scanner", agent_status: "running", summary_redacted: "Active scan" })
    );

    render(<SceneAdapter stream={stream} webglSupported={true} prefersReducedMotion={true} />);

    expect(screen.getByTestId("scene-2d-fallback")).toBeInTheDocument();
    expect(screen.getByTestId("scene-deferral-notice")).toHaveTextContent(/Reduced motion is preferred/i);
    expect(screen.getByTestId("scene-node-status-scanner")).toHaveTextContent("running");
  });

  it("renders adapter-ready view without crashing when WebGL is supported and motion is allowed", () => {
    const stream = createInitialStreamState("run-u07");
    render(<SceneAdapter stream={stream} webglSupported={true} prefersReducedMotion={false} />);

    expect(screen.getByTestId("scene-adapter-active")).toBeInTheDocument();
    expect(screen.getByTestId("scene-mode-badge")).toHaveTextContent(/Adapter Active/i);
    expect(screen.getByTestId("scene-node-status-repo_analyzer")).toHaveTextContent("unvisited");
  });

  it("exports an explicit SCENE_DEFERRAL_RECORD documenting optional 3D deferral", () => {
    expect(SCENE_DEFERRAL_RECORD).toBeDefined();
    expect(SCENE_DEFERRAL_RECORD.status).toBe("deferred");
    expect(SCENE_DEFERRAL_RECORD.renderer).toBe("adapter_only");
    expect(SCENE_DEFERRAL_RECORD.actions_affected).toBe(false);
    expect(SCENE_DEFERRAL_RECORD.reasons.length).toBeGreaterThan(0);
    expect(SCENE_DEFERRAL_RECORD.fallback.length).toBeGreaterThan(0);
  });
});
