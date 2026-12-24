import { useState } from "react";
import { Square } from "lucide-react";
import PipelineStatus, { Retry } from "../console/PipelineStatus";
import SceneAdapter from "../console/SceneAdapter";
import { agentWork } from "./AgentWork";
import { createInitialStreamState, reconcileFromSnapshot, AgentDisplayStatus } from "../console/events";
import { Run, TERMINAL, cancelRun, getRun } from "../lib/api";

interface PipelineBoardProps {
  run: Run;
  liveMode?: "sse" | "poll" | "idle";
  onRunUpdate?: (run: Run) => void;
  onNewScan?: () => void;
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
  const changes = run.review?.verdict === "changes_requested";
  // The repository is analyzed while it is cloned and just before the scan.
  const analyzing = run.inventory?.status === "pending" && !run.scan;
  const analyzer:AgentDisplayStatus = !analyzing ? result(run.inventory?.status) :
    run.state === "cloning" || run.state === "scanning" ? "running" :
    run.state === "queued" ? "queued" : run.state === "failed" ? "failed" : "unvisited";
  // The server agents work after the scan, while the run is still in the scanning state.
  const inspecting = run.state === "scanning" && run.scan?.status === "ok";
  const checked = !run.tests ? "unvisited" : checks.some(c => c.status === "failed") ? "failed" :
    run.verified ? "completed" : "incomplete";
  return reconcileFromSnapshot(createInitialStreamState(run.id), {
    run_id:run.id, state:run.state === "scanning" ? "scanning_app" : run.state,
    last_seq:run.history.length,
    agents:{
      repo_analyzer: agent(analyzer, run.inventory?.languages?.join(", ") || "Repository inventory"),
      scanner: agent(analyzing && run.state === "scanning" ? "queued" : run.scan ? result(run.scan.status) : phase("scanning", "unvisited"), run.scan ? run.scan.findings.length + " findings" : "Application scan"),
      inspector: agent(!run.target_id ? "skipped" : !run.infrastructure ? (inspecting ? "running" : "unvisited") :
        coverage.length && coverage.every(c=>c.status==="completed") ? "completed" : "incomplete",
        run.target_id ? "Recorded coverage only" : "Code-only run"),
      infra_analyzer: agent(!run.target_id ? "skipped" : !run.infrastructure ? "unvisited" :
        inspecting && !run.infrastructure.findings ? "running" : "completed",
        run.target_id ? "Recorded target analysis" : "Code-only run"),
      coder: agent(phase("patching",result(run.state === "completed" && run.patch?.status === "failed" ? "skipped" : run.patch?.status)), run.patch ? run.files.length + (run.files.length === 1 ? " file" : " files") : "Patch generation"),
      reviewer: agent(run.state === "patching" && run.attempts > 1 ? "queued" :
        phase("reviewing", changes ? "incomplete" : result(run.review?.status)),
        changes ? "Asked for changes" : run.review?.verdict ?? "Patch review"),
      tester: agent((run.state === "patching" || run.state === "reviewing") && run.attempts > 1 ? "queued" : phase("testing",checked), checks.filter(c=>c.status==="passed").length + " of " + checks.length + " checks passed"),
    }
  });
}

/** Which agent sent the work back to the Coder, for every attempt that was followed by another. */
export function retryLoops(run:Run): Retry[] {
  return (run.patch_history ?? []).filter(a => a.attempt < run.attempts).map(a => ({
    attempt: a.attempt,
    from: a.review_verdict === "changes_requested" ? "reviewer" : a.tests_passed === false ? "tester" : "coder",
  }));
}

export default function PipelineBoard({ run, liveMode = "idle", onRunUpdate, onNewScan }: PipelineBoardProps) {
  const isActive = !TERMINAL.includes(run.state) && run.state !== "awaiting_approval";

  const [pending,setPending] = useState(false);
  const [error,setError] = useState("");
  const [showWork,setShowWork] = useState(true);
  const [webgl] = useState(() => typeof WebGLRenderingContext !== "undefined" && !!document.createElement("canvas").getContext("webgl"));
  const stream = pipelineSnapshot(run);
  const loop = { retries: retryLoops(run), maxAttempts: run.max_attempts || 6 };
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
            <span style={{ fontFamily: "var(--font-mono)", fontSize: "12px", color: "var(--fg-dim)", background: "var(--accent-soft)", padding: "1px 8px", borderRadius: 999 }}>
              {run.base_sha.slice(0, 7)}
            </span>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {(liveMode === "poll" || (showWork && liveMode === "sse")) && isActive && (
            <span style={{ fontFamily: "var(--font-mono)", fontSize: "12px", color: "var(--emerald)", border: "1px solid var(--emerald-border)", background: "var(--emerald-soft)", padding: "2px 8px", borderRadius: 999 }}>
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
              style={{ padding: "3px 8px", fontSize: "12px", gap: 4, color: "var(--crimson)" }}
            >
              <Square size={10} />
              <span>{pending ? "Cancelling…" : "Cancel"}</span>
            </button>
          )}
          {onNewScan && (
            <button type="button" className="btn-secondary" onClick={onNewScan}>New scan</button>
          )}
        </div>
      </div>


      {error && <p role="alert">{error}</p>}
      <div className="console-switch">
        <button aria-pressed={showWork} onClick={() => setShowWork(true)}>Agents at work</button>
        <button aria-pressed={!showWork} onClick={() => setShowWork(false)}>Agent pipeline</button>
      </div>
      {showWork ? <SceneAdapter key={run.id} stream={stream} steps={agentWork(run)} {...loop}
        webglSupported={webgl}
        prefersReducedMotion={window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false} />
        : <PipelineStatus stream={stream} {...loop} running={isActive} />}
    </div>
  );
}
