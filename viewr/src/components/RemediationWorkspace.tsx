import { useEffect, useRef, useState } from "react";
import {
  ShieldCheck,
  ShieldAlert,
  FileCode,
  XCircle,
  Copy,
  Download,
  GitPullRequest,
  Terminal,
  ExternalLink,
  RefreshCw,
  AlertTriangle,
} from "lucide-react";
import ApprovalPanel from "../console/ApprovalPanel";
import AttackReplay from "./AttackReplay";
import { Run, approve, getRun, needsManualCheck } from "../lib/api";

interface RemediationWorkspaceProps {
  run: Run;
  onRunUpdate: (updated: Run) => void;
  onReset: () => void;
  onOpenAuth?: () => void;
}

function DeploymentNote({ run }: { run: Run }) {
  const found = run.infrastructure?.deployment;
  if (!found) return null;
  const server = run.target_id, installed = found.commit?.slice(0, 7), scanned = run.base_sha.slice(0, 7);
  const [title, text] = {
    same: [`Installed on ${server}`, `The server has the same commit you scanned (${scanned}).`],
    other_version: [`${server} has a different version`,
      `It has commit ${installed} and you scanned ${scanned}, so the code findings may not match what is installed.`],
    other_repo: [`This repository is not what ${server} has installed`,
      `It has ${found.repo}, so the server findings are about a different app.`],
    unknown: [`Can't tell if this repository is on ${server}`,
      "Run the server check again with --app and the folder your app was cloned into."],
  }[found.status];
  return <p role="status" className={`deployment-note ${found.status}`}><b>{title}</b> {text}</p>;
}

export default function RemediationWorkspace({ run, onRunUpdate, onReset, onOpenAuth }: RemediationWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<"findings" | "diff" | "review" | "tests">("findings");
  const [copiedDiff, setCopiedDiff] = useState<"idle" | "copied" | "failed">("idle");
  const [copiedPath, setCopiedPath] = useState<"idle" | "copied" | "failed">("idle");
  const [commitMsg, setCommitMsg] = useState("fix: automated security remediation by CONDUIT");
  const [patToken, setPatToken] = useState("");
  const [selectedAttempt, setSelectedAttempt] = useState<number | null>(null);
  const [deciding, setDeciding] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => { if (deciding) panelRef.current?.scrollIntoView?.({ block: "nearest" }); }, [deciding]);
  const [diffView, setDiffView] = useState<"split" | "unified">("split");

  const attemptsList = run.patch_history ?? [];
  const activeAttemptRecord =
    attemptsList.length > 0
      ? attemptsList.find((a) => a.attempt === selectedAttempt) ??
        attemptsList.find((a) => run.partial && a.attempt === run.attempts) ??
        attemptsList[attemptsList.length - 1]
      : null;
  const displayedDiff = activeAttemptRecord?.diff || run.patch?.diff || "";
  const displayedExplanation = activeAttemptRecord?.explanation || run.patch?.explanation || "";
  const displayedFiles = activeAttemptRecord?.files?.length ? activeAttemptRecord.files : run.files;
  const displayedChanges = activeAttemptRecord?.changes?.length
    ? activeAttemptRecord.changes
    : run.patch?.changes ?? [];

  const isAwaitingApproval = run.state === "awaiting_approval";
  const isTerminal = ["completed", "failed", "rejected", "cancelled"].includes(run.state);

  const handleCopyDiff = async () => {
    if (!displayedDiff) return;
    try {
      await navigator.clipboard.writeText(displayedDiff);
      setCopiedDiff("copied");
    } catch {
      setCopiedDiff("failed");
    }
    setTimeout(() => setCopiedDiff("idle"), 2000);
  };

  const handleCopyPath = async () => {
    if (!run.local_path) return;
    try {
      await navigator.clipboard.writeText(run.local_path);
      setCopiedPath("copied");
    } catch {
      setCopiedPath("failed");
    }
    setTimeout(() => setCopiedPath("idle"), 2000);
  };

  const handleDownloadPatch = () => {
    if (!displayedDiff) return;
    const blob = new Blob([displayedDiff], { type: "text/x-diff;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `conduit-${run.id.slice(0, 8)}-attempt-${attempt}.patch`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const refresh = async () => onRunUpdate(await getRun(run.id));
  const attempt = activeAttemptRecord?.attempt ?? run.attempts;
  const deliverable = !!run.artifact_digest && (run.verified || !!run.partial) && !run.policy.delivery_intent;
  const canDecide = isAwaitingApproval && !run.pr_url;
  return (
    <section className="results-card" id="remediation-workspace">
      {/* VERDICT BANNER */}
      <div className={`verdict-banner ${run.verified ? "verified" : run.state === "failed" || run.state === "rejected" ? "failed" : "neutral"}`}>
        <div className="verdict-left">
          <div className="verdict-icon">
            {run.pr_url ? (
              <GitPullRequest size={18} />
            ) : run.verified ? (
              <ShieldCheck size={18} />
            ) : run.state === "rejected" ? (
              <XCircle size={18} />
            ) : (
              <ShieldAlert size={18} />
            )}
          </div>
          <div>
            <h3 className="verdict-title">
              {run.pr_url
                ? "Pull Request Successfully Created"
                : isAwaitingApproval
                  ? run.partial ? "Partially Fixed, Not Verified" : "Remediation Applied & Verified Locally"
                  : run.state === "rejected"
                    ? "Remediation Rejected by User"
                    : run.state === "failed"
                      ? "Pipeline Run Failed"
                      : run.state === "completed"
                        ? needsManualCheck(run) ? "These Need a Manual Check" : "Pipeline Run Completed"
                        : run.state === "cancelled" ? "Run cancelled" : "Remediation in Progress"}
            </h3>
            <p className="verdict-subtitle">
              {run.pr_url ? (
                <a href={run.pr_url} target="_blank" rel="noreferrer" style={{ color: "var(--accent)", display: "inline-flex", alignItems: "center", gap: 4 }}>
                  {run.pr_url} <ExternalLink size={11} />
                </a>
              ) : isAwaitingApproval && run.partial ? (
                `${run.tests?.remaining_findings?.length ?? 0} finding(s) remain. A pull request from this run opens as a draft.`
              ) : isAwaitingApproval ? (
                "Fixes applied to local repository workspace. Check the results, then decide what to do with the fix."
              ) : run.error ? (
                run.error
              ) : (
                run.history[run.history.length - 1]?.note || "Executing active pipeline stage."
              )}
            </p>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {run.pr_url && (
            <a
              href={run.pr_url}
              target="_blank"
              rel="noreferrer"
              className="btn-primary"
              style={{ fontSize: "12px", padding: "7px 12px" }}
            >
              <GitPullRequest size={13} />
              <span>Open Pull Request</span>
              <ExternalLink size={11} />
            </a>
          )}
          {canDecide && (
            <button
              className="btn-primary"
              onClick={() => setDeciding(!deciding)}
              aria-expanded={deciding}
              aria-controls="delivery-panel"
              id="btn-decide"
              type="button"
            >
              <GitPullRequest size={13} />
              <span>{!deliverable || run.demo ? "Review options" : run.partial ? "Create draft pull request" : "Create pull request"}</span>
            </button>
          )}
          {run.patch?.diff && (
            <button
              className="btn-secondary"
              onClick={handleDownloadPatch}
              id="btn-download-patch"
              type="button"
            >
              <Download size={13} />
              <span>Download .patch</span>
            </button>
          )}

          {isTerminal && (
            <button className="btn-secondary" onClick={onReset} id="btn-start-another">
              <RefreshCw size={12} />
              <span>New Scan</span>
            </button>
          )}
        </div>
      </div>

      <DeploymentNote run={run} />

      {/* DELIVERY: next to the verdict, so nobody has to scroll past the results to find it */}
      {canDecide && !deliverable && <p role="alert">Delivery unavailable. Check the current artifact and any pending delivery before retrying.</p>}
      {canDecide && deciding && <div className="console-stack" id="delivery-panel" ref={panelRef}>
        <ApprovalPanel disabled={!deliverable || attempt !== run.attempts}
          candidate={{runId:run.id, attempt, currentAttempt:run.attempts, baseSha:run.base_sha,
            artifactDigest:attempt === run.attempts ? run.artifact_digest ?? "" : "",
            defaultBranch:run.branch || "conduit/fix-" + run.id.slice(0,8),
            schemaVersion:run.artifact_digest ? "1.0.0" : null, isLegacy:!run.artifact_digest,
            targetRequired:!!run.target_id, targetActive:!!run.target_id && !!run.infrastructure,
            hasRequiredProof:deliverable && !run.demo,
            reviewVerdict:run.review?.verdict === "approved" ? "approved" : null}}
          onRefresh={refresh}
          onSubmitIntent={async payload => {
            if (!deliverable || attempt !== run.attempts || payload.diff_hash !== run.artifact_digest ||
                payload.commit_sha !== run.base_sha) {
              return {status:"conflict",code:"stale",message:"Refresh the candidate before confirming."};
            }
            try {
              const response = await approve(run.id, payload.action, payload.branch, commitMsg,
                patToken.trim() || undefined, run);
              setPatToken("");
              await refresh();
              return {status:"accepted", branch:response.branch, pr_url:response.pr_url};
            } catch (error) {
              return {status:"conflict",code:"delivery",message:error instanceof Error ? error.message : "Check delivery status."};
            }
          }} />
        <details className="scope-options">
          <summary>Delivery credentials and commit message</summary>
          <div style={{display:"grid",gap:12,padding:12}}>
            <label>Commit message <input className="input-field" value={commitMsg}
              onChange={e => setCommitMsg(e.target.value)} /></label>
            <label>Optional GitHub token <input className="input-field" type="password" autoComplete="off"
              value={patToken} onChange={e => setPatToken(e.target.value)} /></label>
            {onOpenAuth && <button type="button" className="btn-secondary" onClick={onOpenAuth}>Connect GitHub</button>}
          </div>
        </details>
        {run.local_path && <div>
          <code>{run.local_path}</code>{" "}
          <button type="button" className="btn-secondary" onClick={handleCopyPath}>
            <Copy size={12} /> {copiedPath === "copied" ? "Copied" : copiedPath === "failed" ? "Copy Failed" : "Copy Path"}
          </button>
        </div>}
      </div>}

      {/* DASHBOARD TABS */}
      <div className="dashboard-tabs">
        <button
          className={`tab-btn ${activeTab === "findings" ? "active" : ""}`}
          onClick={() => setActiveTab("findings")}
          id="tab-findings"
        >
          <AlertTriangle size={13} />
          <span>Findings</span>
          {run.scan && <span className="tab-count">{run.scan.findings.length}</span>}
        </button>

        <button
          className={`tab-btn ${activeTab === "diff" ? "active" : ""}`}
          onClick={() => setActiveTab("diff")}
          id="tab-diff"
        >
          <FileCode size={13} />
          <span>Before / After</span>
          {run.files.length > 0 && <span className="tab-count">{run.files.length}</span>}
        </button>

        <button
          className={`tab-btn ${activeTab === "review" ? "active" : ""}`}
          onClick={() => setActiveTab("review")}
          id="tab-review"
        >
          <ShieldCheck size={13} />
          <span>Reviewer Audit</span>
        </button>

        <button
          className={`tab-btn ${activeTab === "tests" ? "active" : ""}`}
          onClick={() => setActiveTab("tests")}
          id="tab-tests"
        >
          <Terminal size={13} />
          <span>Sandbox Tests</span>
          {run.tests && <span className="tab-count">{run.tests.checks.length}</span>}
        </button>
      </div>

      <div className="tab-body" tabIndex={0} role="region" aria-label="Run results">
        {/* TAB 1: FINDINGS */}
        {activeTab === "findings" && (
          <div className="findings-list">
            {(!run.scan || run.scan.findings.length === 0) && (
              <p style={{ color: "var(--fg-muted)", fontSize: "13px", padding: "12px 0" }}>
                {run.scan?.note || "Scanning repository with Semgrep SAST..."}
              </p>
            )}

            {run.scan?.findings.map((f) => (
              <div key={f.id} className="finding-item" id={`finding-${f.id}`}>
                <div className={`sev-badge ${f.severity.toLowerCase()}`}>
                  {f.severity}
                </div>
                <div className="finding-content">
                  <div className="finding-title">
                    {f.file}:{f.line}
                  </div>
                  <div className="finding-rule">
                    {f.rule}
                  </div>
                  <p className="finding-msg">{f.message}</p>
                  {f.manual && <p className="finding-manual"><b>Check this by hand:</b> {f.manual}.</p>}
                </div>
              </div>
            ))}
          </div>
        )}

        {/* TAB 2: DIFF VIEWER */}
        {activeTab === "diff" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {attemptsList.length > 1 && (
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <span style={{ fontSize: "12px", color: "var(--fg-dim)" }}>Attempt history:</span>
                {attemptsList.map((att) => {
                  const isSelected = activeAttemptRecord?.attempt === att.attempt;
                  return (
                    <button
                      key={att.attempt}
                      type="button"
                      onClick={() => setSelectedAttempt(att.attempt)}
                      className={`preset-chip ${isSelected ? "active" : ""}`}
                      style={{
                        borderColor: isSelected ? "var(--accent)" : "var(--border-subtle)",
                        color: isSelected ? "var(--fg-main)" : "var(--fg-muted)",
                      }}
                    >
                      Attempt #{att.attempt} ({att.review_verdict || "no usable edit"})
                    </button>
                  );
                })}
              </div>
            )}

            {displayedExplanation && (
              <div style={{ background: "var(--bg-input)", border: "1px solid var(--border-subtle)", borderRadius: 8, padding: "10px 14px", fontSize: "12px", color: "var(--fg-main)" }}>
                <span style={{ color: "var(--fg-main)", fontWeight: 600, display: "block", marginBottom: 2 }}>Coder Explanation</span>
                <span style={{ color: "var(--fg-muted)" }}>{displayedExplanation}</span>
              </div>
            )}

            {displayedDiff && displayedChanges.length > 0 && (
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    className={`preset-chip ${diffView === "split" ? "active" : ""}`}
                    style={{ borderColor: diffView === "split" ? "var(--border-hover)" : "var(--border-subtle)", color: diffView === "split" ? "var(--fg-main)" : "var(--fg-dim)" }}
                    onClick={() => setDiffView("split")}
                  >
                    Before / After
                  </button>
                  <button
                    type="button"
                    className={`preset-chip ${diffView === "unified" ? "active" : ""}`}
                    style={{ borderColor: diffView === "unified" ? "var(--border-hover)" : "var(--border-subtle)", color: diffView === "unified" ? "var(--fg-main)" : "var(--fg-dim)" }}
                    onClick={() => setDiffView("unified")}
                  >
                    Raw Unified Diff
                  </button>
                </div>
              </div>
            )}

            {displayedChanges.length > 0 && diffView === "split" ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {displayedChanges.map((ch) => {
                  const beforeLines = ch.before.split("\n");
                  const afterLines = ch.after.split("\n");
                  const afterSet = new Set(afterLines);
                  const beforeSet = new Set(beforeLines);
                  return (
                    <div key={ch.file} className="diff-container">
                      <div className="diff-header">
                        <span>{ch.file}</span>
                        <span style={{ color: "var(--fg-dim)" }}>Before vs After</span>
                      </div>
                      <div className="before-after-grid">
                        <div className="before-after-pane">
                          <div className="before-after-label">Before (Original)</div>
                          <div className="diff-code">
                            {beforeLines.map((line, i) => (
                              <span key={i} className={`diff-line ${!afterSet.has(line) ? "del" : ""}`}>
                                {String(i + 1).padStart(3, " ")}  {line}
                              </span>
                            ))}
                          </div>
                        </div>
                        <div className="before-after-pane">
                          <div className="before-after-label">After (Coder Edit)</div>
                          <div className="diff-code">
                            {afterLines.map((line, i) => (
                              <span key={i} className={`diff-line ${!beforeSet.has(line) ? "add" : ""}`}>
                                {String(i + 1).padStart(3, " ")}  {line}
                              </span>
                            ))}
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : displayedDiff ? (
              <div className="diff-container">
                <div className="diff-header">
                  <span>{displayedFiles.join(", ")}</span>
                  <button
                    onClick={handleCopyDiff}
                    style={{ color: "var(--fg-muted)", display: "inline-flex", alignItems: "center", gap: 4, fontSize: "12px" }}
                  >
                    <Copy size={12} />
                    <span>{copiedDiff === "copied" ? "Copied" : copiedDiff === "failed" ? "Copy Failed" : "Copy"}</span>
                  </button>
                </div>
                <div className="diff-code">
                  {displayedDiff.split("\n").map((line, idx) => {
                    const isAdd = line.startsWith("+") && !line.startsWith("+++");
                    const isDel = line.startsWith("-") && !line.startsWith("---");
                    const isHunk = line.startsWith("@@");
                    return (
                      <span
                        key={idx}
                        className={`diff-line ${isAdd ? "add" : isDel ? "del" : isHunk ? "hunk" : ""}`}
                      >
                        {line || " "}
                      </span>
                    );
                  })}
                </div>
              </div>
            ) : (
              <p style={{ color: "var(--fg-muted)", fontSize: "13px", padding: "12px 0" }}>
                {run.patch?.note || "Awaiting Coder Agent to synthesize patch..."}
              </p>
            )}
          </div>
        )}

        {/* TAB 3: REVIEWER AUDIT */}
        {activeTab === "review" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {run.review ? (
              <div style={{ background: "var(--bg-input)", border: "1px solid var(--border-subtle)", borderRadius: 12, padding: "18px", display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ fontSize: "13px", color: "var(--fg-dim)" }}>Verdict:</span>
                  <span
                    style={{
                      fontSize: "12px",
                      fontWeight: 700,
                      padding: "2px 10px",
                      borderRadius: 999,
                      background: run.review.verdict === "approved" ? "var(--emerald-soft)" : "var(--crimson-soft)",
                      color: run.review.verdict === "approved" ? "var(--emerald)" : "var(--crimson)",
                      border: `1px solid ${run.review.verdict === "approved" ? "var(--emerald-border)" : "var(--crimson-border)"}`,
                    }}
                  >
                    {run.review.verdict}
                  </span>
                </div>

                <div>
                  <span style={{ fontSize: "13px", fontWeight: 600, color: "var(--fg-main)", display: "block", marginBottom: 2 }}>Review Summary:</span>
                  <p style={{ fontSize: "13px", color: "var(--fg-muted)", lineHeight: 1.5 }}>{run.review.summary}</p>
                </div>

                {run.review.issues.length > 0 && (
                  <div style={{ borderTop: "1px solid var(--border-subtle)", paddingTop: 10 }}>
                    <span style={{ fontSize: "12px", fontWeight: 600, color: "var(--amber)", display: "block", marginBottom: 4 }}>Identified Concerns:</span>
                    <ul style={{ paddingLeft: 16, fontSize: "12px", color: "var(--fg-muted)", display: "flex", flexDirection: "column", gap: 3 }}>
                      {run.review.issues.map((issue, idx) => (
                        <li key={idx}>{issue}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ) : (
              <p style={{ color: "var(--fg-muted)", fontSize: "13px", padding: "12px 0" }}>
                Awaiting Reviewer Agent audit pass...
              </p>
            )}
          </div>
        )}

        {/* TAB 4: SANDBOX TESTS */}
        {activeTab === "tests" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {run.attacks && <AttackReplay report={run.attacks} />}
            {(!run.tests || run.tests.checks.length === 0) && (
              <p style={{ color: "var(--fg-muted)", fontSize: "13px", padding: "12px 0" }}>
                Tests execute in an isolated container sandbox without network access.
              </p>
            )}

            {run.tests?.checks.map((chk, idx) => (
              <div
                key={idx}
                style={{
                  background: "var(--bg-input)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 12,
                  overflow: "hidden",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    padding: "8px 14px",
                    background: "var(--bg-subtle)",
                    borderBottom: "1px solid var(--border-subtle)",
                    fontSize: "12px",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span
                      style={{
                        fontSize: "12px",
                        fontWeight: 700,
                        padding: "2px 8px",
                        borderRadius: 999,
                        background:
                          chk.status === "passed"
                            ? "var(--emerald-soft)"
                            : chk.status === "skipped"
                              ? "var(--amber-soft)"
                              : "var(--crimson-soft)",
                        color:
                          chk.status === "passed"
                            ? "var(--emerald)"
                            : chk.status === "skipped"
                              ? "var(--amber)"
                              : "var(--crimson)",
                      }}
                    >
                      {chk.status}
                    </span>
                    <b>{chk.name}</b>
                  </div>
                  {chk.exit_code !== null && (
                    <span style={{ fontSize: "12px", color: "var(--fg-dim)", fontFamily: "var(--font-mono)" }}>
                      code {chk.exit_code}
                    </span>
                  )}
                </div>

                <pre
                  style={{
                    margin: 0,
                    padding: "12px 14px",
                    fontSize: "12px",
                    fontFamily: "var(--font-mono)",
                    color: "var(--fg-muted)",
                    maxHeight: "240px",
                    overflow: "auto",
                    lineHeight: 1.5,
                  }}
                >
                  {chk.command && `$ ${chk.command}\n`}
                  {chk.output || "No console output recorded."}
                </pre>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
