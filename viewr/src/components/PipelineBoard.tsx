import { useState } from "react";
import { Square } from "lucide-react";
import PipelineStatus from "../../../sukant/console/PipelineStatus";
import SceneAdapter from "../../../sukant/console/SceneAdapter";
import { createInitialStreamState, reconcileFromSnapshot, AgentDisplayStatus } from "../../../sukant/console/events";
import { Run, TERMINAL, cancelRun, getRun } from "../lib/api";

interface PipelineBoardProps {
  run: Run;
  liveMode?: "sse" | "poll" | "idle";
  onRunUpdate?: (run: Run) => void;
}


function result(status?:string): AgentDisplayStatus {
  if (status === "ok" || status === "completed") return "completed";
  if (status === "failed" || status === "unavailable" || status === "skipped") return status;
  return status ? "incomplete" : "unvisited";
}

export function pipelineSnapshot(run:Run) {
  const checks = run.tests?.checks ?? [];
  const coverage = run.infrastructure?.coverage ?? [];
  const agent = (status:AgentDisplayStatus, summary:string) => ({ status, summary });
  const phase = (state:Run["state"], status:AgentDisplayStatus) =>
    run.state === state ? "running" : status;
  const checked = !run.tests ? "unvisited" : checks.some(c => c.status === "failed") ? "failed" :
    run.verified ? "completed" : "incomplete";
  return reconcileFromSnapshot(createInitialStreamState(run.id), {
    run_id:run.id, state:run.state === "scanning" ? "scanning_app" : run.state,
    last_seq:run.history.length,
    agents:{
      repo_analyzer: agent(result(run.inventory?.status), run.inventory?.languages?.join(", ") || "Repository inventory"),
      scanner: agent(phase("scanning", result(run.scan?.status)), run.scan ? run.scan.findings.length + " findings" : "Application scan"),
      inspector: agent(!run.target_id ? "skipped" : !run.infrastructure ? "unvisited" :
        coverage.length && coverage.every(c=>c.status==="completed") ? "completed" : "incomplete",
        run.target_id ? "Recorded coverage only" : "Code-only run"),
      infra_analyzer: agent(!run.target_id ? "skipped" : run.infrastructure ? "completed" : "unvisited",
        run.target_id ? "Recorded target analysis" : "Code-only run"),
      coder: agent(phase("patching",result(run.patch?.status)), run.patch ? run.files.length + " files" : "Patch generation"),
      reviewer: agent(phase("reviewing",result(run.review?.status)), run.review?.verdict ?? "Patch review"),
      tester: agent(phase("testing",checked), checks.filter(c=>c.status==="passed").length + " of " + checks.length + " checks passed"),
    }
  });
}

export default function PipelineBoard({ run, liveMode = "idle", onRunUpdate }: PipelineBoardProps) {
  const isActive = !TERMINAL.includes(run.state) && run.state !== "awaiting_approval";

  const [pending,setPending] = useState(false);
  const [error,setError] = useState("");
  const [scene,setScene] = useState(false);
  const [webgl] = useState(() => typeof WebGLRenderingContext !== "undefined" && !!document.createElement("canvas").getContext("webgl"));
  const stream = pipelineSnapshot(run);
  if (liveMode !== "sse" || !isActive) stream.stream_health = "idle";
  stream.cancellation_pending = pending && isActive;
  const handleCancel = async () => {
    setPending(true);
    setError("");
    try {
      const response = await cancelRun(run.id);
      if (!response.cancelled) {
        setPending(false);
        setError("Cancellation was not accepted. Check the latest run state.");
      }
      const updated = await getRun(run.id);
      onRunUpdate?.(updated);
    } catch {
      setPending(false);
      setError("Could not confirm cancellation. Check the latest run state.");
    }
  };
  const formatRepoName = (url: string) => {
    return url.replace(/^https?:\/\/github\.com\//, "");
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10, padding: "0 2px" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "13px" }}>
          <div className="status-dot"></div>
          <span style={{ fontWeight: 600, color: "var(--fg-main)" }}>
            {formatRepoName(run.repo_url)}
          </span>
          {run.base_sha && (
            <span style={{ fontFamily: "var(--font-mono)", fontSize: "11px", color: "var(--fg-dim)", background: "rgba(255,255,255,0.04)", padding: "1px 6px", borderRadius: 4 }}>
              {run.base_sha.slice(0, 7)}
            </span>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {(liveMode === "poll" || (scene && liveMode === "sse")) && isActive && (
            <span style={{ fontFamily: "var(--font-mono)", fontSize: "10px", color: "var(--emerald)", border: "1px solid var(--emerald-border)", background: "var(--emerald-soft)", padding: "1px 6px", borderRadius: 4 }}>
              {liveMode === "sse" ? "LIVE SSE" : "POLLING"}
            </span>
          )}
          <span style={{ fontSize: "12px", color: "var(--fg-muted)" }}>
            Iteration <span style={{ color: "var(--fg-main)", fontWeight: 600 }}>{run.attempts}</span> of {run.max_attempts || 6}
          </span>
          {isActive && (
            <button
              type="button"
              onClick={handleCancel} disabled={pending}
              className="btn-secondary"
              style={{ padding: "3px 8px", fontSize: "11px", gap: 4, color: "var(--crimson)" }}
            >
              <Square size={10} />
              <span>{pending ? "Cancelling…" : "Cancel"}</span>
            </button>
          )}
        </div>
      </div>


      {error && <p role="alert">{error}</p>}
      <div className="console-switch">
        <button aria-pressed={!scene} onClick={() => setScene(false)}>Agent pipeline</button>
        <button aria-pressed={scene} onClick={() => setScene(true)}>Pipeline map</button>
      </div>
      {scene ? <SceneAdapter stream={stream}
        webglSupported={webgl}
        prefersReducedMotion={window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false} />
        : <PipelineStatus stream={stream} />}
    </div>
  );
}
