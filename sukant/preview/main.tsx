import React, { useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import legacyFixture from "../fixtures/legacy.json";
import {
  checkSchemaCompatibility,
  LegacyRun,
  mapLegacyRun,
} from "../console/contracts";
import {
  evaluateCsrfRecovery,
  resolveAutoPrSetting,
  SessionStateManager,
} from "../console/session";
import ApprovalPanel from "../console/ApprovalPanel";
import { ApprovalCandidate, ApprovalSubmitResult } from "../console/intent";

// Local test-only sandbox for clicking through U01+ components with mock data.
// NOT a production app — do not ship or wire as a second frontend entry point.

type ScenarioId =
  | "valid"
  | "stale_attempt"
  | "missing_proof"
  | "inactive_target"
  | "legacy"
  | "unknown_schema"
  | "conflict_409";

function buildCandidate(scenario: ScenarioId, baseSha: string): ApprovalCandidate {
  const base: ApprovalCandidate = {
    runId: "run-a",
    attempt: 2,
    currentAttempt: 2,
    baseSha,
    artifactDigest: "sha256:d1-canonical",
    schemaVersion: "1.0.0",
    isLegacy: false,
    targetRequired: false,
    targetActive: false,
    hasRequiredProof: true,
    reviewVerdict: "approved",
    defaultBranch: "conduit/run-a",
  };
  switch (scenario) {
    case "stale_attempt":
      return { ...base, attempt: 1, currentAttempt: 2 };
    case "missing_proof":
      return { ...base, hasRequiredProof: false };
    case "inactive_target":
      return { ...base, targetRequired: true, targetActive: false };
    case "legacy":
      return { ...base, isLegacy: true, schemaVersion: "legacy" };
    case "unknown_schema":
      return { ...base, schemaVersion: "2.0.0" };
    default:
      return base;
  }
}

function SandboxApp() {
  const sessionRef = useRef(
    new SessionStateManager<{ id: string }, { verdict: string }, { seq: number }>()
  );
  const [sessionTick, setSessionTick] = useState(0);
  const [eventLog, setEventLog] = useState<string[]>([
    "Sandbox ready (mock-only, zero live API calls).",
  ]);

  const [scenario, setScenario] = useState<ScenarioId>("valid");
  const [baseSha, setBaseSha] = useState("abc123def456");

  const log = (msg: string) =>
    setEventLog((prev) => [`[${new Date().toLocaleTimeString()}] ${msg}`, ...prev].slice(0, 12));

  const sessionSnap = useMemo(() => {
    void sessionTick;
    return sessionRef.current.getSnapshot();
  }, [sessionTick]);

  const legacyAdapted = useMemo(
    () => mapLegacyRun(legacyFixture as unknown as LegacyRun),
    []
  );

  const loginAs = (login: string, userId: string, csrf: string, seedSampleData = false) => {
    const s = sessionRef.current;
    s.setIdentity({ login, user_id: userId, demo: false, csrf });
    if (seedSampleData) {
      s.setActiveRun(`run-${login}`, 2);
      s.setRuns([{ id: `run-${login}` }]);
      s.setApproval(`run-${login}`, { verdict: "approved" });
      s.setStreamResult(`run-${login}`, { seq: 4 });
    }
    setSessionTick((t) => t + 1);
    log(`Switched account → ${login} (previous scoped state cleared${seedSampleData ? "; seeded mock data" : ""})`);
  };

  const doLogout = () => {
    sessionRef.current.logout();
    setSessionTick((t) => t + 1);
    log("Logged out (credentials, CSRF, runs, approvals, streams cleared)");
  };

  const candidate = buildCandidate(scenario, baseSha);

  const handleSubmitIntent = async (
    payload: unknown,
    paths: { legacyPath: string; proposedPath: string }
  ): Promise<ApprovalSubmitResult> => {
    log(`Submit ${paths.legacyPath} (compat: ${paths.proposedPath}) → ${JSON.stringify(payload)}`);
    if (scenario === "conflict_409") {
      return {
        status: "conflict",
        code: "base_sha_mismatch",
        message: "Base moved from abc123def456 to deadbeef9999. Please refresh and re-review.",
        request_id: "mock-req-409",
      };
    }
    return {
      status: "accepted",
      detail: `Mock accepted for ${JSON.stringify(payload)}`,
    };
  };

  const handleRefresh = () => {
    setBaseSha("deadbeef9999");
    log("Conflict triggered refresh → baseSha updated to deadbeef9999 (approval NOT replayed)");
  };

  return (
    <div style={{ maxWidth: 960, margin: "0 auto", padding: 24, display: "flex", flexDirection: "column", gap: 20 }}>
      <header style={{ borderBottom: "1px solid #334155", paddingBottom: 12 }}>
        <span style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: 1.2, color: "#38bdf8" }}>
          Dev/Test-Only Sandbox · Not a Production App
        </span>
        <h1 style={{ margin: "4px 0 0", fontSize: 22 }}>CONDUIT · Sukant Interactive Preview (U01 + U02)</h1>
        <p style={{ margin: "4px 0 0", fontSize: 13, color: "#94a3b8" }}>
          Click buttons below to test real modules with mock data — no backend or credentials required.
        </p>
      </header>

      <section style={{ border: "1px solid #334155", borderRadius: 10, padding: 16, background: "#0f172a" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>U01 · Session, Legacy Mapping &amp; Guards</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
          <button onClick={() => loginAs("alice", "u1", "csrf-alice", true)} style={btn}>Sign in as Alice (with data)</button>
          <button onClick={() => loginAs("bob", "u2", "csrf-bob", false)} style={btn}>Switch to Bob (clean)</button>
          <button onClick={doLogout} style={btnMuted}>Logout</button>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, fontSize: 12 }}>
          <pre style={pre}>
            {`Session Snapshot (generation ${sessionSnap.generation}):\n` +
              JSON.stringify(sessionSnap, null, 2)}
          </pre>
          <pre style={pre}>
            {`Legacy Run Adaptation:\n` +
              `state: ${legacyAdapted.state}\n` +
              `legacy: ${legacyAdapted.legacy}\n` +
              `can_authorize_delivery: ${legacyAdapted.can_authorize_delivery}\n` +
              `policy_auto_pr: ${legacyAdapted.policy_auto_pr}\n` +
              `check[1].status: ${legacyAdapted.checks[1]?.status} (${legacyAdapted.checks[1]?.reason})\n` +
              `schema 2.0.0 ok: ${checkSchemaCompatibility("2.0.0").ok}\n` +
              `auto_pr w/ creds (migration): ${resolveAutoPrSetting({ hasCredentials: true, userExplicitlyEnabled: true })}\n` +
              `CSRF retry on denied approval: ${evaluateCsrfRecovery({ method: "POST", status: 403, isApprovalAction: true, isGuestSession: false, hasActiveSession: true }).action}`}
          </pre>
        </div>
      </section>

      <section style={{ border: "1px solid #334155", borderRadius: 10, padding: 16, background: "#0f172a" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>U02 · Bound Approval Panel (Live Component)</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 14 }}>
          {(
            [
              ["valid", "Valid Candidate"],
              ["stale_attempt", "Past Stale Attempt"],
              ["missing_proof", "Missing Proof"],
              ["inactive_target", "Inactive Target"],
              ["legacy", "Legacy Run"],
              ["unknown_schema", "Unknown Schema 2.0.0"],
              ["conflict_409", "Simulate 409 Conflict"],
            ] as [ScenarioId, string][]
          ).map(([id, label]) => (
            <button
              key={id}
              onClick={() => {
                setScenario(id);
                setBaseSha("abc123def456");
                log(`Loaded U02 scenario: ${label}`);
              }}
              style={scenario === id ? btnActive : btn}
            >
              {label}
            </button>
          ))}
        </div>

        <ApprovalPanel
          candidate={candidate}
          onSubmitIntent={handleSubmitIntent}
          onRefresh={handleRefresh}
        />
      </section>

      <section style={{ border: "1px solid #334155", borderRadius: 10, padding: 16, background: "#0f172a" }}>
        <h2 style={{ margin: "0 0 8px", fontSize: 14 }}>Event Log</h2>
        <pre style={{ ...pre, maxHeight: 180, overflow: "auto" }}>{eventLog.join("\n")}</pre>
      </section>
    </div>
  );
}

const btn: React.CSSProperties = {
  padding: "6px 12px",
  borderRadius: 6,
  border: "1px solid #475569",
  background: "#1e293b",
  color: "#f8fafc",
  cursor: "pointer",
  fontSize: 12,
};

const btnActive: React.CSSProperties = {
  ...btn,
  background: "#2563eb",
  border: "1px solid #3b82f6",
};

const btnMuted: React.CSSProperties = {
  ...btn,
  background: "#334155",
};

const pre: React.CSSProperties = {
  margin: 0,
  padding: 10,
  borderRadius: 6,
  background: "#020617",
  border: "1px solid #1e293b",
  whiteSpace: "pre-wrap",
  wordBreak: "break-word",
};

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <SandboxApp />
  </React.StrictMode>
);
