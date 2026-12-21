# Pushkar · Integration guide

## Reuse before integration

Keep `orchestr/app/services/orchestrator.py` as the sole Orchestrator facade. Wrap its injected Pipeline calls at `_execute`. Reuse `orchestr/app/models/schemas.py` for Run and transitions, `orchestr/app/services/store.py` and `orchestr/app/db/store.py` for persistence, `orchestr/app/services/events.py` for telemetry and `orchestr/app/worker.py::execute_run` for dispatch. Local modules may define graph nodes, policy checks and adapters for gaps. Do not fork the API, agent implementations, stores or worker. Compare legacy and graph traces using `orchestr/tests/test_conduit.py`, `test_store.py` and `test_v2.py` before cutover.

Follow the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy). Document exact destinations and symbols at the revision being integrated. Pushkar coordinates the wiring after independent tests and review. Keep test doubles out of production.

## Independent setup and execution

P01 uses the existing backend Python environment without modifying it. Tested with Python 3.10.6, Pydantic 2.14.1 and pytest 9.1.1. For a fresh checkout, create a disposable environment inside pushkar/ and install the dependencies listed in ../orchestr/requirements.txt there. Substitute that interpreter below. Python 3.11+ compatibility and LangGraph dependencies remain future gates.

From pushkar/ in PowerShell with the existing backend environment, run the following.

```powershell
$python = '..\orchestr\.venv\Scripts\python.exe'
& $python -B -m pytest -q tests -p no:cacheprovider --tb=short
foreach ($case in 'C1','C2','C3','C4') {
    & $python -B -m coordination.demo --scenario $case
}
```

The demo reads the four local JSON fixtures and reports their evidence gaps. These are bounded projections of contract 1.0.0, with synthetic IDs and no dispatch authority. The legacy tests inject configuration and Pipeline doubles before exercising the existing facade with temporary workspaces. No project .env, live tools or credentials are needed. Two characterization cases deliberately document the current false-positive verdict. Replace those expectations with regression assertions at coordinated integration once the underlying defects are fixed.

## P02 independent admission and workspace checks

From pushkar/ run `..\orchestr\.venv\Scripts\python.exe -B -m pytest -q tests/test_p02.py -p no:cacheprovider --tb=short`. The tests use pytest-asyncio, a fake authority lookup, a fixed UTC clock and a recording runner. No Docker daemon, login or service configuration is required.

* Adapt the validated RunCreate and pinned Run at the Orchestrator boundary to RunScope. Construct Authority only from a trusted, caller-bound lookup. Its subject ID is a public opaque identifier, never the cookie. Allocate a unique subject per demo or guest login. Keep the existing GitHub user ID for authenticated users. Bind public access to verified visibility and actor access to the same user's confirmed permission. Use the backend DEMO_URL for fixture-only sessions. No target or publication rights are conveyed.
* Share one Admission instance across local tasks. Use full run IDs for leases. Wrap cleanup of an already validated candidate in eviction. Protect active work until cancellation teardown finishes. The lock is local to one process. Production queue mode needs atomic claims and quota checks shared across processes, plus authoritative session and cancellation reads.
* Supply Snapshot from trusted, bounded Git blob reads. Check actual file types, sizes and revision before materializing content. Only regular blob modes are accepted. The local guard rejects path aliases, unsafe names and over-budget inputs. It never opens files or creates mounts. The adapter must also handle secret filtering before export and verify the backing artifact.
* Inject a trusted Runner that reports actual isolation capabilities, enforces Budget limits while executing a fixed suite and cleans up on cancellation. The model enforces deadlines and input limits. Real CPU, memory, PID and output enforcement require the future runner. Map missing isolation to not_performed and never retry on the host. Discard late results. Raw exit codes alone cannot verify a fix.

## P03 independent verification and retry decisions

From pushkar/ run `..\orchestr\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short tests/test_p03.py`. No additional dependencies are needed.

1. Build one immutable Requirements per repository finding and attempt from the trusted pinned base, reviewed candidate, expected file count, rule identity and applicable suite IDs. Reserve integrity and rescan. Use at least one behavioral suite. Keep the expected coverage independent of the scanner output.
2. Feed evaluate the P01 Candidate and Results from the same attempt. The integrity execution records the actual reverse-check exit before legacy normalization. The rescan exit records the scanner process outcome. A successful process with remaining findings still fails the rescan check. Preserve exact candidate tree identifiers, suite counts, evidence times and IDs. Never infer missing facts from the legacy verified flag.
3. Start History with the saved positive attempt limit for that finding. Record generation_failed or assessed once per attempt. A restore route requires comparing the independently pinned checkpoint tree with the restored tree via restored before another patch. Use remaining IDs only after a complete residual-only rescan failure. A suite retry currently requires an executed suite with an explicit failed check and exit 1. Other failure codes stop conservatively pending runner-specific mapping.
4. The local awaiting_approval route is a single-finding simulation. Production must aggregate all required findings, recheck cancellation and authority, and require separate artifact-bound approval. No fixture can publish. The gate trusts the upstream adapter for tree measurement, versioned review, identity and timestamps.

`fixtures/p03_rescans.json` contains synthetic normalized cases matching Yash’s Y03 task description. Repeat with actual Y03 outputs before integration. No scanner parser is duplicated here.

## P04 independent projection checks

From pushkar/ run `..\orchestr\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short tests/test_p04.py`. The suite uses the existing backend Run model and cryptography package with ephemeral test keys. No database, service credentials or network are needed.

* Build Scope from the authenticated row owner and trusted run ID after authorization. Never derive caller authority from the request payload. The scope tag prevents accidental cross-run reuse. It is neither an authorization token nor a signature.
* Use project_candidate for an already scoped P01 Candidate. The projection covers a single finding during testing. Keep P03 evaluation and approval decisions separate. read_history accepts authorized (Scope, JSON object) pairs plus the backend Run.model_validate callback. It returns either a strict display Snapshot or a Quarantined marker per row. The caller must isolate invalid rows in protected storage.
* Use project with storage, sse, log or prompt as the explicit destination. Storage receives a minimized display record. SSE excludes the private artifact reference. Logs retain only scope tag, revision and state. The mock prompt receives structured check and finding metadata. Raw source, excerpts, history notes, diagnostics and arbitrary nested keys are withheld. mask_excerpt is a separate line-preserving helper for preapproved snippets. Pattern matching cannot guarantee removal of arbitrary secrets.
* Inject dedicated authenticated encryption and decryption callbacks into seal_patch and open_patch. Follow the existing text interface of orchestr/app/security/crypto.py with a separate artifact key. The encrypted payload must go to a protected artifact service separately from the serializable reference. Verify authorization again before opening. Exact bytes remain independent of display masking. P05 must bind the reviewed proposal bundle and delivery action separately.
* See the [migration proposal](0002_PROPOSAL.md) before adapting PgStore, MemoryStore, both SSE paths, report output and provider requests. Do not replace the current executable Run document with this display projection. The production paths still need coordinated changes and real canary checks.

## P05 manual delivery checks

Run `..\orchestr\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/test_p05.py` from pushkar/. A temporary local Git index exercises pinned reconstruction. All provider effects are simulated.

After session and CSRF checks, adapt both approval spellings to Delivery.approve. Validate the body with the strict local Approval projection. Resolve Reviewed, Proof and SealedPatch from owner-scoped server storage only. The reviewed attempt is mandatory in this adapter. Coordinate its transport with the API and UI owners before integration. Map missing fields to 422, denied authority to 403 and Conflict to 409. The immutable proposal order and exact patch bytes determine the digest. Discard cannot publish. No host actions exist.

Use one shared Delivery instance for local simulation. The production port must rebuild the candidate in isolation, push only that verified immutable tree to a fresh branch, verify the existing branch head before a PR and reconcile ambiguous remote outcomes by run, attempt and destination. Persist intent and receipts transactionally before multi-process use. The in-process journal survives a failed PR call only within one instance. No production GitHub endpoint has been changed.

## P06 durable job and event checks

Run `..\orchestr\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/test_p06.py` from pushkar/. This uses SQLite, the installed Redis client exception types, a fake broker and simulated queue submissions.

* In orchestr/app/db/{models,store}.py and services/store.py implement the [0003 proposal](0003_PROPOSAL.md) operations for PostgreSQL and memory. In services/orchestrator.py persist intent inside start. Schedule dispatch_due from main.py with a bounded arq submit adapter. In worker.py resolve scope from trusted storage before claim, heartbeat during work and reconcile expired claims. Check policy and target authority before every effect. Graph transition validation belongs to P07.
* In services/events.py notify only after commit. Use a shared EventBus per loop with an injected async Redis client for multiple processes. Broker failures leave polling active. In api/runs.py revalidate session and ownership on every authorization callback and close the iterator on disconnect. Reject malformed Last-Event-ID and handle history gaps with authorized snapshot refresh. Keep legacy run snapshots available separately from the proposed run_event stream.
* Coordinate viewr/src/lib/api.ts, App.tsx and components/PipelineBoard.tsx to resume per run, refresh on silence, close on logout and display pending cancellation until confirmed. Test live multi-worker reconnects and old clients before switching traffic.

## P07 bounded graph

From pushkar/ create an ignored environment with `py -3.10 -m venv .venv`. Install the local test subset with `.venv\Scripts\python.exe -m pip install langgraph==1.2.25 langgraph-checkpoint==4.3.2 fastapi==0.115.14 arq==0.28.0 asyncpg==0.32.0 sqlalchemy==2.0.59 pydantic==2.14.4 cryptography httpx pytest==9.2.0 pytest-asyncio==1.5.0`. Run `.venv\Scripts\python.exe -B -m pytest -q -o asyncio_default_fixture_loop_scope=function -p no:cacheprovider tests/test_p07.py` and repeat with tests. Full production dependency resolution and Python 3.11+ remain integration gates.

At orchestr/app/services/orchestrator.py::_execute bind one Port per authorized run. Wrap Pipeline.clone/head_sha, scan, patch, review and test. Pass only redacted frame fields into build and keep evidence, credentials, workspace and P03 feedback in trusted adapters. Require guard to recheck P06 claims, scope, policy and cancellation at entry, exit and inside each adapter before effects. Emit accepted transitions through the existing store. Permit retries only after verifying restore against the previous pinned tree or retaining the partially corrected candidate for residual findings.

Use a persistent saver across calls and inspect snapshot.next for the static approval interrupt. Resume with None only through a server-controlled reconciler. The receipt adapter reads P05 decisions bound to run, attempt and digest. It cannot publish. Drain legacy jobs before cutover.

## P08 checkpoint recovery

Add the optional PostgreSQL dependencies only in the disposable P07 environment with `.venv\Scripts\python.exe -m pip install langgraph-checkpoint-postgres==3.2.1 "psycopg[binary]==3.3.10" psycopg-pool==3.3.4`. Run the P07 test commands with tests/test_p08.py and tests. The memory saver survives graph recreation within a process only.

At orchestr/app/worker.py::startup open postgres with an operator-approved direct endpoint, trusted CA and restricted runtime role. Close its context at shutdown. Use a dedicated schema and fixed role search path. Run provision separately with migration credentials. Grant runtime only required schema usage and table operations without DDL. Verify TLS, grants, concurrent workers and actual process restarts in staging. On Windows use a psycopg-compatible selector event loop for live async connections. Keep the existing Run database engine independent.

In execute_run acquire a P06 fenced claim before calling Recovery.begin or resume. Derive thread with scope.opaque_id("graph", "1.0.0") and frame binding with scope.opaque_id(thread, str(policy_revision)) from trusted server records. Recheck owner, policy revision, epoch, cancellation, deadline and latest durable attempt in guard. Reconcile any conflicting or incomplete checkpoint before retry. Never supply caller-selected checkpoint IDs. Use fresh authorized credentials outside graph state. Resolve P04 sealed artifacts and expected tree from the immutable P05 record under owner and digest, rebuild in isolation and check HEAD and tree. Never repeat a provider effect on recovery.

## P09 repository and review gates

Run the P07 commands with tests/test_p09.py and tests. Wrap the existing P07 worker port in RepositoryPort before build or Recovery. At orchestr/app/services/orchestrator.py::_execute inject Y07 inventory and baseline adapters ahead of agents/scanner.py. The current independent gate supports SAST with positive file counts and matching rulesets. Keep unsupported domains explicit. Persist the baseline and immutable per-attempt records externally. Checkpoint only their hashes.

In agents/reviewer.py pass masked evidence and diff without coder reasoning. The injected prepare operation must bind this verdict to separate trusted path, secret, syntax and risky-change checks and predeclare applicable suites before agents/tester.py runs. Use P03 verification for integrity, rescan and nonempty behavioral tests. Load frozen records on restart, include gates in the P05 delivery recheck and keep old jobs on their original executor. Real Y07 normalization, validator execution, mixed-domain parity and production wiring remain review gates.

## P10 selected target and bounded feedback

Run the P07 commands with tests/test_p10.py and tests. At orchestr/app/api/runs.py bind optional target selection to the authenticated owner, run and policy revision. In services/orchestrator.py use TargetPort as the P09 wrapper. Pass selected=None for code-only runs. The first selected operation is initial inventory. The independent harness supports only os_info and services_list without arguments. Inputs and observations are synthetic. No network, shell, host changes or Docker access.

Map the broker to the future services/agent_broker.py and S08 inspector and analyzer. Require fresh authorization at dispatch, agent execution, atomic acceptance and follow-up. Use unique durable request IDs, immutable accepted results, short expiry, target-side redaction and no offline replay. The graph retains request IDs and observation hashes. Record coverage gaps separately from run completion. Inspection alone cannot verify remediation. Preserve independent repository gates for mixed runs.

The ceiling of 64 graph steps allows twelve four-node patch attempts plus setup, inspection and approval. Target selection is separately capped at twelve steps and three follow-up loops. Require real S08 compatibility, durable execution claims, disconnect and revocation tests before integration.

## P11 inert advice and report assembly

Run the P07 commands with tests/test_p11.py and tests. Attach report_port.export behind an explicitly versioned option in orchestr/app/api/runs.py::report after review. Preserve Orchestrator.report for existing clients. The loader must supply a consistent owner-scoped revision from P04–P10 with protected bytes opened only on the server. Recheck current session, target access and revision in authorize. Never source Records, confirmations of control connectivity or finding classifications from the browser.

Map S09 confirmed findings to accepted P10 evidence. Validate host proposals before freezing the ordered P05 bundle and again for export. Keep host-only advice outside Delivery and agent execution. Only repository artifacts go through existing coder, reviewer and tester. Map JSON sections to U06 and use indented JSON for the independent Markdown export. Missing risk labels and incomplete host coverage remain visible. Production content negotiation, rich report UI, repository proposal mapping and real S09/U06 compatibility are pending.

## P12 cutover rehearsal

See [recovery.md](recovery.md) for the exact commands, parity cases, module evidence, integration order, release blockers and rollback steps. Run the backend comparison in a separate interpreter. It intentionally propagates lifecycle failures. The local fixture matrix cannot substitute for integrated release evidence.

## Module boundary

Accept an owner-bound RunCreate projection with a pinned repository, optional selected target and policy snapshot. Emit ordered transitions, independent agent outcomes, a per-finding decision ledger and a pause or terminal Run projection. Reject conflicting evidence IDs and unknown registry entries. Never treat a graph resume as consent.

Take Yash’s coverage and rescan adapter, Soham’s broker and analysis ports, and Sukant’s event/report projections. Exercise each with synthetic envelopes before importing production services. Keep an adapter per module and a single state-transition authority.

## Coordinated production mapping

orchestr/app/services/orchestrator.py, orchestr/app/models/schemas.py, orchestr/app/{main,worker,config}.py, orchestr/app/{api,db,security,services,agents}/, proposed orchestr/app/graph/, orchestr/migrations/versions/, viewr/src/App.tsx and viewr/src/lib/api.ts.

After approval, use roadmap 00–06 to repair the legacy execution path first. Adapt _execute behind a feature switch in 07, retain the Pipeline signatures used by orchestr/tests/test_conduit.py and test_v2.py, then connect Yash at 08–09, Soham at 10–14 and Sukant’s complete console at 15. Integrate early UI safety changes at 01, 05 and 06. Drain old runs before switching graph versions. Roll back by stopping new dispatch and restoring compatible readers while preserving audit and approval records.

Preserve orchestr/ and viewr/, the Orchestrator facade, injected Pipeline, code-only runs, memory mode, PostgreSQL/Redis queue mode and manual repository delivery. Do not create parallel production entry points.

### Graph adapter map

| Local unit | Production destination after review |
|---|---|
| state, contracts and evidence | models/schemas.py for validated wire types and graph/state.py for internal reducers |
| nodes, edges, builder, retries and routing | graph/ modules called by services/orchestrator.py::_execute in both local tasks and worker.execute_run |
| claims, projections and events | db/store.py and services/store.py with services/events.py and api/runs.py |
| delivery, review_gate and verdict | services/orchestrator.py::publish and proposed services/verification.py with agents/reviewer.py and agents/tester.py |

Paths here are relative to orchestr/app/. Inject mock GitHub, clock and cancellation ports locally. For integration use both DATABASE_URL and REDIS_URL with TOKEN_ENCRYPTION_KEY for queue mode, MIGRATION_DATABASE_URL for direct migrations, and an independently validated saver connection. Test without either queue URL for memory mode. Use placeholder names only in logs. Compare state after every committed step using the same run revision. Retain old polling clients during the SSE transition.

## Shared contract 1.0.0

Proposed implementation target for independent fixtures. Current Run and SSE payloads are legacy. Pushkar owns the canonical text in `pushkar/INTEGRATION_GUIDE.md`. Keep this section identical in every guide. Send change proposals with producer, consumers, sample before/after and migration tests. Coordinate all four owners before publishing an update.

### Encoding and authority

JSON UTF-8, snake_case keys, UTC RFC 3339 timestamps, nonempty opaque string IDs, nonnegative integer counters, booleans and explicit arrays. Fields below are required unless marked ? (omit when absent). Every top-level message carries schema_version="1.0.0" and run_id. Nested objects inherit both. All references must resolve within the authorized run and owner. Never serialize tokens, absolute workspace paths, raw secret material or unrestricted command text. Policy and actor identity are resolved by trusted services. Model output cannot grant authority.

| Object | Required shape and meaning |
|---|---|
| AgentInput | agent_id, request_id, actor_id, repo_context, target_id?, operation, policy, previous_evidence_refs[], deadline_at, cancellation, attempt. attempt starts at 1. target_id is mandatory for target work and absent for code-only runs. |
| RepoContext | repo_id, ref, base_sha, languages[], frameworks[], manifests[], entry_points[], routes[], declared_ports[], configs[], test_roots[]. Arrays contain normalized strings except integer ports. Empty inventory before analysis means unknown. Only scoped runtime adapters resolve a pinned snapshot. |
| Operation | id and args object validated against a closed registry. Target requests additionally carry nonce, expires_at and policy_revision. Bind request_id to run, target, operation and arguments. Deny repeats or expired work. |
| Policy | revision, scope, max_attempts, max_inspection_steps, max_inspection_loops. Scope contains domains[], allowed_domains[], allowed_ports[], allowed_config_paths[], mode? with read_only mandatory for targets. Empty permissions grant nothing. Enrollment, ownership, active consent and explicit selection are independent checks. |
| AgentOutput | request_id, agent_id, status, findings[], evidence_refs[], coverage[], errors[], warnings[], execution, repo_context?, observations[]?, inspection_requests[]?, proposals[]?, review?, checks[]?. execution contains attempt, started_at, ended_at, duration_ms, agent_version and artifact_digest? for candidate work. |
| Agent identity and status | repo_analyzer, scanner, inspector, infra_analyzer, coder, reviewer, tester. Status is completed, incomplete, unavailable, failed, skipped or cancelled. Lifecycle events also allow queued and running. Completed describes execution only. |
| Coverage | domain, tool, version?, status, expected_count?, inspected_count?, reason?, ruleset_id?. Status is completed, incomplete, unavailable, failed or skipped. Require a reason for every gap. Unknown counts stay absent. A complete zero-result scope has completed coverage and zero findings. Never equate an empty list with safety. |
| EvidenceRef | id, source_agent, source_type, ref_id, captured_at, excerpt_redacted, limitations[], target_id?, base_sha?, artifact_digest?. Use immutable, scoped records. Arrays named evidence_refs or previous_evidence_refs contain these objects. Reject dangling, foreign or stale links. |
| Observation | id, target_id, domain, summary, facts (allowlisted fields only), evidence_refs[], limitations[]. A follow-up in inspection_requests contains an Operation and a reason, subject to broker authorization. |
| Finding | id, layer (code or infrastructure), category, rule, title, description, severity (critical/high/medium/low/info), confidence (high/medium/low), affected_resource, evidence_refs[], source_agent, status, impact, remediation_direction. Resource contains kind, locator and optional line. Status begins observed, advances by evidence to suspected or confirmed, and may end unresolved or fixed_verified. Severity and confidence are independent. |
| Error or warning | code, message_redacted, retryable (boolean), agent_id, request_id, evidence_refs[]. Policy denial is terminal for that request. Retrying transient failures consumes budget and requires a valid deadline. |
| Cancellation | requested (boolean), revision, requested_at?, reason?. An accepted request remains pending until the authoritative terminal event. Check before dispatch, after return and before side effects. Discard late results. |
| Pipeline and agent events | seq (strictly increasing per run), at, type, state, summary_redacted, agent_id?, agent_status?, request_id?, attempt?, evidence_refs[]. Types are transition, agent_start, agent_end, operation, decision, retry, approval, cancellation and delivery. Lifecycle events require agent_id, agent_status, request_id and attempt. Replay by run_id and seq, deduplicate, refetch gaps. |
| Proposal | id, kind (repo_patch or host_instruction), finding_ids[], evidence_refs[], component, change_redacted, pre_checks[], impact, risk, rollback[], manual_verification[], status (proposed), artifact_digest. Host proposals are inert and export-only. Keep exact patch bytes in a separate protected artifact. |
| Review | artifact_digest, finding_ids[], verdict (approved, changes_requested, rejected), issues[], summary_redacted. Reject unknown values. Rejected stops the run. Only changes_requested can retry after review. |
| Check | id, finding_ids[], proposal_ids[], artifact_digest, required, applicable, status, reason?, evidence_refs[]. Status is passed, failed, skipped, not_performed or inconclusive. Record reasons for all non-passes. Legacy unavailable maps to not_performed with source reason. |
| ReportBundle | generated_at, scope, application_security, infrastructure_security, remediation, execution_history[], executive_summary. Security sections carry findings[], coverage[], evidence_refs[], limitations[]. Remediation carries proposals[], reviews[], checks[], outcomes[] keyed by finding ID. History contains ordered events. Summary derives counts, gaps and risk from those sections. |

### Decisions and compatibility

* Freeze required check IDs per finding and candidate before execution. Require independent approval and a nonempty applicable required set, each present exactly once with passed and current evidence for that digest. Missing, skipped, stale, failed, not_performed or inconclusive required checks block verification. Optional skips do not prove anything. Mixed results are partial. No host fix is verified by proposal export.
* Execution state uses queued → cloning → analyzing_repo → scanning_app → optional inspecting_infra ↔ analyzing_infra → patching → reviewing → testing → awaiting_approval → completed. Failed, rejected and cancelled are terminal alongside completed. Record incomplete coverage separately. Skip remediation when no actionable evidence remains. Keep code-only runs. A selected authorized target still runs after zero code findings.
* The four reader views are Executive Security Summary, Repository Security Report, Infrastructure Security Report and Remediation and Verification Report. Map these to executive_summary, application_security, infrastructure_security and remediation. Preserve execution_history as a shared, exportable appendix to reconcile roadmap 15.
* Use semantic versions. Patch clarifies meaning without wire changes. Minor adds optional fields. Major changes require dual readers, migration fixtures and an agreed cutover. Ignore unknown optional display fields only. Reject unknown major versions, policy fields, operations and verification values. Never infer historical proof. Legacy scanning maps to scanning_app for display. Retain legacy GET projections until migration, with string evidence marked legacy and historical approval disabled.
* Proposed manual approval binds confirm=true, action, commit_sha (reviewed base) and diff_hash (canonical artifact_digest) to the current attempt. Keep generated Run.commit_sha separate. Recompute server-side over immutable diff and ordered proposal content excluding status and digest fields. Deny mismatches on both approval spellings. No client decides verification.

### Shared fixture scenarios

Use synthetic identifiers run-a, repo-a and target-a. For **C1**, omit target_id and return complete coverage with zero findings. Expect no inspector, coder or delivery. For **C2**, select enrolled target-a with read_only and zero code findings. Return one masked observation, then disconnect on follow-up. Expect a gap and no host action. For **C3**, supply approved candidate d1 with one required pass and one missing required result. Expect unresolved, no push and the same outcome in JSON, Markdown and the UI. For **C4**, replay sequence 2, omit 3 and receive 4 after cancellation. Expect reconciliation, no duplicate effects and no resumed work. Treat these as planned test cases, never completed runs.
