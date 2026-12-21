# P12 · Cutover rehearsal and recovery

**Decision on 2026-12-22 — Hold production rollout.** The independent graph and synthetic adapters passed their local tests. The memory lifecycle failed A16. Integrated manifests, service drills and team sign-off are outstanding. No application switch, schema change or live provider write was performed.

## Reproduce from pushkar/

Use the disposable interpreter described in [P07 and P08](INTEGRATION_GUIDE.md). Resolve the tested commit with `git rev-parse HEAD` when collecting evidence. Preserve the exact revision and sanitized outputs with the release record.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -o asyncio_default_fixture_loop_scope=function -p no:cacheprovider --tb=short tests/test_p12.py
.\.venv\Scripts\python.exe -B -m pytest -q -o asyncio_default_fixture_loop_scope=function -p no:cacheprovider --tb=short tests
..\orchestr\.venv\Scripts\python.exe -B -m coordination.rehearsal
```

The first two commands exited 0 with 37 and 350 passes. The third exited 1 after 27 backend passes, four matching legacy traces and a failed shutdown. The backend used Python 3.10.6, pytest 9.1.1, pytest-asyncio 1.4.1, Pydantic 2.14.1, FastAPI 0.115.14 and aiosqlite 0.22.1. Starlette and aiosqlite emitted deprecation warnings. The rehearsal suppresses the backend .env import, uses an empty temporary workspace and runs the preserved test_conduit, test_store and test_v2 suites. It does not simulate a successful lifecycle.

## Module evidence

| Owner | Revision inspected | Evidence and outstanding gate |
|---|---|---|
| Pushkar | P01–P11 through 0c8c270 plus this P12 change | [Local log](IMPLEMENTATION_LOG.md), tests/test_p01.py through tests/test_p12.py. Integration pending. |
| Yash | 467f8e8 | Remote test files through Y03. Require Y07 inventory, baseline and candidate parity and Y08 labels. |
| Soham | cacefd5 | Remote test files through S04. Require S08 broker claims, S09 advice, connectivity safeguards and labels. |
| Sukant | 899d39e | Planning files. Require U06 report parity, U08 independently labeled evaluation and accessible 2D fallback. |
| Existing application | main 899d39e | Backend tests unchanged. No deployment agent runtime, browser, production provider or infrastructure acceptance inferred. |

Teammate revisions indicate file availability only. No teammate tests were executed. Require each owner to supply reviewed artifact hashes, integrated revision, environment, pass/fail, supported coverage, exceptions and reviewer. The rehearsal function blockers consumes trusted records. It cannot authenticate the records or authorize a release. Effect keys identify run, attempt, destination and effect type across worker changes. Count actual writes separately from reconciliation calls.

## Regression and recovery evidence

| Gate | Local evidence | Result |
|---|---|---|
| C1–C4 | test_p01 and test_p10 | Code-only sent no operation, selected target retained the first observation after disconnect, missing rescan blocked verification, replay preserved cancellation. |
| A1 and A3 | test_p03 pass_labels_cannot_override_runner_facts and required_nonpass, test_p09 incomplete_evidence | Failed integrity, absent suite, unrelated or incomplete proof cannot verify a finding. |
| A9 | test_p05 conflict_before_writes and concurrent_approvals, test_p12 reconcile_ambiguous_push_after_worker_loss | Checked both approval routes. A simulated provider performed one push and one PR after receipt lookup. P05 alone has no cross-process journal. |
| A10 | test_p07 corrected_pipeline_traces and decisions_use_real_evidence_gate | Invalid edit retry, no progress, budget exhaustion and restore failure are bounded. |
| A14 | test_p06 competing_connections and recovery_and_heartbeat, test_p08 fresh_worker, test_p12 worker_change_before_review | SQLite ownership and memory checkpoint recovery passed. Confirm against separate processes and direct PostgreSQL before enabling. |
| A15 | test_p06 remote_gap_duplicates_and_resume and broker_outage_and_silent_refresh | Fake Redis loss and duplicates recovered. Live Redis interruption remains untested. |
| A16 | coordination.rehearsal legacy lifecycle | Failed with UnboundLocalError. In orchestr/app/main.py lifespan imports set_session_redis only for queue mode and calls it unconditionally on shutdown. Coordinate a memory-safe cleanup fix and rerun both modes. |
| Parity | legacy_traces and test_graph_matches_legacy_trace | Empty, unavailable, reject and approve matched the same normalized operation order. P07 deliberately fails closed on insufficient proof. It does not inherit the legacy any-pass verification rule. |
| Rollback and version skew | test_p12 rollback_reader_preserves_original_and_quarantines_skew and test_p08 fail_closed | Original row preserved, supported snapshot readable, future version quarantined. No backup restore or production downgrade performed. |
| Evaluation | test_p12 mixed_labels_and_missing_denominators | Synthetic four-row fixture has one each TP, FP, TN and FN. Precision 1/2, recall 1/2, verified share 1/2 of expected findings, four attempts and 16 simulated ms. Empty denominators yield unavailable. These are arithmetic controls only. |

## Coordinated integration order

1. Review the current main diff and preserve the Orchestrator facade. Repair A16 first. Verify explicit memory and queue selection, owner isolation, cancellation, bounded execution and artifact checks in the existing application.
2. Back up a disposable populated 0001 database. Rehearse [0002](0002_PROPOSAL.md) and [0003](0003_PROPOSAL.md), compare tenant counts, history, audit and receipt IDs, then restore and repeat. Test PostgreSQL 16, PgBouncer, direct saver permissions and Redis 7. Keep restricted migration and runtime identities separate.
3. Deploy compatible readers before writers. Drain old jobs on their original executor. Behind a disabled switch adapt _execute to the bounded graph, persistent claims, server-side credentials and independently provisioned checkpoints. Keep old and new workers from claiming the same job. Kill a worker after claim, before review and after provider acceptance. Reconcile by exact base, tree, bundle, attempt and destination.
4. Connect Y07 and validated repository tools, then S08/S09 with explicit owner consent and read-only scope. Keep host advice export-only. Verify revocation, isolation, redaction, hostile input containment, no Docker socket access and no host fallback. Connect U06 and U08 only after report and history compatibility. Exercise reduced motion, keyboard access and loss of optional visualization.
5. Repeat all regressions in memory and separate-worker modes. Attach independent positive and benign labels, unsupported coverage, attempts and durations per finding. Require zero false verification, regressions, duplicated effects or unreadable history and evidence for every required gate. Obtain coordinated review before switching new traffic.

## Rollback drill

Stop new dispatch and approvals on any failed gate. Fence stale workers and preserve leases, cancellation, audit, original Run documents, event IDs, protected artifacts and effect receipts. Quarantine unsupported versions. Never replay a push or PR until the provider and persisted receipt agree. Leave ambiguous operations blocked for reconciliation.

Disable new graph admission. Drain compatible in-flight jobs on their pinned version. Restore compatible readers first and verify owner-scoped history and last event cursors against the backup. Keep additive tables and new records intact. Do not send new-format jobs to legacy workers. Resume only after the failed checks and rollback evidence are reviewed. Record the release revision, last consistent sequence and remaining blocked jobs in the handoff.
