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

## 2026-12-22 · U01 · Contract and identity adapters (branch: sukant)

**Status** — `locally tested` (no production files edited; no backend integration yet).

**Branch note** — Team agreed to work on individual branches first; local work is on branch `sukant`.

**Inspected baseline (read-only)** — `viewr/tsconfig.json`, `viewr/vite.config.ts`, `viewr/src/lib/api.ts`, `viewr/src/App.tsx`, `viewr/src/__tests__/components.test.tsx`. Confirmed existing `viewr` uses `scanning` state, `unavailable` check status, credentialed SSE with polling fallback, `csrf` auto-recovery that falls back to `/auth/guest` on 403 POST, and no identity-generation guard on late fetches.

**Proposed reuse → production mapping** — `sukant/console/contracts.ts` and `sukant/console/session.ts` will integrate into `viewr/src/lib/api.ts` and `viewr/src/App.tsx` under Pushkar’s coordination.

**Files added (all inside `sukant/`)** — `vitest.config.ts`, `tsconfig.json`, `console/contracts.ts`, `console/session.ts`, `fixtures/legacy.json`, `tests/U01.test.tsx`, `TODO.md`, `WALKTHROUGH.md`.

**Contract version** — `1.0.0` (no breaking changes proposed).

**Verification commands (run from `sukant/`)**
- `..\viewr\node_modules\.bin\vitest.cmd run --config vitest.config.ts` → exit `0`, `1 passed (1)`, `7 passed (7)` (Vitest v2.1.9, jsdom, Node `v26.12.0`).
- `..\viewr\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json` → exit `0`, no errors.

**Notes / blockers** — `vitest.config.ts` uses plain `export default` and is excluded from `tsconfig.json` because `@types/node` is not in `viewr/node_modules`. Local Node is `v26.12.0` vs documented Node 22. Still pending real teammate fixtures (Pushkar snapshots/SSE/approval conflict responses; Yash & Soham fixtures).

**Next owner / item** — Sukant · U02 (Bound approval interaction) and U03 (Event reducer and live board).

## 2026-12-22 · U02 · Bound approval interaction + test-only sandbox (branch: sukant)

**Status** — `locally tested` (no production files edited).

**Files added (all inside `sukant/`)** — `console/intent.ts`, `console/ApprovalPanel.tsx`, `tests/U02.test.tsx`, `preview/vite.config.ts`, `preview/index.html`, `preview/main.tsx`.

**Proposed reuse → production mapping** — `console/ApprovalPanel.tsx` and `console/intent.ts` will extend `viewr/src/components/RemediationWorkspace.tsx` and `viewr/src/lib/api.ts::approve` under Pushkar’s coordination. `preview/` is strictly a local dev/test sandbox and must not be shipped.

**Verification** — Vitest `2 passed (2)`, `13 passed (13)` (exit `0`).

**Next owner / item** — Sukant · U03 (Event reducer and live board).

## 2026-12-22 · U01 + U02 · Browser QA verification & conflict banner fix

**Status** — `locally tested` (automated Vitest + `tsc` + manual Chrome browser QA passed).

**Bug fixed** — `console/ApprovalPanel.tsx` previously cleared its `statusMessage` whenever `candidate.baseSha` updated, which hid the `Conflict — Refreshing (Not Replayed)` alert right after `onRefresh()`. Added `preserveConflictBannerRef` so the conflict message and `request_id` persist across the conflict-triggered refresh. Also added `id`/`name` attributes to inputs and fixed `border`/`borderColor` shorthand mixing in `preview/main.tsx` plus added clean `Switch to Bob (clean)` behavior.

**Verification**
- Vitest: `2 passed (2)`, `13 passed (13)` (exit `0`).
- `tsc --noEmit`: exit `0`.
- Chrome QA on `http://localhost:5174/`: all U01 + U02 checks **PASS**; 0 React `border`/`borderColor` warnings; 0 form field `id`/`name` issues.

## 2026-12-22 · U03 · Event reducer and live 7-agent board (branch: sukant)

**Status** — `locally tested` (Vitest + `tsc` + live Chrome browser QA passed).

**Files added (all inside `sukant/`)** — `console/events.ts`, `console/PipelineStatus.tsx`, `tests/U03.test.tsx`. Updated `preview/main.tsx` with interactive U03 controls.

**Proposed reuse → production mapping** — `console/events.ts` and `console/PipelineStatus.tsx` will extend `viewr/src/App.tsx`, `viewr/src/lib/api.ts`, `viewr/src/components/PipelineBoard.tsx`, and `RunHistoryPanel.tsx` under Pushkar’s coordination.

**Browser QA finding fixed** — Sandbox `Reconcile Now` / `Reconcile Snapshot` mock previously hardcoded `last_seq: Math.max(prev.last_seq, 5)`, causing a sequential step-through from seq 2 to reject seq 4 as out-of-order. Changed to `last_seq: prev.last_seq`.

**Verification**
- Vitest: `3 passed (3)`, `18 passed (18)` (exit `0`).
- `tsc --noEmit`: exit `0`.
- Chrome QA on `http://localhost:5174/`: all 9 U03 checks **PASS** (C4, dedup, gap detection, silent stream, pending & confirmed cancellation, late event discard, 0 React warnings/errors).

**Next owner / item** — Sukant · U04 (Authorized target UI).

## 2026-12-22 · U04 · Authorized target UI (branch: sukant)

**Status** — `locally tested` (Vitest + `tsc` + live Chrome browser QA passed).

**Files added (all inside `sukant/`)** — `fixtures/s01_targets.json`, `console/TargetSelector.tsx`, `console/TargetManagerModal.tsx`, `tests/U04.test.tsx`. Updated `preview/main.tsx` with interactive U04 controls.

**Proposed reuse → production mapping** — `console/TargetSelector.tsx` and `console/TargetManagerModal.tsx` will integrate into `viewr/src/components/ScannerHero.tsx` and `RepoExplorerModal.tsx` under Pushkar’s coordination.

**Verification**
- Vitest: `4 passed (4)`, `22 passed (22)` (exit `0`).
- `tsc --noEmit`: exit `0`.
- Chrome QA on `http://localhost:5174/`: all **7/7** U04 checks **PASS** (C1 omits `target_id`, only active `read_only` selectable, guest & demo blocked, owner register/one-use token cleared on close/heartbeat/rotate/revoke, revoke clears pending selection, 0 React warnings/errors).

**Next owner / item** — Sukant · U05 (Findings, evidence & proposals).

## 2026-12-22 · U05–U08 + Full U01–U08 End-to-End QA (branch: sukant)

**Status** — `locally tested` (all independent modules U01–U08 complete; no production files in `viewr/` or `orchestr/` modified).

**Files added (all inside `sukant/`)**
- U05: `fixtures/u05_evidence.json`, `console/EvidencePanel.tsx`, `console/InspectionFeed.tsx`, `console/VerificationTable.tsx`, `tests/U05.test.tsx`
- U06: `fixtures/report.json`, `console/reports.ts`, `console/ReportsDrawer.tsx`, `tests/U06.test.tsx`
- U07: `console/SceneAdapter.tsx`, `console/accessibility.test.tsx`, `tests/U07.test.tsx`
- U08: `fixtures/outcomes.json`, `console/metrics.ts`, `console/EvaluationDashboard.tsx`, `tests/U08.test.tsx`
- Integration & scenarios: updated `preview/main.tsx` (U01–U08 sandbox), added `tests/scenarios.test.tsx` (C1–C4 + cross-cutting suites).

**Verification commands (run from `sukant/`)**
- `..\viewr\node_modules\.bin\vitest.cmd run --config vitest.config.ts` → exit `0`, **`10 passed (10)`**, **`54 passed (54)`**.
- `..\viewr\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json` → exit `0`, 0 errors.
- Live Chrome QA across **U01 → U08** on `http://localhost:5174/` → **10/10 sections PASS**, **0** React errors/warnings, **0** `border`/`borderColor` warnings, **0** form `id`/`name` issues.

**Pending before release acceptance** — Pushkar-coordinated integration into `viewr/` and `orchestr/app/api/runs.py::report`, plus replacing mock fixtures with real upstream snapshots/SSE sequences/labels from Pushkar, Yash, and Soham and rerunning in memory and PostgreSQL/Redis worker modes.
