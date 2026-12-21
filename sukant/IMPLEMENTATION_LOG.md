# Sukant · Implementation log

## Required preservation record

Before coding, log the inspected revision, current behavior, reused symbols, uncovered gap and proposed module → production file and symbol. Before handoff, append contract impact, independent test results, reviewer and Pushkar’s coordination record. For any removal or replacement, link the explicit architectural decision, passing regression evidence and rollback procedure. No such change is approved by this planning entry.

## 2026-12-21 · Planning baseline · main b17961c

**Status** — Planning only. No module code, local harness, production changes or module test results. The earlier [audit](../IMPLEMENTATION_AUDIT.md) records a different baseline revision with identical application files.

**Source finding** — A6 and A15–A18 cover automatic PR selection, idle stream staleness, account leakage and misleading stage/cancellation and attempt labels. The backend currently exposes one JSON report in orchestr/app/services/orchestrator.py::report. No target API, new statuses, structured bundle, evaluation dataset or live seven-agent scene exists.

**Proposed decision** — Use strict TypeScript projections, a sequence-aware event reducer, injectable fake transport and controlled React components. Test through a local Vitest/jsdom harness with no production entry point. Keep report mappings and metric calculations pure. Render authoritative backend outcomes. Use accessible HTML as the default and lazy-load optional 3D only after parity.

**First pending item** — U01 · Contract and identity adapters. Account switch discards stale data. Unknown major blocks actions and legacy history cannot authorize delivery.

**Pending coordination** — Ask Pushkar for masked snapshots, SSE sequences, review/check mappings and approval conflict responses. Ask Yash and Soham for labeled benign, vulnerable and unsupported fixtures. Supply pure report projections and expected exports. Pushkar owns backend serialization, access control and the production endpoint.

## Recording future work

Append dated entries with task ID, author, revision, files, contract version, setup changes and rationale. Include expected vs actual results, exact test commands, exit status, redacted evidence location, outstanding blockers and next owner. Label each entry planned, in progress, blocked, locally tested or integration accepted. Preserve superseded decisions and link corrective entries.
