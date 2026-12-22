export const CONTRACT_SCHEMA_VERSION = "1.0.0" as const;
export const SUPPORTED_SCHEMA_MAJOR = 1;

export type AgentId =
  | "repo_analyzer"
  | "scanner"
  | "inspector"
  | "infra_analyzer"
  | "coder"
  | "reviewer"
  | "tester";

export type AgentStatus =
  | "completed"
  | "incomplete"
  | "unavailable"
  | "failed"
  | "skipped"
  | "cancelled";

export type LifecycleEventStatus = AgentStatus | "queued" | "running";

export type ExecutionState =
  | "queued"
  | "cloning"
  | "analyzing_repo"
  | "scanning_app"
  | "inspecting_infra"
  | "analyzing_infra"
  | "patching"
  | "reviewing"
  | "testing"
  | "awaiting_approval"
  | "completed"
  | "failed"
  | "rejected"
  | "cancelled";

export const TERMINAL_STATES: readonly ExecutionState[] = [
  "completed",
  "failed",
  "rejected",
  "cancelled",
] as const;

export type CoverageStatus = "completed" | "incomplete" | "unavailable" | "failed" | "skipped";

export type CheckStatus = "passed" | "failed" | "skipped" | "not_performed" | "inconclusive";

export type FindingLayer = "code" | "infrastructure";
export type Severity = "critical" | "high" | "medium" | "low" | "info";
export type Confidence = "high" | "medium" | "low";
export type FindingStatus = "observed" | "suspected" | "confirmed" | "unresolved" | "fixed_verified";
export type ReviewVerdict = "approved" | "changes_requested" | "rejected";
export type ProposalKind = "repo_patch" | "host_instruction";

export type EventType =
  | "transition"
  | "agent_start"
  | "agent_end"
  | "operation"
  | "decision"
  | "retry"
  | "approval"
  | "cancellation"
  | "delivery";

export interface VersionedEnvelope {
  schema_version: string;
  run_id: string;
}

export interface RepoContext {
  repo_id: string;
  ref: string;
  base_sha: string;
  languages: string[];
  frameworks: string[];
  manifests: string[];
  entry_points: string[];
  routes: string[];
  declared_ports: number[];
  configs: string[];
  test_roots: string[];
}

export interface Operation {
  id: string;
  args: Record<string, unknown>;
  nonce?: string;
  expires_at?: string;
  policy_revision?: number;
}

export interface PolicyScope {
  domains: string[];
  allowed_domains: string[];
  allowed_ports: number[];
  allowed_config_paths: string[];
  mode?: "read_only";
}

export interface Policy {
  revision: number;
  scope: PolicyScope;
  max_attempts: number;
  max_inspection_steps: number;
  max_inspection_loops: number;
}

export interface Cancellation {
  requested: boolean;
  revision: number;
  requested_at?: string;
  reason?: string;
}

export interface EvidenceRef {
  id: string;
  source_agent: AgentId | "legacy";
  source_type: string;
  ref_id: string;
  captured_at: string;
  excerpt_redacted: string;
  limitations: string[];
  target_id?: string;
  base_sha?: string;
  artifact_digest?: string;
}

export interface Coverage {
  domain: string;
  tool: string;
  version?: string;
  status: CoverageStatus;
  expected_count?: number;
  inspected_count?: number;
  reason?: string;
  ruleset_id?: string;
}

export interface AffectedResource {
  kind: string;
  locator: string;
  line?: number;
}

export interface Finding {
  id: string;
  layer: FindingLayer;
  category: string;
  rule: string;
  title: string;
  description: string;
  severity: Severity;
  confidence: Confidence;
  affected_resource: AffectedResource;
  evidence_refs: EvidenceRef[];
  source_agent: AgentId | "legacy";
  status: FindingStatus;
  impact: string;
  remediation_direction: string;
}

export interface Observation {
  id: string;
  target_id: string;
  domain: string;
  summary: string;
  facts: Record<string, unknown>;
  evidence_refs: EvidenceRef[];
  limitations: string[];
}

export interface InspectionRequest {
  operation: Operation;
  reason: string;
}

export interface AgentError {
  code: string;
  message_redacted: string;
  retryable: boolean;
  agent_id: AgentId | "legacy";
  request_id: string;
  evidence_refs: EvidenceRef[];
}

export interface ExecutionMetadata {
  attempt: number;
  started_at: string;
  ended_at: string;
  duration_ms: number;
  agent_version: string;
  artifact_digest?: string;
}

export interface Proposal {
  id: string;
  kind: ProposalKind;
  finding_ids: string[];
  evidence_refs: EvidenceRef[];
  component: string;
  change_redacted: string;
  pre_checks: string[];
  impact: string;
  risk: string;
  rollback: string[];
  manual_verification: string[];
  status: "proposed";
  artifact_digest: string;
}

export interface Review {
  artifact_digest: string;
  finding_ids: string[];
  verdict: ReviewVerdict;
  issues: string[];
  summary_redacted: string;
}

export interface Check {
  id: string;
  finding_ids: string[];
  proposal_ids: string[];
  artifact_digest: string;
  required: boolean;
  applicable: boolean;
  status: CheckStatus;
  reason?: string;
  evidence_refs: EvidenceRef[];
}

export interface AgentInput extends VersionedEnvelope {
  agent_id: AgentId;
  request_id: string;
  actor_id: string;
  repo_context: RepoContext;
  target_id?: string;
  operation: Operation;
  policy: Policy;
  previous_evidence_refs: EvidenceRef[];
  deadline_at: string;
  cancellation: Cancellation;
  attempt: number;
}

export interface AgentOutput extends VersionedEnvelope {
  request_id: string;
  agent_id: AgentId;
  status: AgentStatus;
  findings: Finding[];
  evidence_refs: EvidenceRef[];
  coverage: Coverage[];
  errors: AgentError[];
  warnings: AgentError[];
  execution: ExecutionMetadata;
  repo_context?: RepoContext;
  observations?: Observation[];
  inspection_requests?: InspectionRequest[];
  proposals?: Proposal[];
  review?: Review;
  checks?: Check[];
}

export interface PipelineEvent extends VersionedEnvelope {
  seq: number;
  at: string;
  type: EventType;
  state: ExecutionState;
  summary_redacted: string;
  agent_id?: AgentId;
  agent_status?: LifecycleEventStatus;
  request_id?: string;
  attempt?: number;
  evidence_refs: EvidenceRef[];
}

export interface ReportSection<T> {
  findings: Finding[];
  coverage: Coverage[];
  evidence_refs: EvidenceRef[];
  limitations: string[];
  extra?: T;
}

export interface FindingOutcome {
  finding_id: string;
  status: "fixed_verified" | "unresolved" | "partial" | "not_applicable";
  reason: string;
  evidence_refs: EvidenceRef[];
}

export interface ReportBundle extends VersionedEnvelope {
  generated_at: string;
  scope: {
    repo_id: string;
    base_sha: string;
    target_id?: string;
    mode?: "code_only" | "code_and_infra";
  };
  application_security: ReportSection<never>;
  infrastructure_security: ReportSection<{ observations?: Observation[] }>;
  remediation: {
    proposals: Proposal[];
    reviews: Review[];
    checks: Check[];
    outcomes: FindingOutcome[];
  };
  execution_history: PipelineEvent[];
  executive_summary: {
    overall_risk: Severity | "none" | "unknown";
    counts_by_severity: Record<Severity, number>;
    counts_by_status: Record<FindingStatus, number>;
    coverage_gaps: string[];
    missing_evidence_warnings: string[];
  };
}

// --- Legacy shapes mirroring viewr/src/lib/api.ts ---

export type LegacyState =
  | "queued"
  | "cloning"
  | "awaiting_approval"
  | "cancelled"
  | "scanning"
  | "patching"
  | "reviewing"
  | "testing"
  | "completed"
  | "failed"
  | "rejected";

export interface LegacyFinding {
  id: string;
  rule: string;
  severity: string;
  file: string;
  line: number;
  message: string;
}

export interface LegacyCheck {
  name: string;
  command: string;
  status: "passed" | "failed" | "skipped" | "unavailable";
  exit_code: number | null;
  output: string;
}

export interface LegacyRun {
  id: string;
  repo_url: string;
  base_sha: string;
  attempts: number;
  max_attempts?: number;
  files: string[];
  local_path?: string | null;
  branch?: string | null;
  commit_sha?: string | null;
  demo: boolean;
  policy: { auto_pr: boolean; actions: string[]; branch_protected?: boolean };
  state: LegacyState;
  verified: boolean;
  error: string;
  pr_url: string | null;
  created_at?: string;
  history: { state: LegacyState; at: string; note: string }[];
  scan: { status: string; note: string; findings: LegacyFinding[] } | null;
  patch: { status: string; diff: string; explanation: string; note: string } | null;
  review: { status: string; verdict: string | null; approved: boolean | null; issues: string[]; summary: string } | null;
  tests: { checks: LegacyCheck[]; remaining_findings?: LegacyFinding[] } | null;
}

export interface AdaptedRunSnapshot {
  schema_version: string;
  run_id: string;
  state: ExecutionState;
  display_state_note?: string;
  legacy: boolean;
  historical_approval_allowed: boolean;
  can_authorize_delivery: boolean;
  actions_blocked: boolean;
  block_reason?: string;
  repo_url: string;
  base_sha: string;
  attempt: number;
  max_attempts?: number;
  policy_auto_pr: boolean;
  findings: Finding[];
  checks: Check[];
  evidence_refs: EvidenceRef[];
  history: { state: ExecutionState; at: string; note: string; legacy: boolean }[];
}

// --- Schema validation ---

export interface ParsedSchemaVersion {
  raw: string;
  major: number;
  minor: number;
  patch: number;
}

export function parseSchemaVersion(version: string | undefined | null): ParsedSchemaVersion | null {
  if (!version || typeof version !== "string") return null;
  const match = /^(\d+)\.(\d+)\.(\d+)$/.exec(version.trim());
  if (!match) return null;
  return {
    raw: version.trim(),
    major: Number(match[1]),
    minor: Number(match[2]),
    patch: Number(match[3]),
  };
}

export type SchemaCheckResult =
  | { ok: true; parsed: ParsedSchemaVersion; minorUpgrade: boolean }
  | { ok: false; reason: string; actionsBlocked: true };

export function checkSchemaCompatibility(version: string | undefined | null): SchemaCheckResult {
  const parsed = parseSchemaVersion(version);
  if (!parsed) {
    return {
      ok: false,
      reason: `Invalid or missing schema_version: ${String(version ?? "")}`,
      actionsBlocked: true,
    };
  }
  if (parsed.major !== SUPPORTED_SCHEMA_MAJOR) {
    return {
      ok: false,
      reason: `Unsupported schema major version ${parsed.major} (expected ${SUPPORTED_SCHEMA_MAJOR}.x.x)`,
      actionsBlocked: true,
    };
  }
  return {
    ok: true,
    parsed,
    minorUpgrade: parsed.minor > 0,
  };
}

// --- Redaction ---

const SECRET_PATTERNS: RegExp[] = [
  /gh[pousr]_[A-Za-z0-9_]{20,}/g,
  /github_pat_[A-Za-z0-9_]{20,}/g,
  /Bearer\s+[A-Za-z0-9\-._~+/]+=*/gi,
  /(api[_-]?key|token|secret|password)\s*[:=]\s*["']?[^\s"',]+["']?/gi,
];

export function redactSensitiveText(input: string): string {
  let out = input;
  for (const pattern of SECRET_PATTERNS) {
    out = out.replace(pattern, "[REDACTED]");
  }
  return out;
}

// --- Legacy mapping ---

const VALID_SEVERITIES = new Set<Severity>(["critical", "high", "medium", "low", "info"]);
const VALID_CHECK_STATUSES = new Set<CheckStatus>([
  "passed",
  "failed",
  "skipped",
  "not_performed",
  "inconclusive",
]);

export function mapLegacyState(state: LegacyState): ExecutionState {
  if (state === "scanning") return "scanning_app";
  return state;
}

export function mapLegacyCheckStatus(status: LegacyCheck["status"]): {
  status: CheckStatus;
  reason?: string;
} {
  if (status === "unavailable") {
    return {
      status: "not_performed",
      reason: "legacy_status: unavailable",
    };
  }
  if (VALID_CHECK_STATUSES.has(status)) {
    return {
      status,
      reason: status === "passed" ? undefined : `legacy_status: ${status}`,
    };
  }
  return {
    status: "inconclusive",
    reason: `unknown_legacy_status: ${String(status)}`,
  };
}

export function mapLegacyRun(run: LegacyRun): AdaptedRunSnapshot {
  const timestamp = run.created_at ?? "1970-01-01T00:00:00Z";
  const mappedState = mapLegacyState(run.state);

  const evidenceRefs: EvidenceRef[] = [];
  const findings: Finding[] = (run.scan?.findings ?? []).map((f) => {
    const evId = `legacy-ev-finding-${f.id}`;
    const ev: EvidenceRef = {
      id: evId,
      source_agent: "legacy",
      source_type: "legacy",
      ref_id: f.id,
      captured_at: timestamp,
      excerpt_redacted: redactSensitiveText(f.message),
      limitations: ["legacy_unstructured_evidence"],
      base_sha: run.base_sha,
    };
    evidenceRefs.push(ev);
    const sev = VALID_SEVERITIES.has(f.severity as Severity)
      ? (f.severity as Severity)
      : "info";

    return {
      id: f.id,
      layer: "code",
      category: "legacy_scan",
      rule: f.rule,
      title: f.rule,
      description: redactSensitiveText(f.message),
      severity: sev,
      confidence: "low",
      affected_resource: {
        kind: "file",
        locator: f.file,
        line: f.line,
      },
      evidence_refs: [ev],
      source_agent: "legacy",
      status: "observed",
      impact: "Legacy finding imported without structured impact assessment.",
      remediation_direction: "Re-run with contract 1.0.0 pipeline before authorizing delivery.",
    };
  });

  const checks: Check[] = (run.tests?.checks ?? []).map((c, idx) => {
    const mapped = mapLegacyCheckStatus(c.status);
    const evId = `legacy-ev-check-${idx + 1}`;
    const ev: EvidenceRef = {
      id: evId,
      source_agent: "legacy",
      source_type: "legacy",
      ref_id: c.name,
      captured_at: timestamp,
      excerpt_redacted: redactSensitiveText(c.output),
      limitations: ["legacy_unstructured_evidence"],
      base_sha: run.base_sha,
    };
    evidenceRefs.push(ev);

    return {
      id: `legacy-check-${idx + 1}`,
      finding_ids: findings.map((f) => f.id),
      proposal_ids: [],
      artifact_digest: "legacy-unbound",
      required: false,
      applicable: c.status !== "skipped",
      status: mapped.status,
      reason: mapped.reason,
      evidence_refs: [ev],
    };
  });

  return {
    schema_version: "legacy",
    run_id: run.id,
    state: mappedState,
    display_state_note:
      run.state === "scanning" ? "Legacy state 'scanning' mapped to 'scanning_app' for display." : undefined,
    legacy: true,
    historical_approval_allowed: false,
    can_authorize_delivery: false,
    actions_blocked: true,
    block_reason: "Legacy history cannot authorize delivery or verification.",
    repo_url: run.repo_url,
    base_sha: run.base_sha,
    attempt: run.attempts,
    max_attempts: run.max_attempts,
    // Migration policy: never inherit legacy auto_pr=true as authorization
    policy_auto_pr: false,
    findings,
    checks,
    evidence_refs: evidenceRefs,
    history: run.history.map((h) => ({
      state: mapLegacyState(h.state),
      at: h.at,
      note: redactSensitiveText(h.note),
      legacy: true,
    })),
  };
}

// --- Action gate ---

export interface ActionGateInput {
  schemaVersion: string | undefined | null;
  isLegacy: boolean;
  isStaleAttempt: boolean;
  targetRequired: boolean;
  targetActive: boolean;
  hasRequiredProof: boolean;
}

export interface ActionGateResult {
  allowed: boolean;
  reasons: string[];
}

export function evaluateActionGate(input: ActionGateInput): ActionGateResult {
  const reasons: string[] = [];

  if (input.isLegacy) {
    reasons.push("legacy_history_cannot_authorize_delivery");
  } else {
    const schemaCheck = checkSchemaCompatibility(input.schemaVersion);
    if (!schemaCheck.ok) {
      reasons.push(schemaCheck.reason);
    }
  }

  if (input.isStaleAttempt) {
    reasons.push("stale_attempt_blocked");
  }
  if (input.targetRequired && !input.targetActive) {
    reasons.push("inactive_or_revoked_target");
  }
  if (!input.hasRequiredProof) {
    reasons.push("missing_required_proof");
  }

  return {
    allowed: reasons.length === 0,
    reasons,
  };
}
