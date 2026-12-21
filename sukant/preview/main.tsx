import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import legacyFixture from "../fixtures/legacy.json";
import {
  Check,
  checkSchemaCompatibility,
  CONTRACT_SCHEMA_VERSION,
  Coverage,
  Finding,
  LegacyRun,
  mapLegacyRun,
  Observation,
  PipelineEvent,
  Proposal,
  RepoContext,
  ReportBundle,
  Review,
} from "../console/contracts";
import {
  evaluateCsrfRecovery,
  resolveAutoPrSetting,
  SessionStateManager,
} from "../console/session";
import ApprovalPanel from "../console/ApprovalPanel";
import { ApprovalCandidate, ApprovalSubmitResult } from "../console/intent";
import PipelineStatus from "../console/PipelineStatus";
import {
  applyPipelineEvent,
  createInitialStreamState,
  detectSilentStream,
  reconcileFromSnapshot,
  requestCancellation,
  RunStreamState,
} from "../console/events";
import s01Fixture from "../fixtures/s01_targets.json";
import TargetSelector, { DeploymentTarget } from "../console/TargetSelector";
import TargetManagerModal from "../console/TargetManagerModal";
import u05Fixture from "../fixtures/u05_evidence.json";
import EvidencePanel, { PatchAttempt } from "../console/EvidencePanel";
import InspectionFeed, { DisconnectGap } from "../console/InspectionFeed";
import VerificationTable from "../console/VerificationTable";
import reportFixture from "../fixtures/report.json";
import { ReportAuthContext } from "../console/reports";
import ReportsDrawer from "../console/ReportsDrawer";
import SceneAdapter from "../console/SceneAdapter";
import outcomesFixture from "../fixtures/outcomes.json";
import { EvaluationDataset } from "../console/metrics";
import EvaluationDashboard from "../console/EvaluationDashboard";

// Local test-only sandbox for clicking through U01–U08 components with mock data.
// NOT a production app — do not ship or wire as a second frontend entry point.

type ScenarioId =
  | "valid"
  | "stale_attempt"
  | "missing_proof"
  | "inactive_target"
  | "legacy"
  | "unknown_schema"
  | "conflict_409";

type U05ViewMode = "both" | "c2" | "c3";
type AuthPreset = "owner" | "bob" | "logged_out";
type EvalDatasetId = "mixed" | "falsely_verified" | "empty";

const u05RepoContext = u05Fixture.repo_context as RepoContext;
const u05Coverage = u05Fixture.coverage as Coverage[];
const u05Findings = u05Fixture.findings as Finding[];
const u05Proposals = u05Fixture.proposals as Proposal[];
const u05Reviews = u05Fixture.reviews as Review[];
const u05Checks = u05Fixture.checks as Check[];
const u05Observations = u05Fixture.observations as Observation[];
const u05Attempts = u05Fixture.attempts as PatchAttempt[];
const u05DisconnectGap = u05Fixture.c2_scenario.disconnect_gap as DisconnectGap;

const reportBundle = reportFixture as unknown as ReportBundle;

const evalDatasetsMap = outcomesFixture.datasets as unknown as Record<
  EvalDatasetId,
  EvaluationDataset
>;
const evalDatasetsList: EvaluationDataset[] = [
  evalDatasetsMap.mixed,
  evalDatasetsMap.falsely_verified,
  evalDatasetsMap.empty,
];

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

function buildAuthContext(preset: AuthPreset): ReportAuthContext {
  switch (preset) {
    case "owner":
      return {
        requestOwnerId: "alice",
        bundleOwnerId: "alice",
        sessionActive: true,
      };
    case "bob":
      return {
        requestOwnerId: "bob",
        bundleOwnerId: "alice",
        sessionActive: true,
      };
    case "logged_out":
      return {
        requestOwnerId: "",
        bundleOwnerId: "alice",
        sessionActive: false,
      };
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
  const [stream, setStream] = useState<RunStreamState>(() => createInitialStreamState("run-a"));
  const [targets, setTargets] = useState<DeploymentTarget[]>(
    () => s01Fixture as unknown as DeploymentTarget[]
  );
  const [selectedTargetId, setSelectedTargetId] = useState<string | null>(null);
  const [userRole, setUserRole] = useState<"owner" | "guest" | "demo">("owner");
  const [targetModalOpen, setTargetModalOpen] = useState(false);

  // U05 state
  const [u05AttemptDigest, setU05AttemptDigest] = useState<string>(
    u05Attempts[2]?.artifact_digest ?? "d1"
  );
  const [u05View, setU05View] = useState<U05ViewMode>("both");

  // U06 state
  const [authPreset, setAuthPreset] = useState<AuthPreset>("owner");

  // U07 state
  const [webglSupported, setWebglSupported] = useState(true);
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(false);

  // U08 state
  const [evalDatasetId, setEvalDatasetId] = useState<EvalDatasetId>("mixed");

  useEffect(() => {
    document.title = "CONDUIT · Sukant Interactive Preview (U01–U08)";
  }, []);

  const log = (msg: string) =>
    setEventLog((prev) => [`[${new Date().toLocaleTimeString()}] ${msg}`, ...prev].slice(0, 16));

  const sendMockEvent = (overrides: Partial<PipelineEvent> & { seq: number }) => {
    const ev: PipelineEvent = {
      schema_version: CONTRACT_SCHEMA_VERSION,
      run_id: "run-a",
      at: new Date().toISOString(),
      type: "transition",
      state: "analyzing_repo",
      summary_redacted: `Mock event seq ${overrides.seq}`,
      evidence_refs: [],
      ...overrides,
    };
    setStream((prev) => applyPipelineEvent(prev, ev, Date.now()));
    log(
      `U03 Event seq #${ev.seq} (${ev.type} → ${ev.state}${
        ev.agent_id ? ` / ${ev.agent_id}:${ev.agent_status}` : ""
      })`
    );
  };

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
    log(
      `Switched account → ${login} (previous scoped state cleared${
        seedSampleData ? "; seeded mock data" : ""
      })`
    );
  };

  const doLogout = () => {
    sessionRef.current.logout();
    setSessionTick((t) => t + 1);
    log("Logged out (credentials, CSRF, runs, approvals, streams cleared)");
  };

  const candidate = buildCandidate(scenario, baseSha);
  const authContext = useMemo(() => buildAuthContext(authPreset), [authPreset]);
  const activeEvalDataset = evalDatasetsMap[evalDatasetId] ?? evalDatasetsMap.mixed;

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
    <div
      style={{
        maxWidth: 1024,
        margin: "0 auto",
        padding: 24,
        display: "flex",
        flexDirection: "column",
        gap: 20,
      }}
    >
      <header
        style={{
          borderBottomWidth: 1,
          borderBottomStyle: "solid",
          borderBottomColor: "#334155",
          paddingBottom: 12,
        }}
      >
        <span
          style={{
            fontSize: 11,
            textTransform: "uppercase",
            letterSpacing: 1.2,
            color: "#38bdf8",
          }}
        >
          Dev/Test-Only Sandbox · Not a Production App
        </span>
        <h1 style={{ margin: "4px 0 0", fontSize: 22 }}>
          CONDUIT · Sukant Interactive Preview (U01–U08)
        </h1>
        <p style={{ margin: "4px 0 0", fontSize: 13, color: "#94a3b8" }}>
          Click buttons below to test real U01–U08 modules with mock data — no backend or credentials required.
        </p>
      </header>

      {/* U01 */}
      <section style={sectionStyle}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>U01 · Session, Legacy Mapping &amp; Guards</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
          <button
            id="u01-login-alice"
            name="u01_login_alice"
            type="button"
            onClick={() => loginAs("alice", "u1", "csrf-alice", true)}
            style={btn}
          >
            Sign in as Alice (with data)
          </button>
          <button
            id="u01-login-bob"
            name="u01_login_bob"
            type="button"
            onClick={() => loginAs("bob", "u2", "csrf-bob", false)}
            style={btn}
          >
            Switch to Bob (clean)
          </button>
          <button
            id="u01-logout"
            name="u01_logout"
            type="button"
            onClick={doLogout}
            style={btnMuted}
          >
            Logout
          </button>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 12, fontSize: 12 }}>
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

      {/* U02 */}
      <section style={sectionStyle}>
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
              id={`u02-scenario-${id}`}
              name={`u02_scenario_${id}`}
              type="button"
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

      {/* U03 */}
      <section style={sectionStyle}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>
          U03 · Event Reducer &amp; Live 7-Agent Board (Live Component)
        </h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 14 }}>
          <button
            id="u03-seq-1"
            name="u03_seq_1"
            type="button"
            onClick={() => {
              sendMockEvent({
                seq: 1,
                type: "agent_start",
                state: "analyzing_repo",
                agent_id: "repo_analyzer",
                agent_status: "running",
                request_id: "req-1",
                attempt: 1,
                summary_redacted: "Analyzing repository context",
              });
            }}
            style={btn}
          >
            Seq 1: Repo Analyzer Running
          </button>
          <button
            id="u03-seq-2"
            name="u03_seq_2"
            type="button"
            onClick={() => {
              sendMockEvent({
                seq: 2,
                type: "agent_end",
                state: "scanning_app",
                agent_id: "repo_analyzer",
                agent_status: "completed",
                request_id: "req-1",
                attempt: 1,
                summary_redacted: "Repo context complete",
              });
            }}
            style={btn}
          >
            Seq 2: Repo Analyzer Done (or Replay Dup)
          </button>
          <button
            id="u03-seq-4"
            name="u03_seq_4"
            type="button"
            onClick={() => {
              sendMockEvent({
                seq: 4,
                type: "cancellation",
                state: "cancelled",
                summary_redacted: "Authoritative cancellation confirmed (seq 3 skipped — C4)",
              });
            }}
            style={btn}
          >
            Seq 4: Skip 3 &amp; Confirm Cancel (C4)
          </button>
          <button
            id="u03-seq-5"
            name="u03_seq_5"
            type="button"
            onClick={() => {
              sendMockEvent({
                seq: 5,
                type: "agent_start",
                state: "patching",
                agent_id: "coder",
                agent_status: "running",
                request_id: "req-late",
                attempt: 1,
                summary_redacted: "Late coder event after cancel",
              });
            }}
            style={btn}
          >
            Seq 5: Late Event After Cancel
          </button>
          <button
            id="u03-silent"
            name="u03_silent"
            type="button"
            onClick={() => {
              setStream((prev) =>
                detectSilentStream(prev, (prev.last_event_at_ms ?? Date.now()) + 20000, 15000)
              );
              log("U03 Simulated silent stream (20s idle)");
            }}
            style={btn}
          >
            Simulate Silent Stream
          </button>
          <button
            id="u03-reconcile"
            name="u03_reconcile"
            type="button"
            onClick={() => {
              setStream((prev) =>
                reconcileFromSnapshot(prev, {
                  run_id: "run-a",
                  state: prev.state,
                  last_seq: prev.last_seq,
                  cancelled: prev.cancellation_confirmed,
                })
              );
              log("U03 Reconciled from authoritative snapshot");
            }}
            style={btn}
          >
            Reconcile Snapshot
          </button>
          <button
            id="u03-reset"
            name="u03_reset"
            type="button"
            onClick={() => {
              setStream(createInitialStreamState("run-a"));
              log("U03 Stream reset to initial queued state");
            }}
            style={btnMuted}
          >
            Reset U03
          </button>
        </div>

        <PipelineStatus
          stream={stream}
          onRequestCancel={() => {
            setStream((prev) => requestCancellation(prev));
            log("U03 Cancellation requested (pending backend confirmation)");
          }}
          onReconcile={() => {
            setStream((prev) =>
              reconcileFromSnapshot(prev, {
                run_id: "run-a",
                state: prev.state,
                last_seq: prev.last_seq,
                cancelled: prev.cancellation_confirmed,
              })
            );
            log("U03 Reconcile Now clicked");
          }}
        />
      </section>

      {/* U04 */}
      <section style={sectionStyle}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>U04 · Authorized Target UI (Live Component)</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 14 }}>
          <button
            id="u04-role-owner"
            name="u04_role_owner"
            type="button"
            onClick={() => {
              setUserRole("owner");
              log("U04 Role → owner");
            }}
            style={userRole === "owner" ? btnActive : btn}
          >
            Role: Owner
          </button>
          <button
            id="u04-role-guest"
            name="u04_role_guest"
            type="button"
            onClick={() => {
              setUserRole("guest");
              log("U04 Role → guest (target selection blocked)");
            }}
            style={userRole === "guest" ? btnActive : btn}
          >
            Role: Guest
          </button>
          <button
            id="u04-role-demo"
            name="u04_role_demo"
            type="button"
            onClick={() => {
              setUserRole("demo");
              log("U04 Role → demo (target selection blocked)");
            }}
            style={userRole === "demo" ? btnActive : btn}
          >
            Role: Demo
          </button>
          <button
            id="u04-reset"
            name="u04_reset"
            type="button"
            onClick={() => {
              setTargets(s01Fixture as unknown as DeploymentTarget[]);
              setSelectedTargetId(null);
              setUserRole("owner");
              log("U04 Reset targets to S01 fixture");
            }}
            style={btnMuted}
          >
            Reset U04
          </button>
        </div>

        <TargetSelector
          repoUrl="https://github.com/example/repo-a"
          refName="main"
          targets={targets}
          selectedTargetId={selectedTargetId}
          onSelectTarget={(id) => {
            setSelectedTargetId(id);
            log(`U04 Target selection → ${id ?? "code-only (no target_id)"}`);
          }}
          isGuest={userRole === "guest"}
          isDemo={userRole === "demo"}
          onOpenManager={() => setTargetModalOpen(true)}
          onLaunch={(payload) => log(`U04 Preview launch payload → ${JSON.stringify(payload)}`)}
        />

        <TargetManagerModal
          isOpen={targetModalOpen}
          onClose={() => setTargetModalOpen(false)}
          targets={targets}
          isOwner={userRole === "owner"}
          onRegister={(input) => {
            const newTarget: DeploymentTarget = {
              target_id: `target-${targets.length + 1}`,
              label: input.label,
              mode: "read_only",
              status: "pending_setup",
              allowed_domains: input.allowed_domains,
              allowed_ports: input.allowed_ports,
              allowed_config_paths: input.allowed_config_paths,
              last_heartbeat_at: null,
              policy_revision: 1,
              token_generation: 1,
            };
            setTargets((prev) => [...prev, newTarget]);
            log(`U04 Registered ${newTarget.target_id} (${newTarget.label}, read_only)`);
            return { target: newTarget, oneUseSetupToken: `mock-setup-${newTarget.target_id}` };
          }}
          onHeartbeat={(id) => {
            const now = new Date().toISOString();
            setTargets((prev) =>
              prev.map((t) =>
                t.target_id === id ? { ...t, status: "active", last_heartbeat_at: now } : t
              )
            );
            log(`U04 Heartbeat received for ${id}`);
          }}
          onRotateToken={(id) => {
            setTargets((prev) =>
              prev.map((t) =>
                t.target_id === id ? { ...t, token_generation: t.token_generation + 1 } : t
              )
            );
            log(`U04 Rotated token for ${id}`);
            return `mock-rotated-${id}-${Date.now().toString().slice(-4)}`;
          }}
          onRevoke={(id) => {
            setTargets((prev) =>
              prev.map((t) => (t.target_id === id ? { ...t, status: "revoked" } : t))
            );
            log(`U04 Revoked ${id}`);
          }}
        />
      </section>

      {/* U05 */}
      <section style={sectionStyle}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>
          U05 · Findings, Evidence, Inspection &amp; Verification (Live Components)
        </h2>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 8,
            marginBottom: 14,
            alignItems: "center",
          }}
        >
          <span style={{ fontSize: 12, color: "#94a3b8" }}>Attempt:</span>
          {u05Attempts.map((att, idx) => (
            <button
              key={att.artifact_digest}
              id={`u05-attempt-${idx + 1}`}
              name={`u05_attempt_${idx + 1}`}
              type="button"
              onClick={() => {
                setU05AttemptDigest(att.artifact_digest);
                log(`U05 Selected Attempt #${idx + 1} (${att.artifact_digest})`);
              }}
              style={u05AttemptDigest === att.artifact_digest ? btnActive : btn}
            >
              Attempt #{idx + 1} ({att.artifact_digest})
            </button>
          ))}
          <span style={{ fontSize: 12, color: "#94a3b8", marginLeft: 8 }}>View:</span>
          {(
            [
              ["both", "C2 + C3 Views"],
              ["c2", "C2 View (Disconnect Gap)"],
              ["c3", "C3 View (Partial Verification)"],
            ] as [U05ViewMode, string][]
          ).map(([mode, label]) => (
            <button
              key={mode}
              id={`u05-view-${mode}`}
              name={`u05_view_${mode}`}
              type="button"
              onClick={() => {
                setU05View(mode);
                log(`U05 View → ${label}`);
              }}
              style={u05View === mode ? btnActive : btn}
            >
              {label}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <EvidencePanel
            key={u05AttemptDigest}
            runId={u05Fixture.run_id}
            schemaVersion={u05Fixture.schema_version}
            repoContext={u05RepoContext}
            coverage={u05Coverage}
            findings={u05Findings}
            proposals={u05Proposals}
            reviews={u05Reviews}
            attempts={u05Attempts}
            initialAttemptDigest={u05AttemptDigest}
            onCopyProposal={(payload) => {
              log(
                `U05 Copied ${payload.exported_kind} bound to attempt ${payload.attempt} (${payload.artifact_digest})`
              );
            }}
            onDownloadProposal={(payload, filename) => {
              log(
                `U05 Downloaded ${filename} (attempt ${payload.attempt}, digest ${payload.artifact_digest})`
              );
            }}
          />

          {(u05View === "both" || u05View === "c2") && (
            <InspectionFeed
              observations={u05Observations}
              disconnectGap={u05DisconnectGap}
              zeroCodeFindings={u05Fixture.c2_scenario.zero_code_findings}
              scenarioLabel="C2 · target-a (read_only)"
            />
          )}

          {(u05View === "both" || u05View === "c3") && (
            <VerificationTable
              checks={u05Checks}
              findings={u05Findings}
              candidateDigest={u05Fixture.c3_scenario.candidate_digest}
              reviewVerdict="approved"
              missingRequiredCheckIds={u05Fixture.c3_scenario.missing_required_check_ids}
              pushAllowed={u05Fixture.c3_scenario.push_allowed}
            />
          )}
        </div>
      </section>

      {/* U06 */}
      <section style={sectionStyle}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>
          U06 · Reports &amp; Exports (Live Component)
        </h2>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 8,
            marginBottom: 14,
            alignItems: "center",
          }}
        >
          <span style={{ fontSize: 12, color: "#94a3b8" }}>Auth Context:</span>
          <button
            id="u06-auth-owner"
            name="u06_auth_owner"
            type="button"
            onClick={() => {
              setAuthPreset("owner");
              log("U06 Auth → Owner (alice, sessionActive=true)");
            }}
            style={authPreset === "owner" ? btnActive : btn}
          >
            Owner (run owner)
          </button>
          <button
            id="u06-auth-bob"
            name="u06_auth_bob"
            type="button"
            onClick={() => {
              setAuthPreset("bob");
              log("U06 Auth → Cross-Account (bob, denied)");
            }}
            style={authPreset === "bob" ? btnActive : btn}
          >
            Cross-Account (bob)
          </button>
          <button
            id="u06-auth-logged-out"
            name="u06_auth_logged_out"
            type="button"
            onClick={() => {
              setAuthPreset("logged_out");
              log("U06 Auth → Logged Out (sessionActive=false)");
            }}
            style={authPreset === "logged_out" ? btnActive : btn}
          >
            Logged Out
          </button>
          <span style={{ fontSize: 12, color: "#94a3b8" }}>
            Current:{" "}
            <code>
              {authContext.sessionActive ? authContext.requestOwnerId : "logged_out"}
            </code>{" "}
            / owner: <code>{authContext.bundleOwnerId}</code>
          </span>
        </div>

        <ReportsDrawer
          bundle={reportBundle}
          authContext={authContext}
          onExport={(res) => {
            log(`U06 Exported ${res.filename} (${res.format.toUpperCase()})`);
          }}
        />
      </section>

      {/* U07 */}
      <section style={sectionStyle}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>
          U07 · Accessible Scene Adapter (Synced to Live U03 Stream)
        </h2>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 16,
            marginBottom: 14,
            alignItems: "center",
            fontSize: 13,
          }}
        >
          <label
            htmlFor="u07-webgl-supported"
            style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}
          >
            <input
              id="u07-webgl-supported"
              name="u07_webgl_supported"
              type="checkbox"
              checked={webglSupported}
              onChange={(e) => {
                setWebglSupported(e.target.checked);
                log(`U07 WebGL Supported → ${e.target.checked}`);
              }}
            />
            WebGL Supported
          </label>
          <label
            htmlFor="u07-reduced-motion"
            style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}
          >
            <input
              id="u07-reduced-motion"
              name="u07_reduced_motion"
              type="checkbox"
              checked={prefersReducedMotion}
              onChange={(e) => {
                setPrefersReducedMotion(e.target.checked);
                log(`U07 Prefers Reduced Motion → ${e.target.checked}`);
              }}
            />
            Prefers Reduced Motion
          </label>
        </div>

        <SceneAdapter
          stream={stream}
          webglSupported={webglSupported}
          prefersReducedMotion={prefersReducedMotion}
        />
      </section>

      {/* U08 */}
      <section style={sectionStyle}>
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>
          U08 · Evaluation Dashboard (Offline Adjudication)
        </h2>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 8,
            marginBottom: 14,
            alignItems: "center",
          }}
        >
          <span style={{ fontSize: 12, color: "#94a3b8" }}>Dataset:</span>
          {(
            [
              ["mixed", "mixed"],
              ["falsely_verified", "falsely_verified"],
              ["empty", "empty"],
            ] as [EvalDatasetId, string][]
          ).map(([id, label]) => (
            <button
              key={id}
              id={`u08-dataset-${id}`}
              name={`u08_dataset_${id}`}
              type="button"
              onClick={() => {
                setEvalDatasetId(id);
                log(`U08 Dataset → ${label}`);
              }}
              style={evalDatasetId === id ? btnActive : btn}
            >
              {label}
            </button>
          ))}
        </div>

        <EvaluationDashboard
          dataset={activeEvalDataset}
          datasets={evalDatasetsList}
          onSelectDataset={(id) => {
            if (id === "mixed" || id === "falsely_verified" || id === "empty") {
              setEvalDatasetId(id);
              log(`U08 Dataset selected → ${id}`);
            }
          }}
        />
      </section>

      {/* Event Log */}
      <section style={sectionStyle}>
        <h2 style={{ margin: "0 0 8px", fontSize: 14 }}>Event Log</h2>
        <pre style={{ ...pre, maxHeight: 200, overflow: "auto" }}>{eventLog.join("\n")}</pre>
      </section>
    </div>
  );
}

const sectionStyle: React.CSSProperties = {
  borderWidth: 1,
  borderStyle: "solid",
  borderColor: "#334155",
  borderRadius: 10,
  padding: 16,
  background: "#0f172a",
};

const btn: React.CSSProperties = {
  padding: "6px 12px",
  borderRadius: 6,
  borderWidth: 1,
  borderStyle: "solid",
  borderColor: "#475569",
  background: "#1e293b",
  color: "#f8fafc",
  cursor: "pointer",
  fontSize: 12,
};

const btnActive: React.CSSProperties = {
  ...btn,
  background: "#2563eb",
  borderColor: "#3b82f6",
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
  borderWidth: 1,
  borderStyle: "solid",
  borderColor: "#1e293b",
  whiteSpace: "pre-wrap",
  wordBreak: "break-word",
};

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <SandboxApp />
  </React.StrictMode>
);
