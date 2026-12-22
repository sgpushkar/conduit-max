# CONDUIT V1 follow-up audit • 22 December 2026

**Release decision — HOLD.** Starting revision `6b2311a` on main. The historical [implementation audit](../../IMPLEMENTATION_AUDIT.md), its 18 IDs and earlier dated assessment remain unchanged. The merged code is newer than the 926-test integration record. The independently measured starting count was 939. See [execution results](TEST_RESULTS.md) for the current count and the limits of these tests.

## Scope and method

Reviewed the audit, roadmap, integration record, team overview, Git history, application boundaries, configuration and tests. The source inventory read all tracked files and parsed 133 Python modules. Manual review focused on the runtime and regression paths in this register. This is a milestone review, not an independent whole-system certification. No tracked top-level `agent/` was present. No application schema or dependency changes were needed.

The existing scanner, coder, reviewer and tester remain behind the seven-stage facade. This milestone changes admission, subprocess boundaries and isolated testing. Other rows identify existing evidence and remaining work. **B** means `orchestr/app/`, **T** means `orchestr/tests/`, **V** means `viewr/src/`. A dash in the change column means no dedicated fix in this milestone. Test names below refer to passed cases unless a required validation is explicitly listed as pending. No row is designated VERIFIED.

## Findings

| ID | Status | Changed files or existing boundary | Evidence and remaining decision |
|---|---|---|---|
| A1 | ADDRESSED | B/agents/tester.py, pushkar/tests/test_legacy.py | Empty, mismatched and non-reversing patches fail. T/test_team.py and test_block_legacy_false_verification cover the negative paths. Complete A8 before trusting externally generated paths. |
| A2 | PARTIAL | B/agents/tester.py | T/test_team.py::test_invalid_scanner_data and legacy unavailable-rescan case pass. Snapshot rescans must still be validated against pinned live rules and independent coverage. |
| A3 | ADDRESSED | B/agents/tester.py, T/test_improvements.py | T/test_conduit.py and T/test_isolation.py::test_unavailable_for_no_supported_suite show missing execution is not proof. Per-finding verification remains separate. |
| A4 | ADDRESSED | B/config.py, agents/tester.py, services/proc.py | Host fallback and ambient credential inheritance removed. T/test_isolation.py::test_unsafe_flags_cannot_enable_host_or_network and test_child_credentials_are_scoped pass. Real Node isolation tested. Other runtime images and independent review pending. |
| A5 | PARTIAL | B/services/sandbox.py, agents/tester.py, orchestr/scripts/check_sandbox.py | Read-only tracked snapshot, private writable tmpfs, no image pulls or dependency installation. T/test_isolation.py tests candidate tampering, staged changes and changed rescan input. Node smoke passed. Validate all runners, filesystem races and timeout cleanup. |
| A6 | PARTIAL | B/api/auth.py, api/repos.py, api/runs.py | Owner-history discovery, no guest workspace enumeration, no fixture credentials or target access. T/test_isolation.py fixture and workspace tests pass. Guest and demo sessions share one rate window and active execution pool. T/test_admission.py exercises rotating IDs. Validate deployment sizing. |
| A7 | PARTIAL | B/api/repos.py, security/egress.py, services/github.py, api/auth.py, services/proc.py | Branch lookup validates before I/O. API and OAuth pin a public address with the provider TLS name. Git requires curloptResolve. Redirects and mixed public/private DNS answers fail closed. T/test_destinations.py and T/test_isolation.py cover mocked transports. Deployment egress rules and staged TLS/Git remain unverified. |
| A8 | ADDRESSED | B/services/patches.py, services/orchestrator.py, agents/coder.py, agents/tester.py | Shared tracked-file checks cover model context, edits, checkpoints, testing and candidate commits. T/test_patch_paths.py passed eight cases including junctions, hard links and a space-containing tracked name. The policy only accepts ordinary tracked text edits in a private checkout. Independent review remains pending. |
| A9 | PARTIAL | B/config.py, services/orchestrator.py, api/runs.py, V/App.tsx, components/ScannerHero.tsx, lib/api.ts | Automatic publishing paused, including persisted requests. T/test_isolation.py::test_stale_automation_policy_cannot_publish, T/test_team.py exact commit tests and V/__tests__/components.test.tsx pass. B/services/team.py binds new remote approvals to provider repository ID, owner, run, ref, base, candidate, attempt, target pin and bundle. T/test_delivery_identity.py rejects mismatched results. Live delivery pending. |
| A10 | ADDRESSED | — B/models/schemas.py and services/team.py | Retry transitions bounded. T/test_improvements.py multi-iteration case and pushkar/tests/test_p07.py traces pass. Restart testing pending under A14. |
| A11 | PARTIAL | B/security/disclosure.py, services/llm.py, services/events.py, agents/coder.py, agents/reviewer.py | Header credentials, bounded filtered prompts, restricted filenames, generic failures and filtered SSE snapshots. T/test_model_boundary.py tests synthetic canaries. Approve provider retention, review production log sinks and verify stored artifact expiry before private source. |
| A12 | ADDRESSED | B/api/auth.py and security/sessions.py | Anonymous OAuth state and verifier consumed before exchange. Session ID rotates on success. T/test_oauth_once.py covers races, denial, failed exchange and revocation. Eight concurrent Redis claims produced a single winner in check_services.py. Live GitHub exchange is outstanding. |
| A13 | PARTIAL | B/api/runs.py, db/store.py, worker.py | T/test_admission.py and T/test_recovery.py cover one-slot contention, lost fixture dispatch, cancellation and subsequent capacity release. Validate deployed sizing and sustained contention. |
| A14 | PARTIAL | B/worker.py, services/team.py, services/orchestrator.py, services/local_commit.py, services/github.py | T/test_candidate_restart.py and T/test_commit_restart.py cover saved patch, review, test and local commit recovery. check_services.py replaces ARQ processes after scan, review and local commit with PostgreSQL. T/test_reconcile.py checks simulated branch and PR outcomes through reads. In-flight operations without durable evidence and live provider outcomes remain open. |
| A15 | PARTIAL | B/services/events.py, api/runs.py and V/App.tsx | T/test_recovery.py exercises missed changes and revocation. check_services.py validates an idle reader, Redis session revocation and reconnect cursors across ARQ replacement. check_http_stream.py kills a loopback API under an open stream, reconnects to a new process, and withdraws target authorization from open readers. Verify proxy buffering, TCP backpressure, load, same-address restart and the single-process stream path. |
| A16 | PARTIAL | B/main.py, services/runtime.py and worker.py | T/test_runtime.py covers stale and missing observations. Docker engine response alone cannot prove a runnable image or fleet readiness. |
| A17 | PARTIAL | V/App.tsx and lib/api.ts | Browser account switch cleared an open report and denied report and diff retrieval. Delayed requests and concurrent sessions still need wider coverage. |
| A18 | PARTIAL | B/api/auth.py, V/App.tsx, components/PipelineBoard.tsx | Runtime observations and fixture restrictions displayed. Durable cancellation survives Redis flag loss. Validate mid-execution cancellation in deployed browsers. |

## Decision sequence

Use [hardening status](SECURITY_HARDENING_STATUS.md) for dependencies and [release checklist](RELEASE_READINESS_CHECKLIST.md) for acceptance. Keep remote processing paused pending destination enforcement and the remaining release gates.


## Worker and dashboard follow-up

A13–A15 remain partial. The database store fences stale generations and persists cancellation requests. ARQ fixture tests interrupt separate workers after the scan and approved review. A16–A18 remain partial. Worker heartbeat expiry, queue and engine observations, and account-switch report isolation have local tests. Engine connectivity does not prove a usable sandbox image. See tests/test_recovery.py, tests/test_runtime.py, scripts/check_services.py and scripts/check_browser.py in orchestr.


## Infrastructure channel

The new orchestr/app/api/agent.py adapter reuses the inspection enrollment registry. tests/test_agent_channel.py exercises the existing outbound client with local ASGI transport, owner checks, one-time enrollment, policy revision, heartbeat, rotation, withdrawal of authorization and revocation. Production and queued modes reject preview calls. No target operations, live evidence, persistent machine enrollment or externally hosted VPS were tested.
