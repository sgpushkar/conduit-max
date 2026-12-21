# CONDUIT implementation roadmap

**Proposed work only.** Begin after explicit approval. The [audit](IMPLEMENTATION_AUDIT.md) records the current behavior and blockers. Preserve `orchestr/`, `viewr/`, the Orchestrator facade, injected Pipeline, code-only runs, memory mode, queue mode and manual repository delivery. All paths below are proposed change sets. **B** means `orchestr/app/`, **T** means `orchestr/tests/`, **V** means `viewr/src/`, **M** means `orchestr/migrations/versions/` and **D** means `agent/conduit_agent/`. Braces group filenames. Create missing files and extend existing ones in place.

## Release decisions

| Conflict or open choice | Recommended resolution for approval |
|---|---|
| Earlier [plan](CONDUIT_Updated_Implementation_Plan.md) examples allow optional hashes, global verification and applied host changes | Follow §6 and the user's constraints. Enforce one approval policy, verify each finding independently and keep host proposals export-only. No export or user acknowledgment changes host verification. |
| Existing automatic PR and server credential behavior | Remove credential-driven opt-in immediately. Preserve policy history and revocation. During migration explicitly reject new auto_pr=true requests with a clear explanation, disable the toggle and park existing automation at manual approval. Re-enable only under separately approved artifact-bound authorization. Preserve local, discard, branch and PR actions. |
| Legacy status and report clients | Deploy dual readers first. Preserve old GET projections during a documented transition. Require fresh approval for historical runs after revalidation. Never accept a missing digest on an old mutation route. |
| Command transport and privilege | Start with outbound authenticated HTTPS polling. WSS can use the same envelopes later. Ship an unprivileged service with no privilege escalation. Omit the plan's sudoers path. Use a separate, restricted evidence provider only if approved. Neither raw Docker socket access nor Docker group membership is permitted. |
| Scope | Authenticated owner enrollment and explicit per-run target selection are both mandatory. Only read_only is accepted. Reject controlled_verification and supervised_remediation at the API and agent. Keep probes disabled. No shell text, broad scanning, service changes or host application path. |

## Phase sequence

| Milestone | Completion gate |
|---|---|
| Baseline and M1, 00–06 | Safe repository execution, truthful checks, redacted versioned storage, bound delivery and recoverable events |
| M2, 07–09 | Existing workflow runs in LangGraph before inventory, extra analyzers and deterministic review are enabled |
| M3, 10–12 | Local fixture and agent pass policy checks before enrollment and broker integration |
| M4, 13 | Bounded evidence gathering and six-domain analysis work against the local testbed |
| M5, 14–15 | Repository and host proposals have distinct outcomes, with four reports and an operable 2D console |
| M6, 16–17 | Optional visualization reflects actual events and the release matrix passes |

Each phase lists its immediate prerequisites. Run earlier regression suites with every change and keep new functionality disabled until its gate passes. The order intentionally moves containment and false-verification fixes ahead of graph adoption.

### 00 · Establish a reproducible baseline

**Requires** approval, existing Git, Python environment and Node lockfile. No earlier phase.

**Files** — `README.md`, `orchestr/{requirements.txt,.env.example,pytest.ini}`, B/{main,config}.py, T/test_lifespan.py, `viewr/{package.json,package-lock.json}` as baseline inputs, new CI workflow and contract fixtures under T/contracts/.

**Work and safeguards** — Record approved baseline revision, OpenAPI, sample sanitized legacy runs and test counts. Select and lock a supported Python 3.11+ environment after comparing the current 3.10.6 installation. Retain Node 22 baseline. Correct conditional shutdown cleanup, environment precedence, placeholders and invalid partial queue configuration. Keep secrets out of CI. Separate health, dependency readiness and worker availability.

**Acceptance** — Repeat 41 backend and four UI cases, type check and build from clean environments. Add full memory and mocked queue lifespan tests, invalid-key startup, ambient-variable precedence and explicit memory selection. Both lifespans exit cleanly.

### 01 · Bind repository access to the requesting identity

**Requires** 00, existing FastAPI, GitHub client, session and Redis support.

**Files** — B/api/{auth,repos,runs}.py, B/security/{sessions,validation,ratelimit}.py, B/services/{github,orchestrator}.py, V/{App.tsx,lib/api.ts}, V/components/{TokenModal,ScannerHero,RemediationWorkspace}.tsx, T/test_identity.py, V/__tests__/identity.test.tsx.

**Work and safeguards** — Restrict guests to verified public repositories, isolate demo identities and avoid GitHub calls for demo. Remove implicit server credential use across admission, worker execution and publication. Validate and canonicalize branch lookups, bind PAT identity to authorized operations, limit OAuth scopes where feasible and fail closed on permission errors. Replace global disk listing with owner-scoped metadata. Make Redis revocation authoritative, consume OAuth state once, rotate session IDs, expire token references and rate-limit login, discovery and guest creation. Make concurrency admission atomic. Clear account-specific UI state, credentials and streams on identity changes. Apply the auto-PR migration above. Restrict CSRF retries to identified safe cases.

**Acceptance** — Two users, two guests and two demo sessions cannot see each other's runs or workspaces. Private access with a guest and configured server PAT fails. Invalid lookup inputs never reach Git. Cross-process logout, reused OAuth state, concurrent quotas and disabled automation have API and UI tests. Public, PAT, OAuth and fixture flows remain usable.

### 02 · Contain repository execution and workspace changes

**Requires** 00–01, Git, isolated runner infrastructure and pinned offline tool images.

**Files** — B/services/{proc,orchestrator,workspace,sandbox}.py, B/agents/{coder,scanner,tester}.py, B/security/validation.py, B/config.py, `orchestr/.env.example`, T/test_sandbox.py, T/test_workspace.py.

**Work and safeguards** — Eliminate host fallback for repository tests and installs. Isolate syntax and analysis tools from repository-controlled imports and the service environment. Use fixed argv, minimal environments, time, process, disk and streaming byte limits, and reliable child/container cleanup. Use immutable sources and disposable writable test copies without Git metadata, credentials or daemon mounts. Keep network none, non-root, no-new-privileges and dropped capabilities. Use trusted offline dependencies or report missing prerequisites. Retire unsafe networked preparation. Use full run IDs, workspace leases, quota-aware cleanup, exact path validation, safe temporary files outside the tree and checked Git return codes. Include new files in review. Preserve successful batches only after verified restoration.

**Acceptance** — Synthetic tests deny links, metadata changes, ambiguous paths and unreviewed files. Missing Docker never invokes host tests. Runner output and timeouts stay bounded, teardown removes volumes and processes, and test writes cannot change the source artifact. Exercise all five runner families and unsupported/multi-root layouts. Pruning skips leased workspaces.

### 03 · Correct the existing verification and retry logic

**Requires** 02, existing Semgrep adapter, Pydantic and injected Pipeline.

**Files** — B/agents/{scanner,tester,coder}.py, B/models/schemas.py, B/services/orchestrator.py, T/{test_conduit,test_improvements,test_verdict}.py.

**Work and safeguards** — Fail closed on empty patches, bad reverse checks, missing tools, invalid scanner documents, partial coverage and failed restores. Record actual exits and distinguish an unsupported suite from a failed one. Require all expected checks on the same candidate before setting the old boolean. Validate positive bounded budgets, use the saved run limit, permit bounded patch regeneration, stop repeated unchanged attempts and record each failure. Preserve rescan feedback, changes_requested retries and terminal rejection. Do not claim tests passed in feedback without results.

**Acceptance** — Cover every A1–A3 and A10 case, missing rescan, zero executed tests, malformed or partial output, changed rule sets, exhausted budgets, recovery after failed generation and rejection with no retry. A complete zero-finding scan still terminates without a patch in code-only mode.

### 04 · Establish redaction and versioned evidence contracts

**Requires** 03, Pydantic 2, SQLAlchemy, Alembic and approved protected artifact storage.

**Files** — B/security/redaction.py, B/models/schemas.py, B/services/{llm,events,store,artifacts,orchestrator}.py, B/db/{models,store}.py, B/api/runs.py, M/0002_targets_audit.py, V/lib/api.ts, T/{test_redaction,test_migrations}.py.

**Work and safeguards** — Define schema_version, RepoContext, typed agent outputs, EvidenceRef, observations, findings, proposals, check applicability, required flags, reasons, attempt IDs and ordered audit events. Preserve file/line and source provenance. Redact nested fields, keys, headers, cookies, URIs, PEM, credentials and sensitive configuration before prompts, responses, memory snapshots, SQL, logs, streams, errors, exports and PR bodies. Prefer field minimization, line-preserving masks and safe errors. Keep exact approved patch bytes in separate encrypted owner-scoped storage with expiry. Never apply a masked display diff or silently edit secret placeholders.

**Migration** — Keep 0001 intact. Add nullable run version, revision, target_id, digest and base SHA fields as needed, plus owner-linked targets, command_logs, approval_audit and run_events with foreign keys, unique run/sequence and request IDs, timestamps and lookup indexes. Keep output commit_sha distinct. Add dual readers for scanning, string evidence and unavailable → not_performed with reason. Preserve unknown historical provenance and never invent verification. Backfill sanitized batches after reader rollout. Quarantine invalid records without hiding an entire history page.

**Acceptance** — Fresh and populated PostgreSQL upgrades, backup restore, downgrade rehearsal and memory/SQL round trips pass. Old clients can read legacy projections. Synthetic secret canaries never reach mocks, SQL snapshots, errors, SSE or reports. Exact artifact integrity survives masking. Unknown historical status cannot authorize publishing.

### 05 · Bind approval and publication to the reviewed artifact

**Requires** 01–04, existing GitHub integration, standard SHA-256, canonical serialization and transactional storage.

**Files** — B/security/crypto.py, B/api/runs.py, B/services/{orchestrator,artifacts,github,store}.py, B/db/store.py, B/models/schemas.py, V/lib/api.ts, V/components/RemediationWorkspace.tsx, T/test_approval.py.

**Work and safeguards** — Freeze a versioned canonical UTF-8 payload of exact diff and ordered proposal content. Exclude mutable status fields. Store its digest, candidate tree, owner, repo, ref, base SHA, check evidence and attempt together. Display the base and digest. Both POST /api/runs/{id}/approval and /approve require confirm, commit_sha meaning reviewed base, and diff_hash for acceptance actions. Keep rejection separate. Recompute from protected bytes and compare with review, tests, request and fresh remote base. Atomically claim actor, action and destination once. Recheck cancellation, authorization and policy immediately before side effects. Rebuild on the pinned base, check the full tree, and revalidate if evidence expires. Never push the working directory. Restrict branches to fresh conduit/* refs. Record push and PR separately for safe reconciliation.

**Acceptance** — Missing binding fails validation. Mutated patch, proposal, base or stale attempt yields 409 on either route with zero writes. Competing approvals produce one delivery. Simulated PR failure after push resumes without a second push. Local, discard, branch-only, PR, demo restrictions and default/base refusal pass. Historical attempts cannot be approved as current.

### 06 · Make queue execution and SSE recoverable

**Requires** 04–05, Redis, arq, PostgreSQL and memory equivalents.

**Files** — B/{main,worker}.py, B/api/runs.py, B/services/{events,store,orchestrator}.py, B/db/{models,store}.py, M/0003_job_claims.py, V/{App.tsx,lib/api.ts}, V/components/PipelineBoard.tsx, T/test_queue_events.py.

**Work and safeguards** — Persist dispatch intent with the run, use a unique job key, atomic claim, version checks, lease expiry and reconciliation. Store cancellation and revocation independently of stale snapshots. Emit ordered redacted events with committed state. Notify via Redis Pub/Sub and retain local fan-out. Subscribe before catch-up, deduplicate sequence IDs, support Last-Event-ID, recover missing events from storage and refresh after silence. Preserve existing run events for old clients. Revalidate stream access and terminate on logout. Indicate cancellation pending until authoritative confirmation.

**Acceptance** — Use separate API and worker processes with PostgreSQL, PgBouncer and Redis. Test broker outage, lost enqueue, concurrent claims, restart, stale save, cancel during work and at approval, revocation, dropped events, reconnect, heartbeat-only streams and account change. Final UI state agrees with storage in both modes. No duplicate external action.

### 07 · Move the four existing agents into bounded LangGraph

**Requires** 03–06. Resolve and lock compatible LangGraph, langgraph-checkpoint-postgres and its async PostgreSQL driver. Add langchain-core directly only if imported.

**Files** — `orchestr/requirements.txt`, B/graph/{state,nodes,edges,builder,checkpoints}.py, B/{config,main,worker}.py, B/services/orchestrator.py, B/models/schemas.py, T/test_graph_parity.py.

**Work and safeguards** — Wrap Pipeline operations in a compiled StateGraph. Keep public facade methods and mocks. Use typed state, validated node updates, deduplicating reducers, versioned run threads, evidence references, counters, deadlines and recursion limits. Map clone → scan → patch → review → test → approval interrupt → controlled delivery. Preserve clean exits, failed and cancelled states, terminal rejection, approved-only tests and bounded retries. Check cancellation at node entry, exit and side effects. Checkpoint redacted references only. Use a memory saver locally and separately provision saver-managed tables over a verified direct PostgreSQL connection with restricted runtime permissions. Reconstruct workspaces from pinned artifacts on resume.

**Acceptance** — Compare deterministic traces with the corrected pipeline for every terminal and retry path. Restart across node boundaries and approval, including worker changes, with no repeated pushes or leaked credentials. Verify saver setup, permissions, thread isolation and checkpoint version refusal. Cut over only after parity, draining older jobs on their original executor.

### 08 · Add repository context and expanded scanning

**Requires** 07, isolated Semgrep, optional offline OSV or ecosystem advisory tool, Gitleaks and safe YAML parsing.

**Files** — B/agents/{repo_analyzer,scanner}.py, B/graph/{state,nodes,edges,builder}.py, B/models/schemas.py, B/config.py, `orchestr/{requirements.txt,.env.example}`, T/test_repo_analysis.py.

**Work and safeguards** — Insert analyzing_repo then scanning_app. Inventory tracked manifests, languages, routes, frameworks, entry points, test roots, deployment files and declared ports without loading project code. Optional LLM summaries get masked data only. Add separate SAST, dependency, secret and config adapters with tool versions, rule/advisory identity, coverage and absence reasons. Normalize and deduplicate by location, category and stable rule/package identity. Preserve provenance and note truncation when applying limits. No package installs or unsolicited source uploads.

**Acceptance** — Mixed-language, monorepo, benign, unsupported, missing-tool, stale-advisory and fake-secret fixtures produce expected context and coverage. Skipped domains never appear clean. Missing optional tools leave existing Semgrep analysis usable.

### 09 · Enforce independent review and per-finding verdicts

**Requires** 04, 07–08, isolated syntax validators, existing LLM client and optional separate reviewer credentials.

**Files** — B/agents/{reviewer,tester,coder}.py, B/services/{llm,verification,orchestrator}.py, B/graph/edges.py, B/config.py, `orchestr/.env.example`, T/test_evidence_matrix.py.

**Work and safeguards** — Standardize REVIEWER_LLM_MODEL, REVIEWER_LLM_API_URL and REVIEWER_LLM_API_KEY. Pass masked findings, evidence, proposal, diff and excerpts only. Require schema-valid review and deterministic path, secret, syntax, risky-change and evidence-coverage gates. Prefer terminal rejection over retry. Define a nonempty required check set before execution for each actionable finding. Include integrity, relevant rescans, regression or behavioral proof and applicable suite/config checks. Use passed, failed, skipped, not_performed and inconclusive. Record optional omissions and reasons. Require independent approval and all applicable required passes on the same digest. Report partial outcomes separately and block delivery of mixed unverified artifacts.

**Acceptance** — Table-driven tests cover empty, absent, stale, unrelated, optional and mixed checks. A scanner disappearance or process exit alone never verifies a fix. Deterministic failures override model approval. Coder rationale is absent from reviewer inputs. Required omissions block only affected findings.

### 10 · Build the local read-only agent and testbed

**Requires** 04 and 08, Linux test environment, standalone Pydantic and HTTPX package. No live target.

**Files** — `agent/{pyproject.toml,README.md,deploy/conduit-agent.service,tests/test_agent_security.py}`, D/{config,allowlist,executor,redactor,main}.py, B/security/allowlist.py, `fixtures/fullstack_vuln/`, `fixtures/benign/`.

**Work and safeguards** — Define versioned operation IDs with frozen local policy and backend parity tests. Start with OS, interface, listener and service metadata. Add only reviewed read-only configuration parsers, approved DNS records and constrained inventory projections. Validate typed arguments, exact units, allowed paths without links, domains and ports. Use fixed executables and argument arrays, no shell, minimal environment, no privilege escalation, 15 s deadline, resource limits and 64 KiB combined output cap. Fail closed on truncation. Select safe fields and redact on target before serialization. No raw environment, private keys or unrestricted dumps. Restrict container inventory to an independently filtered read-only provider or mark unavailable. Keep unsafe Compose examples inert as parser data. Use safe mock services for execution.

**Acceptance** — Test unknown operations, hostile text, malformed inputs, path escapes, policy mismatch, timeouts, excessive output, missing privileges and secret canaries before any networking. Verify the service identity has no Docker group, raw socket, broad sudo, privileged mounts or write operations. Run seeded and benign local cases without external hosts.

### 11 · Enroll and revoke explicitly authorized targets

**Requires** 01, 04, 10, TLS and secure credential provisioning.

**Files** — B/api/{targets,agent_ws}.py, B/{main,config}.py, B/security/{crypto,validation}.py, B/db/store.py, B/services/store.py, D/{config,main}.py, T/test_targets.py.

**Work and safeguards** — Add owner-scoped POST/GET /api/targets, detail, PATCH scope, DELETE revoke and POST /{id}/rotate-token beneath that collection. Add only needed CORS methods. Challenge the installation using an expiring, single-use enrollment secret delivered once over TLS and excluded from CLI arguments, logs and history. Store only token hashes. Bind a distinct rotating credential to the verified installation. Record user authorization, target identity, scope version, expiry, capabilities and heartbeat TTL (initially 60 s). Require explicit owner confirmation before dispatch. Disable target use for guests and demos. Default all domains closed.

**Acceptance** — Foreign users cannot list, change or use a target. Unverified installs, replay, expired secrets, scope expansion without consent, revoked credentials and unsupported modes fail. Rotation invalidates old credentials and stale heartbeats mark offline. Inspect audit entries for secret leakage.

### 12 · Connect the broker and inspection node

**Requires** 06–07, 10–11, outbound TLS polling and durable operation claims.

**Files** — B/services/agent_broker.py, B/api/{agent_ws,runs}.py, B/agents/inspector.py, B/graph/{nodes,edges,state,builder}.py, B/security/{allowlist,validation}.py, D/{main,allowlist}.py, T/test_broker.py.

**Work and safeguards** — Extend RunCreate with optional target_id. Unselected targets remain untouched. Bind operation ID, normalized arguments, run, owner, target, scope revision, nonce, expiry and budget. Verify current consent and capability at dispatch, local execution and result acceptance. Reject duplicate, expired and foreign messages. Use bounded leases, immediate revocation checks and no offline backlog execution. Constrain egress to the configured control plane and authorized DNS policy. Block arbitrary URLs, redirects, metadata and unapproved addresses including after DNS changes. Persist masked results and limitations. No model can change policy or send executable text.

**Acceptance** — A local outbound agent completes approved inventory with zero app findings. A code-only run emits no operations. Invalid, replayed, cancelled, expired or revoked work cannot run. Disconnect and insufficient permissions yield explicit gaps. Repeat across worker restart and verify one command record per request.

### 13 · Correlate evidence across six domains

**Requires** 08, 12 and seeded observation fixtures. No new model authority.

**Files** — B/agents/{inspector,infra_analyzer}.py, B/graph/{state,edges,nodes,builder}.py, B/models/schemas.py, B/config.py, `orchestr/.env.example`, T/test_infra_evidence.py.

**Work and safeguards** — Add inspecting_infra ↔ analyzing_infra. Compare interfaces, binds, process ownership and firewall evidence with declared intent. Correlate proxy routing and TLS, authorized DNS answers, route-level rate policy, filtered container privileges and OS/service permissions. Track observation source, timestamp, asset, coverage and limitations. Start observed, promote through evidence rules to suspected or confirmed, and score severity separately from confidence. Request specific missing evidence only within scope. Count every selection including invalid attempts. Deduplicate operations, stop on no progress, timeout or disconnect, and cap at 12 steps and three follow-up loops by default. Do not infer cloud firewall state, public reachability or missing protections from incomplete visibility.

**Acceptance** — Matching benign and risky fixtures demonstrate all six domains, one useful follow-up, repeated-request suppression and budget exhaustion. A listener alone remains an observation. Unsupported providers and missing data remain visible. Observation-only runs bypass remediation. No live endpoint probing.

### 14 · Separate repository fixes from host proposals

**Requires** 05, 09, 13, safe YAML parser and isolated validators such as Compose, Nginx and optional Hadolint.

**Files** — B/agents/{coder,reviewer,tester}.py, B/services/{verification,artifacts,orchestrator}.py, B/models/schemas.py, B/graph/edges.py, T/test_dual_remediation.py.

**Work and safeguards** — Map confirmed evidence to minimal code, dependency and tracked configuration changes. Validate manifest consistency, denied privilege changes, risky mounts, routing and syntax inside isolated tools. Repeat applicable scans and regression checks. For host-only issues generate scoped, inert proposals with evidence, assumptions, proposed configuration, prerequisites, prechecks, impact, safeguards, recovery steps and manual verification procedure. Reject missing rollback or loss of administration/control connectivity. Keep status proposed. Include immutable proposals in the digest, separate export acknowledgment from repository write consent and never send a proposal to the executor.

**Acceptance** — Repository-only, host-only and mixed runs link every proposal to evidence. Unsafe changes fail review. Missing tools remain explicit. Host-only results create no Git commit or approval-to-execute action. A verified repository configuration never marks a running host fixed. Mutating either layer invalidates approval.

### 15 · Deliver the four reports and accessible console

**Requires** 06, 09, 11–14, existing React, TypeScript and Testing Library.

**Files** — B/services/reports.py, B/api/runs.py, B/models/schemas.py, V/{App.tsx,lib/api.ts,styles/index.css}, V/components/{Navbar,ScannerHero,TargetManagerModal,InspectionFeed,PipelineBoard,RemediationWorkspace,RunHistoryPanel,ReportsDrawer}.tsx, T/test_reports.py, V/__tests__/reports.test.tsx.

**Work and safeguards** — Add versioned application_security, infrastructure_security, remediation and execution_history exports via /api/runs/{id}/report with explicit version and JSON/Markdown negotiation. Keep the legacy default during migration. Include coverage, limitations, evidence, confidence, root cause, before/after, proposal mapping, check reasons, decisions and delivery records. Escape untrusted text and authorize all exports. Present read-only enrollment, scope, heartbeat, rotation and revocation. Require deliberate optional target selection. Show operation purpose, duration, masked preview and gaps. Extend existing tabs, matching copy/download to the selected attempt. Render actual outcomes, pending cancellation, five statuses, partial verification, pinned SHA and digest. Keep historical attempts read-only.

**Acceptance** — Contract tests compare exports, SSE, persisted evidence and UI. Verify redaction, tenant isolation, keyboard access, reduced motion, account switching, stale approval, reconnect, rejected vs cancelled, code-only and mixed runs. All workflows remain usable without WebGL.

### 16 · Mount optional live visualization

**Requires** 15 and the existing locked Three.js, Fiber, Drei and GSAP stack.

**Files** — V/{App.tsx,scenes/PipelineScene.tsx,animations/scrollProgress.ts,hooks/useCapabilities.ts,components/PipelineBoard.tsx}, V/__tests__/scene.test.tsx.

**Work and safeguards** — Lazy-load a compact/expanded view driven by the same persisted event reducer as the 2D board. Show seven agent nodes, approval and delivery as controls, actual retries and evidence loops. GSAP may animate focus only after state changes. Remove scroll-driven progress from operational views. Keep masked labels, accessible 2D fallback, reduced motion and resource disposal.

**Acceptance** — Replay recorded traces for clean, missing evidence, retry, rejection, cancellation and approval paths. Displayed state matches the event sequence after reconnect. No simulated progress, sensitive overlays or duplicate canvases. Measure bundle cost and test no-WebGL and context loss.

### 17 · Gate release and document rollback

**Requires** 00–16, disposable PostgreSQL 16, PgBouncer, Redis 7, isolated Docker runner, local agent harness and labeled fixtures.

**Files** — `evals/{run_eval.py,README.md}`, `fixtures/{fullstack_vuln,benign}/`, T/, `agent/tests/`, V/__tests__/, `docker-compose.yml` or a separate test-only override, CI workflow, `README.md` and `docs/CONDUIT_Documentation/`.

**Work and safeguards** — Test both runtime modes, migration from 0001, direct saver connectivity, broker restart, duplicate delivery, redaction, authorization, prompt-injection resistance and lost connectivity. Keep dangerous fixture settings as data only. Report labeled denominators, precision, recall, benign false positives, unsupported coverage, verified share, regressions, attempts and time per finding. Review false verification against independent expected outcomes. Record pinned artifacts and evidence for each release. Update API, operations and recovery documentation.

**Acceptance** — Require nonempty vulnerable, benign and negative-verification sets with **zero false-verified outcomes** on the defined suite. Publish other metrics against agreed thresholds. All migration, backend, agent, Vitest, type and production build checks pass. Exercise rollback by stopping dispatch, revoking pilot credentials, draining compatible workers, restoring prior readers and replaying safe state from backup. Never downgrade through unreadable active checkpoints or erase audit evidence. A real read-only pilot requires separate explicit target authorization and a documented expiry.

## Stop conditions

Hold the affected rollout if any check loses provenance, a required check is unavailable, authority cannot be established, policy versions diverge or a migration cannot be restored. Continue safe code-only operation where independent of the failed capability. Host deployment, controlled HTTP verification, production load tests and expanded privileges remain outside this release.
