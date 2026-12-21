# Sukant · Integration guide

## Reuse before integration

Extend `viewr/src/App.tsx` and `viewr/src/lib/api.ts` through props, callbacks and existing session, run and SSE helpers. Reuse `viewr/src/components/ScannerHero.tsx`, `PipelineBoard.tsx`, `RunHistoryPanel.tsx` and `RemediationWorkspace.tsx` for selection, progress, history and evidence. Map report projections to `orchestr/app/api/runs.py::report` through Pushkar. Do not scaffold a second app, API client, authentication flow or event transport. Preserve the interactions in `viewr/src/__tests__/components.test.tsx` and test new panels through the existing toolchain.

Follow the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy). Document exact destinations and symbols at the revision being integrated. Pushkar coordinates the wiring after independent tests and review. Keep test doubles out of production.

## Independent setup and execution

Use Node 22 and the reviewed viewr lock in an isolated test harness. Match React 18, TypeScript 5, Vite 5, Vitest 2, jsdom 25 and Testing Library. No second production frontend, root package changes or new graphics packages. Use mock requests only.

After implementation approval, keep the component tests, fixtures, Vitest configuration and TypeScript test configuration inside sukant/. Reuse the existing viewr toolchain without copying its manifest, lockfile or application sources. Resolve React and test imports from the same viewr/node_modules installation through test-only aliases and TypeScript paths. Keep the test root and caches in sukant/. Configure jsdom and React for isolated component tests. No HTML entry point or application mount is needed.

From sukant/ in PowerShell, once the proposed test files and configuration exist, use the following commands.

```powershell
..\viewr\node_modules\.bin\vitest.cmd run tests/scenarios.test.tsx --config vitest.config.ts
..\viewr\node_modules\.bin\vitest.cmd run --config vitest.config.ts
..\viewr\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json
```

Render C1 using a memory transport. Configure no live API or credentials. If dependencies are missing, coordinate the existing viewr lockfile installation with Pushkar using npm ci in a disposable checkout. Do not modify shared dependencies independently.

## Module boundary

Consume sanitized versioned snapshots, events, findings, proposals, ReportBundle and independently labeled fixture results. Emit user intents through typed callbacks, JSON and escaped Markdown downloads, and an evaluation view. Keep unknown, skipped, not_performed and inconclusive distinct. Never infer verification from a color, successful request or completed stage.

Ask Pushkar for masked snapshots, SSE sequences, review/check mappings and approval conflict responses. Ask Yash and Soham for labeled benign, vulnerable and unsupported fixtures. Supply pure report projections and expected exports. Pushkar owns backend serialization, access control and the production endpoint.

## Coordinated production mapping

viewr/src/{App.tsx,lib/api.ts,styles/index.css}, viewr/src/components/, viewr/src/scenes/PipelineScene.tsx, viewr/src/__tests__/, proposed orchestr/app/services/reports.py, orchestr/app/api/runs.py and proposed evals/.

Provide early integration patches for identity in 01, versioned readers in 04, bound approval in 05 and SSE in 06. In 15 Pushkar wires target management to ScannerHero, event projections to PipelineBoard, findings and proposals to RemediationWorkspace and exports to authorized report reads. Reuse existing App state and API helpers. Keep legacy GET output until version negotiation is enabled. Integrate optional visualization at 16 and compare evaluation outputs at 17.

Preserve orchestr/ and viewr/, the Orchestrator facade, injected Pipeline, code-only runs, memory mode, PostgreSQL/Redis queue mode and manual repository delivery. Do not create parallel production entry points.

### Browser adapter map

| Existing surface | Independent module | Coordinated behavior |
|---|---|---|
| viewr/src/App.tsx and lib/api.ts | session, contracts, events | Preserve credentialed GET /api/me and /api/runs/{id}/events, use GET /api/runs/{id} for reconciliation and stop old subscriptions on identity change. |
| ScannerHero and RepoExplorerModal | TargetSelector and TargetManagerModal | Preserve repo_url and ref. Add optional target_id only for an explicitly selected enrolled target. Send auto_pr=false during migration. |
| PipelineBoard and RunHistoryPanel | PipelineStatus and InspectionFeed | Display actual lifecycle events and confirmed cancellation after POST /api/runs/{id}/cancel. |
| RemediationWorkspace | EvidencePanel, VerificationTable, ApprovalPanel and ReportsDrawer | Bind the visible candidate to explicit approval. Keep POST /approve under the run path compatible with the proposed /approval policy. Negotiate JSON or Markdown through GET /api/runs/{id}/report. |
| Existing console | EvaluationDashboard and optional SceneAdapter | Render authorized evaluation data separately from live execution. No implied metrics endpoint. |

Use the existing VITE_API_URL only for coordinated integration. Backend report serialization and authorization belong to Pushkar. Provide golden report examples for server parity. Precision is TP/(TP+FP), recall is TP/(TP+FN), and false-positive rate is FP/(FP+TN). Count false verification against independently adjudicated negative cases and publish both numerator and denominator. Never label an empty suite successful.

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
