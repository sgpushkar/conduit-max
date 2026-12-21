# Pushkar’s implementation plan

## Reuse and integration gate

Keep `orchestr/app/services/orchestrator.py` as the sole Orchestrator facade. Wrap its injected Pipeline calls at `_execute`. Reuse `orchestr/app/models/schemas.py` for Run and transitions, `orchestr/app/services/store.py` and `orchestr/app/db/store.py` for persistence, `orchestr/app/services/events.py` for telemetry and `orchestr/app/worker.py::execute_run` for dispatch. Local modules may define graph nodes, policy checks and adapters for gaps. Do not fork the API, agent implementations, stores or worker. Compare legacy and graph traces using `orchestr/tests/test_conduit.py`, `test_store.py` and `test_v2.py` before cutover.

All proposed task paths are conditional on a documented gap. If an existing implementation covers the task, test and reuse it. Record the exact integration diff scope in the log. Follow the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy). Independent tests and review precede Pushkar-coordinated production wiring. Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works.

## Objective and scope

Own the typed LangGraph workflow, integration adapters, shared contracts and end-to-end release gates. Carry the unassigned backend safety, verification, identity and delivery work through coordinated integration. Other owners implement and test their own modules.

## Current implementation and reuse

orchestr/app/services/orchestrator.py contains Orchestrator, injected Pipeline and compute_verdict. Preserve create, start, load, list_runs, count_active, publish, reject, cancel and report. Pipeline.clone/head_sha precede scan. A successful empty scan returns immediately. Existing coder.patch batches edits, reviewer.review excludes coder reasoning and tester.run_tests rescans before project checks. orchestr/app/models/schemas.py validates transitions but excludes a patching self-loop. orchestr/app/worker.py calls _execute once. db/store.py rewrites whole Run documents. services/events.py is process-local.

## Gaps and conflicts

No graph, atomic dispatch, durable replay, target branch or candidate-bound approval exists. Audit A1–A16 blocks trusting current verification, host execution, shared credentials and stale state. Root README's two attempts conflicts with six in orchestr/app/config.py. Snapshot a validated positive limit. Treat any automation pause as a proposed migration subject to the preservation gate.

## Proposed architecture

Inject a registry of typed async ports into a StateGraph builder. Keep clone, cancellation, evidence reduction, approval and delivery deterministic. First wrap the four legacy Pipeline roles. Then register Yash’s Repository Analysis Agent and Application Vulnerability Scanner, Soham’s Deployment Inspection Agent and Infrastructure Analysis Agent, followed by the existing Remediation/Coder Agent, Reviewer Agent and Testing & Verification Agent. Keep only masked state and protected artifact references in checkpoints.

**Input and output** — Accept an owner-bound RunCreate projection with a pinned repository, optional selected target and policy snapshot. Emit ordered transitions, independent agent outcomes, a per-finding decision ledger and a pause or terminal Run projection. Reject conflicting evidence IDs and unknown registry entries. Never treat a graph resume as consent.

Use [contract 1.0.0 and setup](INTEGRATION_GUIDE.md). The independent package lives in `pushkar/coordination/` with sibling tests/ and fixtures/. The paths below are future files relative to pushkar/. Include the harness files listed in the guide with P01. No production files are independent edit targets.

**Dependencies** — Python 3.11+ candidate, Pydantic 2, pytest and pytest-asyncio, LangGraph, compatible PostgreSQL saver and async driver. Resolve against FastAPI, arq, SQLAlchemy and asyncpg in a disposable environment. Use memory saver, fake clock, fake Pipeline and no external credentials initially.

## Implementation phases and task gates

Tasks are ordered by local prerequisites. Roadmap numbers identify where their outputs are consumed. Use reviewed mock inputs for cross-team dependencies and repeat against real adapters before integration acceptance.

### P01 · Baseline and ownership

**Roadmap** 00 · **Requires** None

**Proposed files** — `coordination/contracts.py`, `fixtures/legacy.json` and `tests/test_p01.py`.

Freeze 1.0.0 fixtures and the existing facade calls so mocks remain useful. Capture legacy statuses and approval fields.

**Test and completion gate** — Round-trip C1–C4 and reject unknown major versions. Publish reviewed identifiers to all three owners.

### P02 · Admission and execution boundary

**Roadmap** 01–02 · **Requires** P01

**Proposed files** — `coordination/admission.py`, `coordination/workspace.py` and `tests/test_p02.py`.

Model actor-bound public guest access, separate demo IDs, authoritative session expiry, quotas and leases. Require a disposable offline runner with no host fallback or writable source so tests cannot alter delivery.

**Test and completion gate** — Fake revoked sessions, untrusted paths, absent Docker and eviction. Deny each unsafe operation before effect.

### P03 · Repair the decision baseline

**Roadmap** 03 · **Requires** P02 and Y03 scanner cases

**Proposed files** — `coordination/verdict.py`, `coordination/retries.py` and `tests/test_p03.py`.

Record actual checks, expected suites, exact tree comparison and all patch attempts. Allow bounded regeneration and preserve remaining-findings feedback to correct A1–A3 and A10.

**Test and completion gate** — Reverse failure, unavailable rescan, zero tests and stale evidence all block a green verdict. Rejection terminates.

### P04 · Version and redact state

**Roadmap** 04 · **Requires** P03

**Proposed files** — `coordination/evidence.py`, `coordination/projections.py` and `tests/test_p04.py`.

Define immutable IDs and masked references, legacy readers and separate protected artifacts. Propose additive 0002 schema for owner targets, command logs, approval audit, revision and ordered events so old JSON remains readable.

**Test and completion gate** — Quarantine invalid snapshots. Canary bytes never appear in serialized state, events, logs or mock prompts.

### P05 · Manual delivery barrier

**Roadmap** 05 · **Requires** P04

**Proposed files** — `coordination/delivery.py` and `tests/test_p05.py`.

Freeze exact candidate and ordered proposals, bind owner, branch, base, attempt and digest. Require explicit confirmation on both approval paths. Reconstruct and compare tree. Record branch and PR effects separately.

**Test and completion gate** — Reject stale credentials and changed payloads. Prove one simulated conduit/* delivery and preserve local and discard choices.

### P06 · Durable job and event flow

**Roadmap** 06 · **Requires** P05

**Proposed files** — `coordination/claims.py`, `coordination/events.py` and `tests/test_p06.py`.

Model atomic dispatch intent, revisioned saves, cancellation, claim leases and replay. Specify additive 0003 migration. Publish committed IDs via Redis and keep local queues for memory.

**Test and completion gate** — Two fake workers cannot claim concurrently. Gaps replay once and cancellation survives stale saves.

### P07 · Four-node parity

**Roadmap** 07 · **Requires** P06

**Proposed files** — `coordination/state.py`, `coordination/nodes.py`, `coordination/edges.py`, `coordination/builder.py` and `tests/test_p07.py`.

Compile typed StateGraph around injected scan, patch, review and test. Include clone, conditional retries, recursion ceiling, deadlines and approval interrupt to replace only loop control.

**Test and completion gate** — Compare corrected legacy and graph traces for empty, failed, recovered, rejected and awaiting-approval runs.

### P08 · Checkpoint recovery

**Roadmap** 07 · **Requires** P07

**Proposed files** — `coordination/checkpoints.py` and `tests/test_p08.py`.

Separate memory and direct PostgreSQL saver factories. Bind threads to owner, run and schema version. Rehydrate from pinned artifacts, never saved credentials.

**Test and completion gate** — Restart at each node and approval. Reject mismatched thread owners and unsupported checkpoint versions.

### P09 · Repository adapter and independent gates

**Roadmap** 08–09 · **Requires** P08 and Y07

**Proposed files** — `coordination/repository_port.py`, `coordination/review_gate.py` and `tests/test_p09.py`.

Insert repository analysis before scanner. Require deterministic path, secret, syntax and regression checks in addition to reviewer judgment. Associate coverage and rescans with individual candidates.

**Test and completion gate** — Mock model approval cannot override failed deterministic checks. Optional omissions do not poison unrelated findings.

### P10 · Target branch and bounded feedback

**Roadmap** 10–13 · **Requires** P09 and S08

**Proposed files** — `coordination/target_port.py`, `coordination/routing.py` and `tests/test_p10.py`.

Route only explicitly authorized selected targets, even on zero application findings. Aggregate observations and follow-ups by request ID, cap steps and loops, stop duplicate requests.

**Test and completion gate** — C1 and C2 diverge correctly. Revoke during a request and verify late evidence cannot authorize another action.

### P11 · Proposal and reporting integration

**Roadmap** 14–15 · **Requires** P10, S09 and U06

**Proposed files** — `coordination/proposal_gate.py`, `coordination/report_port.py` and `tests/test_p11.py`.

Keep repo changes in the existing coder, reviewer and tester. Accept host advice only as inert proposals. Expose redacted run projections and history to reports.

**Test and completion gate** — Host-only runs create no commit. Mixed results show partial verification, never a delivered host change.

### P12 · Cutover rehearsal

**Roadmap** 16–17 · **Requires** P11 and U08

**Proposed files** — `coordination/rehearsal.py`, `recovery.md` and `tests/test_p12.py`.

Run parity, restart, rollback and version-skew drills. Record integration order, release evidence and architecture changes for coordinated documentation.

**Test and completion gate** — All module manifests and negative cases have evidence. Block rollout on any false verification, duplicated effect or unreadable history.

## Errors, security and blockers

A1, A3, A9, A10 and A14–A16 require direct regression traces. Stop if a checkpoint exceeds the contract version, a policy revision changes or a worker cannot establish exclusive ownership. Resume through reconciliation only.

Return typed redacted errors with request IDs. Do not retry a denial, invent evidence or hide a coverage gap. Check deadlines and cancellation around external work. Keep failed fixtures and decisions in the log without raw source or credentials.

## Integration and definition of done

After approval, use roadmap 00–06 to repair the legacy execution path first. Adapt _execute behind a feature switch in 07, retain the Pipeline signatures used by orchestr/tests/test_conduit.py and test_v2.py, then connect Yash at 08–09, Soham at 10–14 and Sukant’s complete console at 15. Integrate early UI safety changes at 01, 05 and 06. Drain old runs before switching graph versions. Roll back by stopping new dispatch and restoring compatible readers while preserving audit and approval records.

Complete the [test matrix](TESTING_AND_ACCEPTANCE.md), attach reproducible results for every task and document any missing environment. Require a reviewed mapping from the independent package into the existing application, including dependencies, rollback and negative tests. Mark independent readiness and production integration separately. Only the latter requires Pushkar’s end-to-end acceptance.

Sources include [the audit](../IMPLEMENTATION_AUDIT.md), [roadmap](../IMPLEMENTATION_ROADMAP.md) and [updated plan §6](../CONDUIT_Updated_Implementation_Plan.md). Local paths and contract choices are proposed team decisions.
