# Pushkar · Testing and acceptance

## Preservation regression gate

Keep `orchestr/app/services/orchestrator.py` as the sole Orchestrator facade. Wrap its injected Pipeline calls at `_execute`. Reuse `orchestr/app/models/schemas.py` for Run and transitions, `orchestr/app/services/store.py` and `orchestr/app/db/store.py` for persistence, `orchestr/app/services/events.py` for telemetry and `orchestr/app/worker.py::execute_run` for dispatch. Local modules may define graph nodes, policy checks and adapters for gaps. Do not fork the API, agent implementations, stores or worker. Compare legacy and graph traces using `orchestr/tests/test_conduit.py`, `test_store.py` and `test_v2.py` before cutover.

Run the existing behavior cases before integration and repeat them after wiring in an isolated environment. Attach the revision, commands, results and reviewer sign-off. Pushkar coordinates integration only after independent review and tests. Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works. A missing test or unexplained behavior change blocks acceptance.

Use the [planned setup](INTEGRATION_GUIDE.md) from pushkar/ after implementation approval. The independent suite command is `.\.venv\Scripts\python.exe -m pytest -q`. Run the case for each [task](IMPLEMENTATION_PLAN.md) and add the following cross-cutting tests.

| Suite | Input and required assertion |
|---|---|
| Recovery | Interrupt before review, after worker claim and after a simulated branch push. Resume with another worker. Expect one recorded effect and identical base, digest and attempt. |
| Authority | Race two approvals with cancel, logout, policy revocation and a changed base. Expect zero unauthorized writes, one valid claim at most and 409 for stale artifacts. |
| Persistence | Upgrade populated 0001 on disposable PostgreSQL, compare memory and queue events, kill the Redis subscriber, replay missed sequences and restore backup. Preserve legacy statuses without minting approval. |
| Bounds | Force repeated no-progress input, invalid model verdict, rejected review, missing tools and timeouts. Each path ends within the persisted budget with evidence of the stop. |

## Evidence to retain

Capture contract version, fixture label, expected and actual outcome, command, dependency versions, exit status, date and sanitized failure details. Exercise C1–C4 at the module boundary. Mark irrelevant stages uninvoked and unavailable environments untested. No skipped or missing required check counts as a pass.

## Release handoff

A1, A3, A9, A10 and A14–A16 require direct regression traces. Stop if a checkpoint exceeds the contract version, a policy revision changes or a worker cannot establish exclusive ownership. Resume through reconciliation only.

Pushkar must rerun the relevant cases through the existing application in memory and separate-worker modes. Include owner isolation, cancellation, missing evidence and a code-only manual-delivery regression with simulated GitHub effects. Independently passing unit tests do not establish production safety. Link the integrated evidence separately from the local run.
