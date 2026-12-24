import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AgentId, CONTRACT_SCHEMA_VERSION, PipelineEvent } from "../../console/contracts";
import { AgentDisplayStatus, ALL_AGENTS, applyPipelineEvent, createInitialStreamState } from "../../console/events";
import SceneAdapter, { mapStreamToSceneNodes, sceneEdges } from "../../console/SceneAdapter";
import { createPipelineScene } from "../../console/pipelineScene";

// jsdom has no WebGL, so the drawing itself is checked in a real browser.
vi.mock("../../console/pipelineScene", () => ({ createPipelineScene: vi.fn() }));
const drawn = { update: vi.fn(), dispose: vi.fn(), zoom: vi.fn(), resetZoom: vi.fn() };

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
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

describe("U07 pipeline map", () => {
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
    expect(screen.getByTestId("scene-deferral-notice")).toHaveTextContent(/3D view is off/i);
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

  it("draws the 3D scene, keeps it up to date and cleans it up", async () => {
    vi.mocked(createPipelineScene).mockReturnValue(drawn);
    const stream = createInitialStreamState("run-u07");
    const view = render(<SceneAdapter stream={stream} webglSupported prefersReducedMotion={false} />);

    expect(screen.getByTestId("scene-adapter-active")).toBeInTheDocument();
    expect(screen.getByTestId("scene-node-status-repo_analyzer")).toHaveTextContent("unvisited");
    await waitFor(() => expect(drawn.update).toHaveBeenCalled());

    const next = applyPipelineEvent(stream, makeEvent({ seq: 1, agent_id: "scanner", agent_status: "running" }));
    view.rerender(<SceneAdapter stream={next} webglSupported prefersReducedMotion={false} />);
    expect(drawn.update.mock.lastCall![0].nodes[1].status).toBe("running");
    expect(createPipelineScene).toHaveBeenCalledTimes(1);

    view.unmount();
    expect(drawn.dispose).toHaveBeenCalledTimes(1);
  });

  it("zooms with buttons, and choosing a view starts unzoomed", async () => {
    vi.mocked(createPipelineScene).mockReturnValue(drawn);
    render(<SceneAdapter stream={createInitialStreamState("run-u07")} webglSupported prefersReducedMotion={false} />);
    await waitFor(() => expect(drawn.update).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(drawn.zoom.mock.lastCall![0]).toBeGreaterThan(1);
    fireEvent.click(screen.getByRole("button", { name: "Zoom out" }));
    expect(drawn.zoom.mock.lastCall![0]).toBeLessThan(1);
    fireEvent.click(screen.getByRole("button", { name: "Reset zoom" }));
    fireEvent.click(screen.getByRole("button", { name: "Coder" }));
    expect(drawn.resetZoom).toHaveBeenCalledTimes(2);
  });

  it("falls back to the 2D list when the 3D view cannot start or is lost", async () => {
    const stream = createInitialStreamState("run-u07");
    vi.mocked(createPipelineScene).mockImplementationOnce(() => { throw new Error("no context"); });
    render(<SceneAdapter stream={stream} webglSupported prefersReducedMotion={false} />);
    expect(await screen.findByTestId("scene-deferral-notice")).toHaveTextContent(/could not start/i);
    cleanup();

    vi.mocked(createPipelineScene).mockReturnValue(drawn);
    render(<SceneAdapter stream={stream} webglSupported prefersReducedMotion={false} />);
    await waitFor(() => expect(drawn.update).toHaveBeenCalled());
    act(() => vi.mocked(createPipelineScene).mock.lastCall![3]());
    expect(screen.getByTestId("scene-2d-fallback")).toBeInTheDocument();
    expect(drawn.dispose).toHaveBeenCalled();
  });

  it("routes code-only runs past the server agents, and server runs through them", () => {
    const edges = (statuses: Partial<Record<AgentId, AgentDisplayStatus>>, retrying = false) => {
      const stream = createInitialStreamState("run-u07");
      for (const id of ALL_AGENTS) stream.agents[id].status = statuses[id] ?? "unvisited";
      return Object.fromEntries(sceneEdges(stream, retrying).map(e => [`${e.from}>${e.to}`, e.state]));
    };
    const codeOnly = { repo_analyzer: "completed", scanner: "completed", inspector: "skipped", infra_analyzer: "skipped", coder: "running" } as const;
    expect(edges(codeOnly)).toMatchObject({
      "repo_analyzer>scanner": "done", "scanner>coder": "active", "scanner>inspector": "idle",
      "infra_analyzer>coder": "idle", "coder>reviewer": "idle",
    });
    expect(edges(codeOnly, true)["scanner>coder"]).toBe("done");
    expect(edges({ ...codeOnly, inspector: "completed", infra_analyzer: "completed" })).toMatchObject({
      "scanner>coder": "idle", "scanner>inspector": "done", "inspector>infra_analyzer": "done", "infra_analyzer>coder": "active",
    });
  });

  it("says why work went back to the Coder", () => {
    render(<SceneAdapter stream={createInitialStreamState("run-u07")} webglSupported={false} prefersReducedMotion={false}
      retries={[{ attempt: 1, from: "tester" }]} maxAttempts={6} />);
    expect(screen.getByTestId("retry-summary")).toHaveTextContent("Tester found problems, so the work went back to the Coder for attempt 2 of 6");
  });
});
