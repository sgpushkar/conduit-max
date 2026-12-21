# Yash · Integration guide

## Reuse before integration

Use `orchestr/app/agents/scanner.py::_resolve_semgrep` and `parse_semgrep` through the existing scan boundary. Add validation for incomplete output around the parser. Extend `orchestr/app/models/schemas.py` Finding and ScanResult through compatible projections. Preserve `orchestr/app/agents/coder.py::extract_windowed_context` inputs and `orchestr/app/agents/tester.py::verify_rescan` comparisons. Do not duplicate the Semgrep runner, workspace cloning or test execution. Compare old and new file, line, severity and rule fields using `orchestr/tests/test_improvements.py`.

Follow the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy). Document exact destinations and symbols at the revision being integrated. Pushkar coordinates the wiring after independent tests and review. Keep test doubles out of production.

## Independent setup and execution

Python 3.11+ candidate, Pydantic 2, pytest, safe YAML parser and packaging/version parsers agreed with Pushkar. Default to recorded sanitized tool outputs. Real Semgrep, offline OSV and Gitleaks require approved isolated images and pinned rule or advisory data.

After implementation approval, create a local `requirements-dev.txt` with reviewed pins, a `repository_analysis/__init__.py`, a `repository_analysis/demo.py` fixture entry and tests/. Use Python 3.11+ after compatibility review. From yash/ in PowerShell run the following once those files exist.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m repository_analysis.demo --scenario C1
.\.venv\Scripts\python.exe -m pytest -q tests
```

Use a temporary fixture root, fixed UTC clock and in-memory test doubles. Do not import backend startup or load either project .env. The demo reads synthetic input and prints redacted JSON. C1 must emit no target work. Add C2–C4 as the module matures. No remote connection or credentials are required.

## Module boundary

Take AgentInput with a separately resolved immutable snapshot, allowed file budget, rule identity and deadline. Return repo_context from repo_analyzer and AgentOutput from scanner with findings, masked evidence, coverage and warnings. Distinguish completed with findings, completed with no findings, incomplete, unavailable and failed. A missing optional adapter leaves other results usable with a visible coverage gap.

Give Pushkar the scanner and rescan port with stable location fields. Give Soham sanitized declared ports, routes and config references through RepoContext. Give Sukant coverage examples and separate severity and confidence. No module reads another developer’s live workspace.

## Coordinated production mapping

orchestr/app/agents/scanner.py, proposed orchestr/app/agents/repo_analyzer.py, orchestr/app/agents/tester.py, orchestr/app/models/schemas.py, proposed orchestr/app/graph/nodes.py and orchestr/tests/test_improvements.py.

Supply Y03 failure records early for roadmap 03. After graph parity in 07, Pushkar registers inventory then scan in 08 and passes the same rule and snapshot metadata to tester rescans in 09. Translate old file/line fields at the boundary. Keep the legacy scanner available for compatible runs without upgrading untrusted historic results. Hand off code/config fixtures for 14 and 17.

Preserve orchestr/ and viewr/, the Orchestrator facade, injected Pipeline, code-only runs, memory mode, PostgreSQL/Redis queue mode and manual repository delivery. Do not create parallel production entry points.

### Adapter map

Move the approved snapshot and inventory readers behind proposed orchestr/app/agents/repo_analyzer.py. Keep the current scanner.scan callable through a compatibility adapter at orchestr/app/agents/scanner.py. Wire dependency, secret and config results through that adapter. Pushkar consumes rescan.py from tester.run_tests. Carry file, line and rule into the legacy projection even when normalized evidence has richer fields.

Configure an immutable test snapshot, synthetic tool versions, pinned SEMGREP_CONFIG identity and an explicit MAX_FINDINGS_PER_RUN fixture limit. Report both retrieved and omitted counts. When a required tool cannot start, mark its coverage unavailable and the corresponding required check not_performed. If another analyzer produced useful results, keep them with incomplete aggregate status. Unsupported languages get a reason. Never use an empty tool response as a baseline.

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
