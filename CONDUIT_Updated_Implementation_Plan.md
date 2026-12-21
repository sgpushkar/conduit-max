# CONDUIT — Detailed Conversion & Implementation Plan

> **Goal:** Convert the current CONDUIT codebase (`orchestr/` + `viewr/`) from a 4-agent application-code-only SAST remediation pipeline into the full **Autonomous Multi-Agent Application and Infrastructure Security Analysis and Remediation Platform** specified in the CONDUIT Project Document (December 2026).

---

## 1. Current Codebase vs. Target PDF Gap Analysis

The existing repository already provides a working foundation (GitHub OAuth + PAT auth, CSRF/sessions, Semgrep scanning, LLM diff generation, adversarial review, Docker `--network none` test execution, Postgres/PgBouncer + `arq` Redis worker, and a React/Vite UI). Converting it to the PDF specification requires expanding **orchestration**, **agent specialization**, **target-host inspection**, **security redaction**, **cryptographic approval binding**, **live 3D visualization**, and **structured reporting**.

| Dimension | Current Implementation (`orchestr/` & `viewr/`) | Target Specification (PDF) | Conversion Action |
|---|---|---|---|
| **Orchestration** | Imperative `for attempt` loop inside `Orchestrator._execute` in [orchestrator.py](orchestr/app/services/orchestrator.py#L186-L333) | **LangGraph** stateful graph (`StateGraph`) with typed shared state, conditional routing, and bounded loops (§6) | **Replace** imperative loop with compiled LangGraph `StateGraph` + Postgres/Memory checkpointer |
| **Agents** | 4 agents: `scanner`, `coder`, `reviewer`, `tester` | **7 specialized agents**: Repo Analysis, App Vulnerability Scanner, Deployment Inspection, Infrastructure Analysis, Remediation/Coder, Reviewer, Testing & Verification (§5) | **Add 3 new agents**, **upgrade all 4 existing** |
| **App Analysis** | Semgrep SAST only in [scanner.py](orchestr/app/agents/scanner.py) | Repo structure/stack mapping + code, auth/authz, injection/API, vulnerable dependencies, and exposed secrets (§3.1, §5.1–5.2) | **Add** `repo_analyzer.py`; **expand** `scanner.py` with SCA + secret scan |
| **Infra Inspection** | None | Authorised outbound-only agent running allowlisted read-only OS/Docker/Proxy/DNS/Firewall commands dynamically (§3.2, §4.3, §5.3, App. A) | **Build** standalone `agent/` daemon + backend broker + `inspector.py` + `infra_analyzer.py` |
| **Finding Schema** | `{id, rule, severity, file, line, message, evidence}` in [schemas.py](orchestr/app/models/schemas.py#L36-L43) | `{id, run_id, layer, category, location, evidence[], state, severity, confidence, impact, remediation_direction, retry_count}` (App. A) | **Upgrade** Pydantic models + DB schema + UI |
| **Test Statuses** | `passed \| failed \| skipped \| unavailable` in [schemas.py](orchestr/app/models/schemas.py#L84) | `passed \| failed \| skipped \| not_performed \| inconclusive` (§5.7) | **Migrate** enum, verdict rules, and UI badges |
| **Secret Redaction** | None (raw files sent to LLM in `coder.py` / `reviewer.py`) | Redact secrets **before** model calls and **before** storage (App. B) | **Build** centralized `redaction.py` + agent-side redactor |
| **Reviewer Independence** | Separate LLM call without explanation, same model, no deterministic gates in [reviewer.py](orchestr/app/agents/reviewer.py) | Separate prompt & context + deterministic checks + optional separate model (App. B) | **Add** deterministic validators + config check gates |
| **Approval Safety** | Checks `base_sha` unchanged on GitHub; no patch hash binding in [orchestrator.py](orchestr/app/services/orchestrator.py#L357-L388) | Bind approval to both `commit_sha` AND `diff_hash`; explicit approval for sensitive infra changes (§8.4, App. A & B) | **Add** canonical `diff_hash` verification on `/approval` & `/approve` |
| **Live SSE in Queue Mode** | In-process `RunEventBus` in [events.py](orchestr/app/services/events.py) (breaks when `arq` worker runs in separate process) | Live SSE across API + worker (`GET /runs/{id}/events`, App. A) | **Bridge** `RunEventBus` via Redis Pub/Sub in queue mode |
| **3D & GSAP UI** | `PipelineScene.tsx` & `scrollProgress.ts` exist in `viewr/src/` but are **not mounted** in [App.tsx](viewr/src/App.tsx) | React + TypeScript + Vite + **Three.js / React Three Fiber** live workflow view + **GSAP** motion (§9) | **Mount & upgrade** live 3D 7-node LangGraph scene + GSAP |
| **Outputs & Reports** | Single JSON report + raw diff + basic tabs | 4 structured reports: App Security, Infra Security, Remediation, Execution History (§10) | **Build** structured report schemas, endpoints & UI export |

---

## 2. Target System Architecture & Monorepo Layout

```mermaid
flowchart TD
    UI["User Interface Layer (React + TypeScript + Vite + Three.js R3F + GSAP)"]
    API["Backend API & SSE Gateway (FastAPI + Auth + Rate Limiter + Redis Pub/Sub)"]
    LG["LangGraph Stateful Orchestrator (StateGraph + Postgres/Memory Checkpointer)"]
    Agents["7-Agent Intelligence Layer (Repo, AppScanner, Inspector, InfraAnalyzer, Coder, Reviewer, Tester)"]
    Redactor["Security & Secret Redaction Boundary (Pre-LLM + Pre-Storage Scrubbing)"]
    Broker["Agent Command Broker (Outbound-Only WSS / HTTPS Queue + Allowlist Validator)"]
    TargetAgent["Deployment Inspection Agent (conduit-agent on Authorised VPS / Host)"]
    Integrations["Integrations: GitHub API/Git, Semgrep/SCA/Secrets, Docker Sandbox, Linux Helper"]

    UI -->|"HTTPS / SSE"| API
    API --> LG
    LG --> Agents
    Agents <--> Redactor
    Agents -->|"Allowlisted Command Requests"| Broker
    Broker <-->|"Outbound-Only Auth Connection (WSS / Poll)"| TargetAgent
    Agents --> Integrations
```

### Target Repository Directory Structure

```text
conduit/
├── docker-compose.yml              # Postgres 16, PgBouncer, Redis 7, optional local seeded testbed
├── orchestr/                       # FastAPI + LangGraph Backend & Worker
│   ├── app/
│   │   ├── main.py                 # Lifespan, CORS, routers, Redis Pub/Sub SSE startup
│   │   ├── config.py               # Extended with LangGraph, Inspector, SCA, Reviewer LLM configs
│   │   ├── worker.py               # arq worker running LangGraph execute_run / resume_run
│   │   ├── api/
│   │   │   ├── auth.py             # Existing GitHub OAuth PKCE, PAT, guest, demo
│   │   │   ├── repos.py            # Existing repo/branch/workspace discovery
│   │   │   ├── runs.py             # /api/runs + /runs aliases, /approval (diff_hash), /reports
│   │   │   ├── targets.py          # NEW: Register/list/revoke VPS/host environments & scope
│   │   │   └── agent_ws.py         # NEW: Outbound-only agent register, heartbeat, WSS/poll, results
│   │   ├── graph/                  # NEW: LangGraph StateGraph orchestration
│   │   │   ├── state.py            # ConduitState TypedDict/Pydantic + reducers
│   │   │   ├── nodes.py            # 7 agent node wrappers + approval/delivery node
│   │   │   ├── edges.py            # Conditional routers (evidence, review, test, retry caps)
│   │   │   └── builder.py          # Compiled StateGraph + checkpointer wiring
│   │   ├── agents/
│   │   │   ├── repo_analyzer.py    # NEW (5.1): Stack, routes, configs, Docker/Compose inventory
│   │   │   ├── scanner.py          # UPGRADED (5.2): Semgrep + SCA + Secrets -> Finding v2
│   │   │   ├── inspector.py        # NEW (5.3): Dynamic command selection & interpretation loop
│   │   │   ├── infra_analyzer.py   # NEW (5.4): 6-area correlation + observed/suspected/confirmed
│   │   │   ├── coder.py            # UPGRADED (5.5): Code, dependency, repo-infra & host proposals
│   │   │   ├── reviewer.py         # UPGRADED (5.6): Isolated prompt/context + deterministic checks
│   │   │   └── tester.py           # UPGRADED (5.7): 5-state checks + config/service verification
│   │   ├── db/
│   │   │   ├── models.py           # RunRow + TargetRow + CommandLogRow + ApprovalAuditRow
│   │   │   └── store.py            # PgStore extensions for targets, audit logs, diff_hash checks
│   │   ├── models/
│   │   │   └── schemas.py          # Unified Finding v2, RepoContext, Target, Proposals, Reports
│   │   ├── security/
│   │   │   ├── redaction.py        # NEW: Secret/PII scrubbing before LLM & before DB/SSE
│   │   │   ├── allowlist.py        # NEW: Shared canonical command catalog & arg validator
│   │   │   ├── crypto.py           # Fernet + HMAC/SHA-256 diff_hash & agent token hashing
│   │   │   ├── ratelimit.py        # Existing sliding window limiter
│   │   │   ├── sessions.py         # Existing server-side sessions
│   │   │   └── validation.py       # URL/ref/path validation + host/scope validation
│   │   └── services/
│   │       ├── orchestrator.py     # Thin facade over LangGraph invoke/resume/publish/report
│   │       ├── agent_broker.py     # NEW: Dispatches commands to connected conduit-agent & awaits
│   │       ├── events.py           # UPGRADED: In-memory + Redis Pub/Sub cross-process SSE
│   │       ├── llm.py              # UPGRADED: Redaction hook, JSON schema enforcement, model routing
│   │       ├── github.py           # Existing GitHub API client
│   │       ├── proc.py             # Existing subprocess wrapper
│   │       └── reports.py          # NEW (§10): Generates 4 structured report artifacts
│   └── migrations/versions/
│       ├── 0001_runs.py            # Existing
│       └── 0002_targets_audit.py   # NEW: targets, command_logs, langgraph checkpoints
├── agent/                          # NEW: Standalone Deployment Inspection Agent (runs on target VPS)
│   ├── pyproject.toml
│   ├── README.md                   # Installation, systemd unit, sudoers narrow helper instructions
│   ├── conduit_agent/
│   │   ├── main.py                 # CLI + outbound WSS/HTTPS polling loop
│   │   ├── allowlist.py            # Immutable local allowlist + strict argument validators
│   │   ├── executor.py             # shell=False array runner + RLIMIT + timeout + narrow sudo helper
│   │   ├── redactor.py             # Local secret redaction BEFORE egress to backend
│   │   └── config.py               # Target ID, backend URL, token, allowed config paths
│   ├── deploy/
│   │   ├── conduit-agent.service   # Hardened systemd unit (NoNewPrivileges, ProtectSystem, etc.)
│   │   ├── conduit-probe-helper    # Narrow privileged helper for ss -tulpn & nft list ruleset
│   │   └── sudoers.d-conduit       # Exact least-privilege sudoers rule
│   └── tests/
│       └── test_agent_security.py  # Tests shell injection rejection, allowlist lock, local redaction
├── viewr/                          # React + TypeScript + Vite + Three.js R3F + GSAP
│   └── src/
│       ├── scenes/PipelineScene.tsx # UPGRADED: Live 7-node 3D LangGraph + loop edges + GSAP camera
│       ├── components/
│       │   ├── TargetManagerModal.tsx # NEW: Register/manage VPS targets, scopes & agent install cmd
│       │   ├── InspectionFeed.tsx     # NEW: Live command allowlist execution & redacted output log
│       │   ├── ReportsDrawer.tsx      # NEW: 4-report suite viewer & JSON/Markdown export (§10)
│       │   └── ... (upgraded Navbar, ScannerHero, PipelineBoard, RemediationWorkspace)
│       └── lib/api.ts              # Extended types & API calls for targets, infra, diff_hash, reports
├── fixtures/
│   └── fullstack_vuln/             # NEW: Seeded vulnerable app + Docker Compose + Nginx + rate-limit testbed
└── evals/                          # NEW: Evaluation harness for App. B precision/recall/false-verified=0%
```

---

## 3. Detailed Phase-by-Phase Implementation Plan

---

### Phase 0: Unified Data Models, Secret Redaction, Storage & Cryptographic Safety

**Objective:** Establish the security boundary, canonical schemas (Appendix A), cross-process SSE, and database tables so all subsequent phases write safe, structured, redacted state.

#### 0.1 Secret Redaction Engine (`orchestr/app/security/redaction.py`)
- Implement `redact_text(text: str, extra_patterns: list[str] = ()) -> tuple[str, int]` and `redact_obj(data: Any) -> Any`:
  - Patterns covered:
    - Private keys (`-----BEGIN [A-Z ]*PRIVATE KEY----- ... -----END ...-----`)
    - GitHub tokens (`ghp_`, `gho_`, `github_pat_`, `ghs_`), AWS keys (`AKIA...`, `AWS_SECRET_ACCESS_KEY`), GCP/Gemini keys (`AIza...`, `AQ....`), Slack/Stripe/OpenAI/Anthropic keys (`sk-...`)
    - Bearer / Basic `Authorization:` headers and `Cookie:` / `Set-Cookie:` values
    - Database & Redis connection URIs with embedded credentials (`postgres://user:pass@`, `redis://:pass@`, `mongodb+srv://...`)
    - Generic key-value assignments in `.env`, YAML, JSON, and `nginx.conf` (`password`, `secret`, `api_key`, `token`, `ssl_certificate_key`, `auth_basic_user_file` inline hashes)
  - Replace matched secrets with deterministic placeholders like `[REDACTED:GITHUB_TOKEN]` or `[REDACTED:PRIVATE_KEY]` so line numbers and structural context remain intact for Coder/Reviewer without exposing secrets.
- Wire `redact_text` / `redact_obj` into:
  1. `orchestr/app/services/llm.py` (`complete()` wrapper redacts both `system` and `user` prompts before HTTP POST, logging redaction count).
  2. `orchestr/app/db/store.py` (`PgStore.save()` redacts run payloads defensively before DB commit).
  3. `orchestr/app/services/events.py` (before SSE broadcast).

#### 0.2 Canonical Schemas (`orchestr/app/models/schemas.py`)
Update and expand Pydantic models to match Appendix A and §5–§10:
- **RunState (extended):**
  - `queued`, `cloning`, `analyzing_repo`, `scanning_app`, `inspecting_infra`, `analyzing_infra`, `patching`, `reviewing`, `testing`, `awaiting_approval`, `completed`, `rejected`, `failed`, `cancelled`
  - Update `ALLOWED` transition map to include conditional loops:
    - `analyzing_repo -> {scanning_app, inspecting_infra}`
    - `scanning_app -> {inspecting_infra, analyzing_infra, patching, completed}`
    - `inspecting_infra -> {analyzing_infra, failed, cancelled}`
    - `analyzing_infra -> {inspecting_infra, patching, completed}` *(supports `need more evidence` loop)*
    - `patching -> {reviewing, patching}`
    - `reviewing -> {patching, testing, rejected, completed}`
    - `testing -> {patching, awaiting_approval, completed}`
- **EvidenceRef:**
  - `id: str`, `source_type: Literal["code_excerpt", "command_output", "config_excerpt", "test_output"]`, `ref_id: str` (e.g., `command_id` or `file:line`), `excerpt: str` (redacted), `captured_at: datetime`
- **Finding (Appendix A compliant):**
  - `id: str`, `run_id: str`
  - `layer: Literal["code", "infrastructure"]`
  - `category: str` (e.g., `sqli`, `path_traversal`, `exposed_secret`, `vulnerable_dependency`, `public_port_exposure`, `reverse_proxy_misconfig`, `missing_rate_limit`, `privileged_container`, `firewall_permissive`, `dns_weakness`, `excess_service_privilege`)
  - `rule: str` (Semgrep rule ID, SCA CVE, or infra rule ID)
  - `location: str` (canonical `"path/to/file:line"` or `"host:port/service [/etc/nginx/...]"`)
  - `file: str = ""`, `line: int = 0` (retained for UI backward compatibility)
  - `host: str = ""`, `service: str = ""`, `config_path: str = ""`
  - `evidence: list[EvidenceRef] = []`
  - `state: Literal["observed", "suspected", "confirmed", "fixed_verified", "unresolved"] = "observed"`
  - `severity: Literal["critical", "high", "medium", "low", "info"]`
  - `confidence: Literal["high", "medium", "low"] = "medium"` + `confidence_score: float = 0.7` (scored **independently** of severity!)
  - `message: str`, `impact: str = ""`, `remediation_direction: str = ""`
  - `retry_count: int = 0`
- **CheckResult & TestReport (§5.7):**
  - `status: Literal["passed", "failed", "skipped", "not_performed", "inconclusive"]`
  - Update `compute_verdict(review, tests)` in `orchestrator.py`:
    - `verified = True` **only if** `review.status == "ok"`, `review.verdict == "approved"`, at least one required check is `"passed"`, and **zero** checks are `"failed"`, `"not_performed"`, or `"inconclusive"` (and skipped non-required checks must record explicit `skip_reason`).
- **TargetEnvironment & Scope:**
  - `TargetScope`: booleans for `network_ports`, `reverse_proxy`, `dns_domain`, `rate_limiting`, `containers`, `os_services`, plus `allowed_domains: list[str]`, `allowed_ports: list[int]`, `allowed_config_paths: list[str]`.
  - `TargetPermissionMode`: `Literal["read_only", "controlled_verification", "supervised_remediation"]`.
  - `TargetCreate`, `TargetResponse` (never returns raw secret token after creation).
- **RemediationProposal (Dual-Layer):**
  - Keep `Patch` (`diff`, `changes`, `explanation`, `diff_hash`) and add `infra_proposals: list[InfraRemediationProposal]` where each item contains `{id, finding_ids, target_type: "repo_config" | "host_instruction", file_or_component, summary, diff_or_commands, pre_checks, rollback_procedure, risk_level, status: "proposed" | "applied" | "verified"}`.
  - Add `diff_hash: str` (SHA-256 hex digest of canonical unified diff + serialized `infra_proposals` JSON) to `Patch` and `Run`.
- **ExecutionHistoryEvent:**
  - Structured log entries capturing `{seq, timestamp, node, event_type: "agent_start" | "agent_end" | "command" | "decision" | "transition" | "retry" | "approval", summary, metadata}`.

#### 0.3 Database Migrations & Redis Pub/Sub SSE
1. **Alembic migration `orchestr/migrations/versions/0002_targets_audit.py`:**
   - Create `targets` table (`id`, `user_id`, `name`, `host_label`, `environment_type`, `scope` JSONB, `permission_mode`, `token_hash`, `status`, `capabilities` JSONB, `last_seen_at`, `created_at`).
   - Create `command_logs` table (`id`, `run_id`, `target_id`, `command_id`, `args` JSONB, `status`, `exit_code`, `redacted_output`, `redaction_count`, `duration_ms`, `created_at`).
   - Add `target_id`, `diff_hash`, and `commit_sha` columns/indexes if queried outside `RunRow.data`, plus LangGraph checkpointer schema (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`) via `langgraph-checkpoint-postgres`.
2. **Cross-process SSE (`orchestr/app/services/events.py`):**
   - Currently `RunEventBus` only keeps in-memory `asyncio.Queue`s. When running FastAPI (`uvicorn`) + `arq` worker (`app.worker.WorkerSettings`) in separate processes, worker updates are invisible to SSE subscribers!
   - Upgrade `RunEventBus`:
     - When Redis is attached (`set_redis(redis)` in `main.py` and `worker.py`), `publish(run)` calls `await redis.publish(f"conduit:run:{run.id}", payload)` (after redaction).
     - `subscribe(run_id, initial)` opens a Redis pubsub subscription on `conduit:run:{run_id}` alongside the local fallback queue, guaranteeing live SSE updates in both memory mode and Postgres+Redis queue mode.

#### 0.4 Approval Cryptographic Binding
- Update `Approval` schema in [runs.py](orchestr/app/api/runs.py#L14-L20) to accept optional `commit_sha: str | None = None` and `diff_hash: str | None = None` (required on new `POST /api/runs/{id}/approval` endpoint per Appendix A & B; enforced whenever present on `/api/runs/{id}/approve`).
- In `Orchestrator.publish()`: verify `commit_sha == run.base_sha` and `diff_hash == run.patch.diff_hash`; return `409 Conflict` if patch or base SHA mutated between review and user click.

---

### Phase 1: LangGraph Orchestration Core & Upgraded Application Security Agents

**Objective:** Replace the imperative loop in `orchestrator.py` with a stateful **LangGraph** graph and expand application-side intelligence to include Repo Analysis, Dependency/Secret scanning, and isolated Reviewer checks.

#### 1.1 LangGraph StateGraph (`orchestr/app/graph/`)

```mermaid
flowchart TD
    Start(["Start Run (Clone + Pin SHA)"]) --> Repo["1. Repo Analysis Agent"]
    Repo --> AppScan["2. App Vulnerability Scanner"]
    AppScan --> HasTarget{"Target Registered?"}
    HasTarget -->|"Yes"| Inspect["3. Deployment Inspection Agent"]
    HasTarget -->|"No (Code-Only)"| HasFindings{"Findings > 0?"}
    Inspect --> InfraAnalyze["4. Infrastructure Analysis Agent"]
    InfraAnalyze -->|"need more evidence & steps < max"| Inspect
    InfraAnalyze -->|"sufficient"| HasFindings
    HasFindings -->|"No"| Complete(["Completed (Clean)"])
    HasFindings -->|"Yes"| Coder["5. Remediation / Coder Agent"]
    Coder --> Reviewer["6. Reviewer Agent"]
    Reviewer -->|"rejected"| Rejected(["Rejected"])
    Reviewer -->|"changes_requested & attempts < max"| Coder
    Reviewer -->|"approved"| Tester["7. Testing & Verification Agent"]
    Tester -->|"tests failed & attempts < max"| Coder
    Tester -->|"verified"| Approval(["Awaiting Approval (SHA + DiffHash)"])
    Tester -->|"retries exhausted"| Unverified(["Completed (Unverified)"])
    Approval -->|"User Approved"| Delivery(["GitHub PR / Controlled Infra Delivery"])
```

- **`orchestr/app/graph/state.py`**: Define `ConduitGraphState(TypedDict)` mirroring §6.1:
  - `run_id`, `user_id`, `repo_url`, `ref`, `base_sha`, `workdir`, `target_id`, `target_scope`, `target_capabilities`
  - `repo_context: RepoContext | None`
  - `app_findings: list[Finding]`
  - `inspection_observations: list[InspectionObservation]`
  - `command_history: list[CommandRecord]`
  - `infra_findings: list[Finding]`
  - `findings: list[Finding]` (merged code + infra)
  - `evidence_refs: list[EvidenceRef]`
  - `inspection_requests: list[str]` (specific gaps requested by Infra Analyzer)
  - `inspection_steps: int`, `max_inspection_steps: int`
  - `patch: Patch | None`, `patch_history: list[PatchAttempt]`
  - `review: Review | None`, `tests: TestReport | None`
  - `feedback: str | None`, `attempts: int`, `max_attempts: int`
  - `verified: bool`, `workflow_status: str`, `approval_status: str`, `error: str`
- **`orchestr/app/graph/nodes.py` & `edges.py`**:
  - Each node checks `await store.is_cancelled(run_id)`, updates `Run` state & `ExecutionHistoryEvent` via `store.save()` + `event_bus.publish()`, runs the specialized agent, and returns partial state updates.
  - Conditional routing functions (`route_after_scan`, `route_after_infra_analysis`, `route_after_review`, `route_after_tests`) implement the exact routing table in PDF §6.2.
- **`orchestr/app/graph/builder.py`**:
  - Compiles `StateGraph(ConduitGraphState)` with `MemorySaver` (in-memory mode) or `AsyncPostgresSaver` (when `DATABASE_URL` is configured).
  - Supports graph pause at `awaiting_approval` and resume or direct delivery invocation.
- **Refactor `orchestr/app/services/orchestrator.py`**:
  - Keep `Orchestrator` public API (`create`, `start`, `load`, `list_runs`, `count_active`, `publish`, `reject`, `cancel`, `report`) intact so existing FastAPI routes and `arq` worker stay clean, delegating `_execute` to the compiled LangGraph graph. Keep a `Pipeline` injection interface so unit tests can continue injecting mock agents cleanly during migration.

#### 1.2 Repository Analysis Agent (`orchestr/app/agents/repo_analyzer.py`, §5.1)
- Deterministic + LLM-assisted inspection of cloned `workdir`:
  - **Deterministic inventory** (never executes repo code!):
    - Walk tracked/non-ignored files (`git ls-files` or filtered walk excluding `node_modules`, `.git`, `.venv`).
    - Identify languages & dependency manifests (`package.json`, `package-lock.json`, `requirements.txt`, `pyproject.toml`, `go.mod`, `Cargo.toml`, `pom.xml`).
    - Identify deployment & infra files (`Dockerfile*`, `docker-compose*.yml`, `nginx*.conf`, `Caddyfile`, `*.service`, `.github/workflows/*.yml`, `.env.example`).
    - Extract candidate ports (`EXPOSE`, `listen(...)`, `app.listen`, `port=`), entry points, and framework signatures (Express, FastAPI, Flask, Django, Next.js, Gin, Spring).
  - **Structured LLM synthesis** (optional/guarded when `LLM_API_KEY` is configured, wrapped in `UNTRUSTED` + `redact_text`):
    - Produces `RepoContext` (`stack`, `entry_points`, `api_routes`, `exposed_ports_declared`, `infra_configs`, `test_frameworks`, `summary`).
  - Persists `repo_context` into LangGraph state so all downstream agents operate with architectural awareness.

#### 1.3 Upgraded Application Vulnerability Scanner (`orchestr/app/agents/scanner.py`, §5.2)
Combine multiple deterministic static analyzers into normalized `Finding(layer="code")` objects:
1. **SAST (Semgrep)**: Retain existing `_resolve_semgrep()` and `parse_semgrep()`, upgrading output to `Finding` v2 (`layer="code"`, `category` mapped from Semgrep metadata/CWE, `confidence` mapped from Semgrep confidence metadata, `EvidenceRef` with redacted line snippet).
2. **Dependency / SCA Scanner**:
   - Run `osv-scanner` (if installed) OR language-specific offline/lockfile auditors (`npm audit --json`, `pip-audit --format json` when lockfiles exist, or local advisory/insecure version pattern checks on manifests).
   - Map vulnerable packages to `Finding(layer="code", category="vulnerable_dependency", location="<manifest>:<line>")`.
   - If an SCA tool is absent, explicitly record it as `not_performed` in scan metadata rather than silently ignoring or faking success.
3. **Secret & Config Pattern Scanner**:
   - Run `gitleaks detect --no-git -f json` (if installed) + deterministic built-in secret regex/entropy scanner over repository source & checked-in config files.
   - **Critical rule:** Store only masked/redacted snippets in `Finding.evidence[]` — never store raw discovered secrets in findings or prompts!
4. Deduplicate findings across tools by `(file, line, category)` and enforce `MAX_FINDINGS_PER_RUN`.

#### 1.4 Upgraded Reviewer Agent (`orchestr/app/agents/reviewer.py`, §5.6 & App. B)
Address *"Reviewer agreeing blindly with Coder"* (Appendix B):
1. **Context Isolation:** Reviewer receives ONLY `{findings, evidence_refs, patch.diff, infra_proposals, modified_file_excerpts}`. Never passes `patch.explanation` or Coder's reasoning.
2. **Optional Independent Model Config:** Add `REVIEWER_LLM_MODEL`, `REVIEWER_LLM_API_URL`, `REVIEWER_LLM_API_KEY` in `config.py` (falls back to primary `LLM_*` when unset).
3. **Deterministic Pre/Post-Review Checks (`_deterministic_review_checks`):**
   - Check 1: Patch modifies only files inside `workdir` and does not touch `.git/` or unrelated sensitive files.
   - Check 2: Diff introduces zero unredacted secrets (via `redaction.scan_for_secrets`).
   - Check 3: Modified files pass AST/syntax check (`py_compile`, `node --check`, JSON/YAML parse).
   - Check 4: No new high-risk anti-patterns introduced in added `+` lines (e.g., `eval(`, `shell=True`, `privileged: true`, `0.0.0.0:22`, `ssl_verify off`).
   - If any deterministic check fails, force verdict to `"changes_requested"` with exact failure reasons even if the LLM returned `"approved"`.

---

### Phase 2: Environment Registration & Outbound-Only Deployment Inspection Agent (`agent/`)

**Objective:** Enable safe, dynamic inspection of real VPS/server/Docker environments without opening inbound SSH/root access from the orchestrator.

#### 2.1 Outbound-Only Security Architecture (Appendix B Mitigation)

```mermaid
sequenceDiagram
    participant User as User (UI)
    participant API as CONDUIT Backend (FastAPI)
    participant Broker as AgentBroker + Allowlist Validator
    participant Agent as conduit-agent (Inside Authorised VPS)
    participant Helper as Narrow Privileged Helper (ss / nft only)

    User->>API: POST /api/targets (register VPS + scope + permission_mode)
    API-->>User: target_id + one-time install token + systemd unit snippet
    Note over Agent: Admin installs conduit-agent on target VPS
    Agent->>API: Outbound WSS Connect / HTTPS Poll (Authorization: Bearer target_token)
    API->>Broker: Mark target online + store OS/runtime capabilities
    Note over Broker: LangGraph DeploymentInspection node selects command_id + args
    Broker->>Broker: Validate command_id & args against backend allowlist
    Broker->>Agent: Dispatch CommandRequest {cmd_id, command, args[]}
    Agent->>Agent: Re-validate against IMMUTABLE local allowlist (Reject if unauthorized)
    alt Requires Elevated Rights (ss -tulpn / nft list ruleset)
        Agent->>Helper: sudo /usr/local/bin/conduit-probe-helper ss_tulpn
        Helper-->>Agent: Raw stdout
    else Read-Only (nginx -T / dig / systemctl; Docker through restricted proxy only)
        Agent->>Agent: subprocess.run(args, shell=False, timeout, RLIMIT)
    end
    Agent->>Agent: Local Secret Redaction (scrub keys, passwords, TLS keys)
    Agent->>API: Return redacted stdout + exit_code + redaction_count
```

#### 2.2 Target Registry API & Storage (`orchestr/app/api/targets.py`)
- Endpoints:
  - `POST /api/targets` (and alias `/targets` for Appendix A parity): register target `{name, host_label, environment_type: "vps"|"docker_host"|"staging", scope: TargetScope, permission_mode}`. Generates cryptographically random `conduit_tgt_<token>`, stores only SHA-256 `token_hash` in DB, and returns the raw token + copy-paste install script **once**.
  - `GET /api/targets` (and `/targets`): list user's registered environments with live `online`/`offline` status, `last_seen_at`, and `capabilities`.
  - `GET /api/targets/{id}`, `PATCH /api/targets/{id}` (update scope/permissions), `DELETE /api/targets/{id}` (revoke).
  - `POST /api/targets/{id}/rotate-token`: invalidate old token and issue new one.
- Scope Enforcement: Before dispatching any inspection command, `AgentBroker` verifies both:
  1. The target belongs to `run.user_id`.
  2. The command's inspection area (e.g. `reverse_proxy`, `dns_domain`, `containers`) is enabled in `target.scope`!

#### 2.3 Standalone Target Agent (`agent/conduit_agent/`)
Build as an independent, minimal-dependency Python package (`httpx` / `websockets`, `pydantic`):
- **Immutable Local Allowlist (`agent/conduit_agent/allowlist.py`)** — matching PDF Appendix A + §3.2:

| Command ID | Binary & Base Flags | Allowed Dynamic Args (Regex-Validated) | Privilege Mode | Purpose |
|---|---|---|---|---|
| `os_info` | `uname -a` / `cat /etc/os-release` | None | Unprivileged | OS & kernel fingerprinting |
| `ports_ss` | `ss -tulpn` | None | Narrow helper (`sudo`) | Listening TCP/UDP sockets & owning processes |
| `services_systemd` | `systemctl list-units --type=service --no-pager --plain` | Optional `--state=running\|failed` | Unprivileged | Active/enabled system services |
| `service_status` | `systemctl show` | Service unit name `^[A-Za-z0-9_.@-]{1,64}\.service$` + fixed `-p User,Group,ExecStart,NoNewPrivileges,CapabilityBoundingSet` | Unprivileged | Service privilege & execution context |
| `firewall_nft` | `nft list ruleset` | None | Narrow helper (`sudo`) | Host firewall rules (`nftables`) |
| `firewall_ufw` | `ufw status verbose` | None | Narrow helper (`sudo`) | Host firewall (`ufw` fallback) |
| `nginx_test_dump` | `nginx -T` | None | Unprivileged / `adm` group | Effective Nginx routing, TLS, headers, rate limits |
| `caddy_config` | `caddy adapt --config` | Path validated under `/etc/caddy/` | Unprivileged | Effective Caddy routing & TLS |
| `apache_vhosts` | `apache2ctl -S` | None | Unprivileged | Apache virtual hosts & routing |
| `docker_ps` | Read-only Docker API proxy operation `list_containers` | Fixed boolean `include_stopped` | Restricted proxy credential | Running/stopped containers & published ports |
| `docker_inspect` | Read-only Docker API proxy operation `inspect_container` | 1–10 validated container IDs | Restricted proxy credential | Mounts, privileged mode, capabilities, user, networks |
| `dns_dig` | `dig +noall +answer +authority` | Domain `^[A-Za-z0-9.-]{1,253}$`, record type `^(A\|AAAA\|CNAME\|TXT\|MX\|NS\|CAA\|DNSKEY\|DS)$` | Unprivileged | DNS records & DNSSEC |
| `http_probe` | Python `httpx` GET/HEAD probe | Allowed target localhost/domain + path; strictly bounded 5 req burst for rate-limit verification (only if `controlled_verification` enabled) | Unprivileged | Controlled rate-limit & TLS/header verification |

- **Strict Execution Guards (`agent/conduit_agent/executor.py`):**
  - `shell=False` always; arguments passed strictly as Python `list[str]`.
  - Reject any argument containing shell metacharacters, `..`, newlines, or null bytes.
  - Enforce `timeout` (15s default), `RLIMIT_AS` / `RLIMIT_CPU` (on Linux), and stdout truncation at `MAX_CMD_OUTPUT_BYTES` (e.g., 64 KB).
  - Run `agent/conduit_agent/redactor.py` locally **inside** the target host before serializing response JSON so credentials inside `nginx -T`, `docker inspect` env vars, or systemd unit environments **never leave the VPS**.
- **Narrow Privilege Helper (`agent/deploy/conduit-probe-helper` + `sudoers.d-conduit`):**
  - Dedicated root-owned read-only script accepting ONLY fixed subcommands (`ss_tulpn`, `nft_ruleset`, `ufw_status`) with zero user-supplied arguments, preventing `conduit-agent` user from having general `sudo` or root access.

#### 2.4 Dynamic Deployment Inspection Agent (`orchestr/app/agents/inspector.py`, §5.3 & §6.3)
- Implements the iterative investigation cycle:
  1. **Seed Phase:** Inspect `RepoContext` + `target_capabilities` + `command_history`. Determine initial reconnaissance commands (e.g., `os_info`, `ports_ss`, `services_systemd`, `docker_ps` if Docker present).
  2. **Dynamic Follow-Up Cycle (`while step < max_steps`):**
     - Pass structured `RepoContext`, prior `InspectionObservations`, and any `inspection_requests` from `InfraAnalysisAgent` to LLM, requesting structured JSON: `{action: "run_command" | "conclude", command_id, args, rationale}`.
     - Validate `command_id` & `args` programmatically against `orchestr/app/security/allowlist.py` (reject and re-prompt or stop if LLM outputs an unapproved command).
     - Prevent redundant loops by rejecting exact `(command_id, args)` pairs already present in `command_history`.
     - Dispatch via `AgentBroker.execute(target_id, command_id, args)` and append `CommandRecord` + `EvidenceRef` to state.
     - Parse output into structured `InspectionObservation` buckets: `ports[]`, `services[]`, `proxies[]`, `containers[]`, `firewall_rules[]`, `dns_records[]`, `gaps_and_limitations[]`.
  3. **Exit gracefully** when agent selects `"conclude"`, `max_inspection_steps` (e.g., 12) is reached, or target disconnects (recording exact gap in `gaps_and_limitations`!).

---

### Phase 3: Infrastructure Analysis Agent & Evidence-Gathering Loop

**Objective:** Reason across application context and live infrastructure observations, separating benign configurations from real vulnerabilities and looping back for missing evidence when needed.

#### 3.1 Infrastructure Analysis Agent (`orchestr/app/agents/infra_analyzer.py`, §5.4)
- **Inputs:** `RepoContext`, `app_findings`, `inspection_observations`, `target_scope`, `command_history`.
- **6-Domain Cross-Correlation Checks (§3.2):**
  1. **Network & Ports:** Compare `ss -tulpn` bindings (`0.0.0.0`/`::` vs `127.0.0.1`) against `RepoContext` intended ports and `nft`/`ufw` firewall rules. Flag unintended public internal services (DBs, Redis, admin panels, metrics) as `confirmed`; flag ambiguous custom ports as `suspected` or request follow-up inspection.
  2. **Reverse Proxy:** Analyze `nginx -T` / Caddy / Apache configs for missing TLS/HTTPS redirect, overly broad `proxy_pass` exposing internal paths, missing `X-Forwarded-*` trust boundaries, missing security headers, or exposed upstream error details.
  3. **DNS & Domain:** Check `dig` outputs for dangling CNAMEs, missing SPF/DMARC/CAA, missing DNSSEC where applicable, or DNS pointing to mismatched proxy hosts.
  4. **Rate Limiting & APIs:** Cross-reference API routes in `RepoContext` (especially `/auth`, `/login`, `/api/runs`, expensive endpoints) with proxy `limit_req_zone` / Caddy rate-limit or app middleware (`RateLimiter`). If `controlled_verification` is enabled, can trigger bounded `http_probe` check.
  5. **Containers:** Analyze `docker inspect` JSON deterministically + with LLM: flag `--privileged`, dangerous capabilities (`SYS_ADMIN`, `NET_ADMIN`), host socket mounts (`/var/run/docker.sock`), sensitive host path mounts (`/etc`, `/`), running as `uid=0` (`root`), and `0.0.0.0` published ports bypassing firewall rules (Docker `DOCKER-USER` iptables/nft interaction!).
  6. **OS & Services:** Check `systemctl` unit configs for services running as `root` unnecessarily, missing systemd hardening (`NoNewPrivileges`, `ProtectSystem`), or world-readable sensitive files.
- **Epistemic State & Separate Scoring:**
  - Every item is assigned `state` (`observed` | `suspected` | `confirmed`) and **independent** `severity` and `confidence` (`high` | `medium` | `low`). Pure `observed` configurations are recorded in the Infrastructure Security Report without triggering remediation!
- **Conditional Loop (`need more evidence`):**
  - If an observation looks suspicious but lacks decisive configuration evidence (e.g., saw Nginx listening on `:443` in `ss -tulpn` but haven't inspected `nginx -T`, or saw a Docker container bound to `:6379` without `docker inspect`), emit `needs_more_evidence=True` + `inspection_requests=[...]` and route back to `DeploymentInspectionAgent` (bounded by `max_inspection_loops`, e.g., 3).

---

### Phase 4: Dual-Layer Remediation, Verification & Cryptographically Bound Delivery

**Objective:** Fix both application code and infrastructure/deployment configurations safely, verify every fix independently, and enforce SHA + diff-hash approval before delivery.

#### 4.1 Dual-Layer Remediation / Coder Agent (`orchestr/app/agents/coder.py`, §5.5)
Extend `coder.py` to handle findings with `layer == "code"` AND `layer == "infrastructure"`:
1. **Repo-Tracked Fixes (`target_type="repo_patch"`):**
   - Source code fixes (auth/authz, SQLi, path traversal, input validation, app-level rate limiting).
   - Dependency manifest fixes (pinning/upgrading vulnerable packages in `package.json`/`requirements.txt`).
   - Repository infrastructure config fixes (`Dockerfile` non-root `USER`, dropping `privileged: true` / `docker.sock` mount / binding `127.0.0.1:6379:6379` in `docker-compose.yml`, adding `limit_req` / TLS / internal location blocks in repo-managed `nginx.conf`).
   - Applied in isolated cloned workspace (`git diff` captured + `FileChange` before/after snapshots).
2. **Host-Level Infrastructure Proposals (`target_type="host_instruction"`):**
   - For infrastructure issues living outside the Git repo (host `nftables`/`ufw`, `/etc/nginx/sites-enabled/...`, host `systemd` drop-in overrides), Coder MUST **NOT** execute commands on the target host.
   - Instead, generates structured `InfraRemediationProposal` entries containing:
     - Exact configuration snippet / diff
     - Pre-flight check commands (`nginx -t`, `nft -c -f ...`)
     - Controlled application commands (explicitly labeled `status="proposed"`)
     - **Mandatory rollback commands** (e.g. `nft` restore / backup symlink revert / `systemctl revert`)
     - Impact & risk notes (e.g., warning against dropping active SSH port 22).
3. **Canonical `diff_hash` Computation:**
   - Compute `diff_hash = sha256(canonical_json({"diff": patch.diff, "infra_proposals": ...}))` and attach to `Patch` and `Run`.

#### 4.2 Reviewer Agent Dual-Layer Deterministic Gates (`orchestr/app/agents/reviewer.py`, §5.6)
Add infrastructure-specific deterministic checks alongside code checks:
- For `Dockerfile` / `docker-compose.yml` changes: reject if `privileged: true`, `network_mode: host`, `cap_add: [ALL/SYS_ADMIN]`, or `/var/run/docker.sock` mount is added.
- For firewall (`nft`/`ufw`) proposals: reject if inbound SSH (`22`) or outbound control channel would be severed without an explicit safeguard rule, or if `rollback_procedure` is empty!
- For `nginx` config changes: run `nginx -t` inside an ephemeral Docker `nginx:alpine` container (if available) or static brace/directive linter.
- Verify proposal actually addresses each `confirmed` finding's `evidence[]`, not just Coder's summary.

#### 4.3 Testing & Verification Agent Dual-Layer Verification (`orchestr/app/agents/tester.py`, §5.7)
- **Exact 5-State Check Taxonomy:**
  - `passed`: Check ran and verified the expectation.
  - `failed`: Check ran and failed or regression occurred.
  - `skipped`: Deliberately skipped (e.g. optional integration check disabled by scope; reason recorded).
  - `not_performed`: Could not run due to missing tool, Docker daemon, or target access.
  - `inconclusive`: Ran, but output could not definitively prove/disprove remediation.
  - **Invariant:** Verification is calculated per finding/proposal. A finding is `fixed_verified` only when Reviewer approved and every applicable required check for that finding is `passed`. Optional checks may be `skipped` or `not_performed` with a reason; they do not block unrelated fixes. A required check that is `failed`, `not_performed`, or `inconclusive` prevents that finding from being verified. A run with mixed outcomes must report partial verification rather than a single misleading green status.
- **Verification Suites Run:**
  1. **Code & Repo Rescans:** Patch integrity (`git apply --reverse --check`), language syntax checks, **Semgrep rescan**, **SCA/dependency rescan**, **secret scanner rescan**.
  2. **Sandboxed App Tests:** Docker `--network none` test execution (`pytest`, `npm test`, `go test`, `cargo test`, `mvn test`) — with explicit `not_performed` if Docker is unavailable in production mode (never falsely passing!).
  3. **Repo Infra Validation:** Isolated container config validation (`docker compose -f ... config -q`, `nginx -t -c ...`, `hadolint` if available).
  4. **Controlled Live Service Verification (Optional / Explicit Scope Only):** If `target.permission_mode` allows `controlled_verification` and infra changes were applied or exposed services are targeted, re-run read-only allowlisted probes (`ports_ss`, `nginx_test_dump`, `docker_inspect`, bounded `http_probe` checking for `429 Too Many Requests` / TLS headers) and diff **Before vs After** infrastructure observations!
- Update a finding to `"fixed_verified"` only when its own required verification checks pass; otherwise retain `"unresolved"` or the appropriate non-verified state. Never promote a finding based only on a successful process exit code.

#### 4.4 Approval & Controlled Delivery (`orchestr/app/api/runs.py` & `orchestr/app/services/orchestrator.py`)
- Add `POST /api/runs/{id}/approval` (alongside existing `/api/runs/{id}/approve`) enforcing:
  - `confirm: true`
  - `commit_sha == run.base_sha`
  - `diff_hash == run.patch.diff_hash`
- For `repo_patch`: push strictly to `conduit/*` branch and create GitHub PR (never default/base branch), containing dual-layer remediation summary, reviewer verdict, and verification evidence table.
- For `host_instruction` infra proposals: record explicit per-proposal user authorization in `run.policy["actions"]`, mark as `"applied"` only upon user-confirmed execution or exportable remediation bundle, and transition to `"verified"` only after post-change verification passes.

#### 4.5 4-Part Structured Reports (`orchestr/app/services/reports.py`, §10)
Build `build_reports(run: Run) -> FullReportBundle` exposed via `GET /api/runs/{id}/report` and `GET /api/runs/{id}/report?format=markdown`:
1. **`application_security`**: Repo context, code/dependency/secret findings, locations, redacted evidence, independent severity & confidence, root cause, proposed fixes.
2. **`infrastructure_security`**: Target environment metadata, service & port inventory, network/firewall posture, reverse proxy summary, DNS summary, rate limiting findings, container security posture, `observed`/`suspected`/`confirmed` weaknesses, inspection gaps & limitations.
3. **`remediation`**: Mapping from each original finding → patch/proposal → unified diff & before/after → Reviewer audit verdict & issues → Tester 5-state verification checks → Before/After comparison → final finding status (`fixed_verified` / `unresolved`).
4. **`execution_history`**: Chronological audit trail of agent node runs, allowlisted commands executed, redacted output refs, agent decisions, LangGraph conditional transitions, bounded retries, and SHA+diff-hash approvals.

---

### Phase 5: Frontend Console, Interactive 3D Workflow (`Three.js` + `GSAP`) & Reporting UI (`viewr/`)

**Objective:** Transform `viewr/` into a full dual-layer security workspace implementing §4.1, §9, and §10.

1. **Live 3D LangGraph Workflow View ([PipelineScene.tsx](viewr/src/scenes/PipelineScene.tsx)):**
   - Replace the static 7-box scroll-only graph with a **live state-driven `Three.js` + `@react-three/fiber` scene** rendered inside the active run view (with a toggleable compact/expanded 3D canvas above or alongside `PipelineBoard.tsx`, plus a reduced-motion/no-WebGL 2D SVG fallback via `useCapabilities.ts`).
   - Render all **7 CONDUIT nodes**:
     `Repo Analysis` → `App Scanner` → `Deployment Inspection` ↔ `Infra Analysis` (`need more evidence` curved loop edge) → `Coder` ↔ `Reviewer` (`rejected / changes_requested` edge) → `Tester` (`tests failed` bounded loop edge back to Coder) → `Approval & Delivery`.
   - Use **GSAP** (`gsap.to(...)`) for smooth camera pan/focus toward whichever node is currently executing, pulse emissive intensity on active nodes, highlight active loop edge particles when a retry or evidence-gathering loop triggers, and render crisp HTML node overlays showing current agent status & metric counts.
2. **Target Environment Registration & Scope UI (`viewr/src/components/TargetManagerModal.tsx` & `ScannerHero.tsx`):**
   - Allow users to register a VPS/Server target, pick scope toggles (`Network & Ports`, `Reverse Proxy`, `DNS & Domain`, `Rate Limiting & APIs`, `Containers`, `OS & Services`), select permission mode (`Read-Only Inspection`, `Controlled Verification`, `Supervised Remediation`), copy the one-time `conduit-agent` install command, and see live green/offline agent heartbeat indicators inside `ScannerHero.tsx`.
   - Allow launching a run with: **Repository + Branch** + **Optional Target Environment** (Code-Only vs Full Code+Infrastructure Posture).
3. **Live Inspection Command Stream (`viewr/src/components/InspectionFeed.tsx`):**
   - Displayed inside `PipelineBoard` / `RemediationWorkspace` during and after `inspecting_infra` and `analyzing_infra`: shows each allowlisted command (`ss -tulpn`, `nginx -T`, `docker inspect`, etc.), why the agent requested it, execution duration, redaction badge (`N secrets scrubbed`), and redacted output preview.
4. **Upgraded `RemediationWorkspace.tsx`:**
   - **Findings Tab:** Filter pills for `All` / `Application Code` / `Infrastructure`, epistemic state chips (`observed`, `suspected`, `confirmed`, `fixed_verified`, `unresolved`), separate **Severity** and **Confidence** badges, and an Evidence Slide-Over showing exact code lines or redacted command output excerpts.
   - **Before / After & Infra Proposals Tab:** Keeps existing split Before/After code diff + adds **Infrastructure Proposals** cards (affected component, config diff/commands, pre-checks, rollback steps, status badge `proposed` / `applied` / `verified`).
   - **Verification Tab:** Displays all 5 test result badges (`passed`, `failed`, `skipped`, `not_performed`, `inconclusive`), Before vs After finding reassessment table, and explicitly blocks "Verified" banner if any required check is `not_performed` or `inconclusive`.
   - **Execution History & Reports Tab (`ReportsDrawer.tsx`):** Chronological LangGraph state transitions + command history + downloadable JSON/Markdown exports for all 4 §10 reports.
   - **Approval Panel:** Displays pinned `base_sha` and `diff_hash`, sending both to `POST /api/runs/{id}/approval` (or `/approve`).

---

### Phase 6: Seeded Dual-Layer Evaluation Fixtures & Threat Testing

**Objective:** Validate precision, verification honesty, and security boundaries against Appendix B's evaluation metrics and threat model.

1. **Seeded Dual-Layer Vulnerable Testbed (`fixtures/fullstack_vuln/`) — start building during M3, not only at the end:**
   - Python/Node API containing intentional SQLi, path traversal, missing auth rate limit, vulnerable dependency manifest, and fake secret pattern.
   - Accompanying `Dockerfile` (running as `root`), `docker-compose.yml` (publishing internal DB/Redis ports to `0.0.0.0`, `privileged: true`, `/var/run/docker.sock` mount), and `nginx.conf` (missing HTTPS redirect, unsafe `proxy_pass` exposing `/internal/metrics`, missing `limit_req_zone`).
   - Mocked + containerized local `conduit-agent` harness so full dual-layer runs can execute end-to-end inside `docker-compose` without touching an external VPS!
2. **Evaluation Suite (`evals/run_eval.py`):**
   - Measures the Appendix B metrics and adds benign-case false-positive coverage:
     1. Detection precision & recall on seeded code + infra vulnerabilities
     2. Share of fixes passing verification
     3. Regression rate
     4. **False `"verified"` rate (assertion target: `0.0%`)**
     5. False-positive rate on secure/benign fixtures and unsupported-environment coverage
     6. Average attempts and wall-clock time per finding
3. **Security & Threat Regression Tests (`orchestr/tests/` & `agent/tests/`):**
   - Prompt injection embedded in repository `README.md` and fake `nginx -T` logs attempting to widen command allowlist or exfiltrate files → verify rejected and state schema remains intact.
   - Compromised orchestrator sending `bash -c "rm -rf /"` or `cat /etc/shadow` to `conduit-agent` → verify `conduit-agent` local allowlist rejects with exit/policy error before `subprocess`.
   - Secret leakage test: inject dummy AWS/GitHub/PEM strings in repo code and Nginx config → verify zero raw secret bytes appear in LLM mock payloads, DB rows, or SSE JSON.
   - Approval mutation test: modify `run.patch.diff` after entering `awaiting_approval` while submitting original `diff_hash` → verify HTTP `409 Conflict`.

---

## 4. Dependency & Configuration Changes

### Backend (`orchestr/requirements.txt` & `orchestr/.env.example`)
- **Add to `orchestr/requirements.txt`:**
  - `langgraph>=0.2.50`
  - `langgraph-checkpoint-postgres>=2.0.0`
  - `langchain-core>=0.3.0` (used strictly for graph state/messages compatibility if needed by LangGraph; keep custom `services/llm.py` HTTP client or wrap cleanly)
  - `pyyaml>=6.0` (deterministic parsing of `docker-compose.yml` & YAML configs)
  - `websockets>=12.0` (for FastAPI WSS agent channel, already partly bundled via `uvicorn[standard]`)
- **Optional host security tools (graceful `not_performed` if absent):** `semgrep`, `pip-audit` / `osv-scanner`, `gitleaks`, `hadolint`. Record tool version, invocation, applicability, and reason for non-execution.
- **Add to `orchestr/.env.example`:**
  - `MAX_INSPECTION_STEPS=12`
  - `MAX_INSPECTION_LOOPS=3`
  - `REVIEWER_LLM_KEY=` *(optional independent reviewer key)*
  - `REVIEWER_LLM_MODEL=` *(optional independent reviewer model)*
  - `REVIEWER_LLM_URL=`
  - `AGENT_HEARTBEAT_TTL_SECONDS=60`
  - `ENABLE_CONTROLLED_HTTP_PROBE=false`

### Target Agent (`agent/pyproject.toml`)
- Standalone minimal package: `pydantic>=2.6`, `httpx>=0.27`, `websockets>=12.0`.

### Frontend (`viewr/package.json`)
- **Already installed!** `react`, `react-dom`, `three`, `@react-three/fiber`, `@react-three/drei`, `gsap`, `lucide-react`, `vitest`.
- Optional lightweight syntax/YAML highlight or Markdown export helper only if needed—no heavy UI framework rewrites required.

---

## 5. Recommended Execution Milestones & Verification Gates

| Milestone | Scope | Exit / Verification Gate |
|---|---|---|
| **M1 (Phase 0)** | Redaction + Finding v2 + 5-state CheckResult + `diff_hash` + Redis SSE + Alembic `0002` | Existing 20+ backend tests pass + new tests for redaction, `diff_hash` mismatch `409`, and Redis SSE pub/sub |
| **M2 (Phase 1)** | LangGraph `StateGraph` + `RepoAnalysisAgent` + upgraded `Scanner` + isolated `Reviewer` | Graph executes end-to-end with Postgres/Memory checkpointing; Reviewer overrides LLM if deterministic check fails |
| **M3 (Phase 2 + testbed foundation)** | `targets` API + standalone `conduit-agent` + `AgentBroker` + `DeploymentInspectionAgent` + first seeded testbed slice | Agent connects outbound-only to local backend, executes allowlisted probes, rejects shell injection locally, redacts secrets pre-egress; testbed runs without touching an external VPS |
| **M4 (Phase 3)** | `InfrastructureAnalysisAgent` + `need more evidence` LangGraph loop | Seeded misconfigured proxy/container triggers follow-up inspection loop and classifies `observed` vs `suspected` vs `confirmed` |
| **M5 (Phase 4)** | Dual-layer `Coder`, infra `Reviewer` gates, 5-state `Tester`, SHA+diff-hash PR & proposals, 4 reports | End-to-end dual-layer run resolves code + repo-infra findings, emits rollback-equipped host proposals, produces all 4 §10 reports |
| **M6 (Phase 5 & 6)** | Live 3D Three.js + GSAP workflow UI + Target/Inspection/Report panels + expanded eval suite | `vitest` + `tsc` + `vite build` pass; evals cover vulnerable and benign fixtures and report `0%` false `"verified"` rate on the defined regression suite |


---

## 6. Implementation Order and Definition of Done

The phase numbers above describe architecture boundaries. Execute the work in this practical order to reduce integration risk:

1. **Baseline and compatibility audit:** Run the existing backend/frontend tests, record current API contracts and DB schema, inspect actual dependency versions, and create a baseline branch/tag. Confirm every file/function reference in this plan exists before refactoring it.
2. **Schema and safety foundation:** Add Finding v2, per-check applicability/required fields, redaction tests, approval hash validation, audit events, and backward-compatible migrations. Do not combine a schema migration with a large agent rewrite.
3. **Incremental LangGraph migration:** Wrap the existing four-agent pipeline in graph nodes first. Prove behavioral parity before adding new agents. Keep the existing `Pipeline` injection seam until tests no longer depend on it.
4. **Repo analysis and scanner expansion:** Add repo inventory, then SCA and secret scanning as independently optional tools with explicit `not_performed` statuses.
5. **Local target-agent prototype:** Build and test the command catalog, local allowlist, redaction, timeouts, output caps, and restricted Docker inventory against the seeded testbed before connecting to a real VPS.
6. **Enrollment and broker:** Add target registration, one-time enrollment, revocation, heartbeat, command expiry/replay protection, and audit logging. Verify user/target/scope authorization on every command.
7. **Infrastructure correlation loop:** Add topology-aware infra analysis and bounded follow-up inspection. Test agent disconnects, missing capabilities, inconclusive evidence, and loop exhaustion.
8. **Dual-layer remediation:** Keep repository patches eligible for the existing review/test/approval path. Host-level remediation remains a proposal/export workflow only in the first release.
9. **Reporting and UI:** Build useful text/table reporting and 2D status fallback before investing in the 3D scene. The 3D visualization must reflect actual graph events, not simulate progress.
10. **Hardening and evaluation:** Run threat tests, vulnerable and benign fixtures, migration tests, queue/reconnect tests, and false-verification regression tests before calling the platform production-ready.

### Release 1 scope (recommended)

- Supported: repository analysis, SAST, available SCA/secrets tools, authorized read-only VPS inspection, infrastructure evidence correlation, remediation proposals, reviewed repository patches, deterministic verification, audit reports.
- Not supported initially: automatic host-level remediation, arbitrary shell access, unrestricted Docker access, production load testing, broad network scanning, or claims of cloud firewall/DNS-provider visibility without an integration and evidence.
- `controlled_verification` should be limited to documented low-impact probes against explicitly authorized endpoints. Keep it disabled by default.
- `supervised_remediation` should remain unavailable in the UI/API until a separate threat model, approval design, rollback mechanism, and test suite are implemented. Do not expose a permission mode that the product cannot safely honor.

### Final acceptance checklist

- [ ] Existing code-only workflow still works without a registered target.
- [ ] Infrastructure inspection runs when a target is registered, even if the application scanner reports zero code findings.
- [ ] A target cannot be inspected by another user's run, outside its registered scope, or after revocation.
- [ ] Agent rejects arbitrary shell strings, unknown commands, expired/replayed requests, invalid arguments, and excessive output.
- [ ] Agent has no raw Docker socket access and is not in the Docker group.
- [ ] Target-side redaction occurs before any command output leaves the host.
- [ ] Backend redaction occurs before LLM, DB, SSE, logs, and report boundaries.
- [ ] DNS/IP/redirect protections block SSRF and metadata-service access by default.
- [ ] Disconnected or under-capable agents produce `inconclusive`/`not_performed`, never a clean result.
- [ ] Findings begin as `observed`; promotion to `confirmed` is evidence-rule driven.
- [ ] Verification is per finding/proposal and only required applicable checks determine verified status.
- [ ] Reviewer `changes_requested` retries are bounded; `rejected` is terminal.
- [ ] Approval is invalidated if base SHA or canonical diff/proposal hash changes.
- [ ] Host-level changes are proposals only in Release 1 and include pre-checks, rollback, risk, and explicit scope.
- [ ] UI events and 3D node states are sourced from actual persisted graph events.
- [ ] Evaluation includes vulnerable and benign fixtures and asserts zero false-verified outcomes in the regression suite.
- [ ] All database migrations, backend tests, frontend tests, type checks, and production builds pass.
