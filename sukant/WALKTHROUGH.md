# Sukant — Team Walkthrough & Progress Guide

> **Status:** Planning & onboarding complete (no application code built yet)  
> **Baseline:** `main` @ `b17961c` · **Last Updated:** 2026-12-21  
> **Owner:** Sukant (Frontend, Reports, Exports & Evaluation)  
> **Purpose:** A living, plain-language guide so Pushkar, Yash, Soham, and any reviewer can quickly see **what we are building, why, how it works, how it connects to the rest of CONDUIT, and where we currently stand.**

---

## 1. Quick Context: What CONDUIT Is

**CONDUIT** (*Find the Flaw. Understand the Exposure. Prove the Fix.*) is an autonomous multi-agent security investigation and remediation platform.

It is important to separate what **already exists** from what is **planned**:

- **Existing (implemented today):** A repository-based remediation engine.
  - `viewr/` — React 18 + TypeScript + Vite frontend (with Three.js/R3F/Drei/GSAP visuals, SSE live updates, polling fallback, Vitest + Testing Library).
  - `orchestr/` — FastAPI + Python backend running Semgrep **Scanner** → LLM **Coder** → independent **Reviewer** → **Tester** (patch integrity, syntax, Semgrep rescan, tests, up to 6 attempts) → local patch or `conduit/*` branch / optional PR. Supports in-memory mode and optional PostgreSQL + Redis/`arq` worker mode.
- **Proposed extensions (being planned/built now):**
  - Authorized, **read-only** Linux deployment inspection (OS/services, ports/interfaces/firewall, reverse proxy, rate limiting, DNS, containers).
  - Explicit stateful **LangGraph** orchestration across 7 roles (`repo_analyzer`, `scanner`, `inspector`, `infra_analyzer`, `coder`, `reviewer`, `tester`).
  - Strict evidence-backed verification, versioned **Contract 1.0.0**, four reader reports, and an evaluation dashboard.

> **Important:** The documentation in `docs/CONDUIT_Documentation/` mixes current behavior and proposed architecture. Always treat `TEAM_IMPLEMENTATION_OVERVIEW.md` and `sukant/INTEGRATION_GUIDE.md` as the source of truth for resolved conflicts and Contract 1.0.0.

---

## 2. Ground Rules & File Ownership

We follow the **one CONDUIT application** preservation policy on `main`:

| Area | Rule |
|---|---|
| `sukant/` | **Independent writes.** All new components, adapters, pure report/metric logic, fixtures, and isolated tests live here during development. |
| `viewr/`, `orchestr/`, `agent/`, `docs/`, root configs, locks, migrations, CI | **Protected.** Read-only for Sukant. All production wiring is coordinated through **Pushkar** after independent tests and review. |
| `pushkar/`, `yash/`, `soham/` | Owned by teammates; do not edit without permission. |
| Git workflow | Single `main` branch. Pull with `git pull --ff-only origin main`, claim push slot, stage **individual owned paths only** (no `git add .`), never force-push or commit secrets/`node_modules`/`.env`. |

**What we are NOT building:**
- No second React/Vite app, no second router, no second API client, no second auth/SSE transport, no production server, and no client-side authority for verification.

---

## 3. Team Roles & Our Handoffs

```text
Pushkar (P01–P12): Contracts, LangGraph, backend safety, verification, manual delivery, integration
Yash    (Y01–Y08): Pinned repo context, static analyzers, normalized evidence, coverage, rescans
Soham   (S01–S09): Outbound read-only agent, enrollment, broker, 6-domain evidence, inert host proposals
Sukant  (U01–U08): Console extensions, event reducer, target UI, reports, exports, evaluation dashboard
```

### What Sukant Needs From Teammates
- **From Pushkar:** Masked run snapshots, SSE event sequences, review/check mappings, and approval conflict responses (Contract 1.0.0).
- **From Yash & Soham:** Independently labeled benign, vulnerable, and unsupported fixtures (`Y06`/`Y08` and `S01`/`S07`/`S09`).

### What Sukant Delivers Back
- Pure, isolated React components, view adapters, and strict TypeScript types.
- Pure report projections (`Executive Security Summary`, `Repository Security Report`, `Infrastructure Security Report`, `Remediation and Verification Report` + chronological `execution_history` appendix) and golden JSON/Markdown export examples for backend parity.
- Pure evaluation metric calculations and dashboard.
- Reproducible test evidence and a clear source → production integration map for Pushkar.

---

## 4. What We Have to Do (U01 → U08)

| # | Task | Roadmap | Proposed Files (in `sukant/`) | Depends On | Done When (Acceptance Gate) |
|---|---|---|---|---|---|
| **U01** | Contract & identity adapters | 01, 04 | `console/contracts.ts`, `console/session.ts`, `fixtures/legacy.json`, `tests/U01.test.tsx` | Contract 1.0.0 | Account switch discards stale data; unknown major schema blocks actions; legacy history cannot authorize delivery; tests moving away from auto-PR. |
| **U02** | Bound approval interaction | 05 | `console/ApprovalPanel.tsx`, `console/intent.ts`, `tests/U02.test.tsx` | U01 | Displays base SHA, `artifact_digest`, branch/PR choice; manual intent only for current candidate; changed base triggers conflict + refresh (no replay); past attempts cannot be accepted. |
| **U03** | Event reducer & live board | 06 | `console/events.ts`, `console/PipelineStatus.tsx`, `tests/U03.test.tsx` | U01 | Tracks `seq` per run, replays gaps, reconciles silent streams; renders 7 agents + controls; cancellation stays pending until confirmed; C4/reconnect/late updates never regress state. |
| **U04** | Authorized target UI | 11–15 | `console/TargetManagerModal.tsx`, `console/TargetSelector.tsx`, `tests/U04.test.tsx` | U01, S01 fixture | Owner enrollment, one-use setup, heartbeat, rotation, revocation; `read_only` only; defaults to code-only; guest/demo blocked; C1 sends no `target_id`. |
| **U05** | Findings & proposals | 13–15 | `console/EvidencePanel.tsx`, `console/InspectionFeed.tsx`, `console/VerificationTable.tsx`, `tests/U05.test.tsx` | U02–U04, Y06/S07 fixtures | Repo context, coverage, masked observations, reviewer verdicts, per-finding checks, inert host instructions; all 5 check states render as text; no host apply button; C2 & C3 expose gaps and evidence links. |
| **U06** | Reports & exports | 15 | `console/reports.ts`, `console/ReportsDrawer.tsx`, `fixtures/report.json`, `tests/U06.test.tsx` | U05 | 4 reader projections + `execution_history` appendix; escaped Markdown & JSON downloads; counts match across JSON/MD/UI; stale cross-account exports denied; missing-evidence warnings preserved. |
| **U07** | Accessible console & optional 3D scene | 16 | `console/accessibility.test.tsx`, `console/SceneAdapter.tsx`, `tests/U07.test.tsx` | U06 | Keyboard-only flow, focus return, responsive tables, status text; no-WebGL and reduced-motion users can finish every action; 3D scene matches board events or records explicit deferral. |
| **U08** | Evaluation dashboard | 17 | `console/metrics.ts`, `console/EvaluationDashboard.tsx`, `fixtures/outcomes.json`, `tests/U08.test.tsx` | U06, Y08 & S09 labels | TP/FP/TN/FN, precision, recall, verification share, regressions, unsupported coverage, attempts/duration per finding with denominators; empty denominators show `unavailable`; **any falsely verified case fails the gate**. |

---

## 5. How We Will Build & Test It

### Isolated Harness Strategy (No Duplicate App)
Once implementation is approved, we keep `console/`, `tests/`, `fixtures/`, `vitest.config.ts`, and `tsconfig.json` inside `sukant/`, and **reuse `viewr/node_modules`** via test-only aliases and TypeScript path mappings:
- Stack: Node 22, React 18, TypeScript 5 (strict), Vite 5, Vitest 2, jsdom 25, Testing Library.
- No copied `package.json`/lockfile, no HTML entry point, no live API or credentials — memory/mock transports only.

### Planned Commands (run from `sukant/` in PowerShell)
```powershell
..\viewr\node_modules\.bin\vitest.cmd run tests/scenarios.test.tsx --config vitest.config.ts
..\viewr\node_modules\.bin\vitest.cmd run --config vitest.config.ts
..\viewr\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json
```

### Shared Contract Scenarios to Verify (C1–C4)
- **C1 (Code-only, clean):** No `target_id`, complete coverage, zero findings → no inspector, coder, or delivery.
- **C2 (Authorized target, disconnect):** `target-a` (`read_only`), zero code findings, 1 masked observation, disconnect on follow-up → show gap, no host action.
- **C3 (Partial verification):** Approved candidate `d1` with 1 required check passed + 1 missing → remains `unresolved`, no push, identical outcome in DOM, JSON, and Markdown.
- **C4 (Out-of-order + cancel):** Replay seq 2, drop 3, receive 4 after cancel → reconcile via fetch, no duplicate effects, no resumed work.

### Key Non-Negotiables
- Never display credentials/tokens in URLs, logs, storage, replay events, or reports.
- Keep `passed`, `failed`, `skipped`, `not_performed`, and `inconclusive` strictly distinct (never infer verification from color or stage completion).
- Never replace missing metrics/denominators with `0` — show `unavailable`.
- Always block action on stale attempts, unknown schema major version, inactive/revoked targets, or missing proof.

---

## 6. Production Integration Map (Coordinated With Pushkar)

When independent tasks pass review and tests, Pushkar wires them into existing surfaces:

| Existing Production Surface | Sukant Module(s) | Coordinated Behavior |
|---|---|---|
| `viewr/src/App.tsx`, `viewr/src/lib/api.ts` | `session.ts`, `contracts.ts`, `events.ts` | Credentialed `GET /api/me`, `GET /api/runs/{id}/events`, reconciliation via `GET /api/runs/{id}`, abort old streams on account switch. |
| `ScannerHero.tsx`, `RepoExplorerModal.tsx` | `TargetSelector.tsx`, `TargetManagerModal.tsx` | Keep `repo_url` and `ref`; pass optional `target_id` only when explicitly selected; send `auto_pr=false` during migration. |
| `PipelineBoard.tsx`, `RunHistoryPanel.tsx` | `PipelineStatus.tsx`, `InspectionFeed.tsx` | Live lifecycle events + confirmed cancellation after `POST /api/runs/{id}/cancel`. |
| `RemediationWorkspace.tsx` | `EvidencePanel.tsx`, `VerificationTable.tsx`, `ApprovalPanel.tsx`, `ReportsDrawer.tsx` | Bound approval for visible candidate; `GET /api/runs/{id}/report` JSON/Markdown negotiation (aligned with `orchestr/app/api/runs.py::report`). |
| Existing console + optional `scenes/PipelineScene.tsx` | `EvaluationDashboard.tsx`, `SceneAdapter.tsx` | Authorized evaluation view separate from live runs; optional event-driven 3D after 2D parity. |

---

## 7. Live Progress Log

> **How to read this:** Every time we inspect, plan, implement, test, or block on something, we append a dated entry here (alongside formal entries in `IMPLEMENTATION_LOG.md`).

### 2026-12-21 — Onboarding & Walkthrough Created
- **Stage:** Planning / Documentation only (no code or harness files created).
- **What we did:**
  - Read all 7 project documentation files in `docs/CONDUIT_Documentation/`.
  - Read all 8 assignment files in `sukant/` and the team coordination doc `TEAM_IMPLEMENTATION_OVERVIEW.md`.
  - Created this `WALKTHROUGH.md` to give teammates a single, scannable view of Sukant's scope, architecture, handoffs, and progress.
- **Next step (pending user go-ahead):**
  - Inspect existing `viewr/src/` components and tests (`App.tsx`, `lib/api.ts`, `ScannerHero.tsx`, `PipelineBoard.tsx`, `RunHistoryPanel.tsx`, `RemediationWorkspace.tsx`, `__tests__/components.test.tsx`).
  - Confirm Contract 1.0.0 details / fixture expectations with Pushkar, Yash, and Soham.
  - Set up the isolated Vitest/TS harness inside `sukant/` and begin **U01** (`contracts.ts`, `session.ts`, `fixtures/legacy.json`, `tests/U01.test.tsx`).
- **Blockers / Open Questions:**
  - Waiting on user approval before starting implementation.
  - Pending upstream fixtures: Pushkar (masked snapshots, SSE sequences, review/check mappings, approval conflict responses), Yash/Soham (labeled benign, vulnerable, and unsupported fixtures).

### 2026-12-22 — Isolated Harness + U01 Complete (Locally Tested)
- **Stage:** `locally tested` (mock/unit level; not yet wired into `viewr/`).
- **Branch note:** Team agreed to work on individual branches first; active branch is `sukant`.
- **What we did:**
  - Inspected `viewr/tsconfig.json`, `viewr/vite.config.ts`, `viewr/src/lib/api.ts`, `viewr/src/App.tsx`, and `viewr/src/__tests__/components.test.tsx` (read-only).
  - Installed `viewr/node_modules` from the existing `viewr/package-lock.json` via `npm.cmd ci --prefix viewr` (no dependency files modified).
  - Created isolated test harness inside `sukant/`: `vitest.config.ts` and `tsconfig.json` reusing `viewr/node_modules`.
  - Built **U01**:
    - `sukant/console/contracts.ts` — Contract `1.0.0` types, schema version compatibility check (blocks unknown major), token redaction, `mapLegacyRun()` (`scanning` → `scanning_app`, `unavailable` → `not_performed`, legacy evidence marked, historical delivery disabled), and `evaluateActionGate()`.
    - `sukant/console/session.ts` — `SessionStateManager` (clears credentials/CSRF/attempt/history/approvals/stream results & aborts subscriptions on account switch/logout; discards late async responses), `resolveAutoPrSetting()` (forces `auto_pr=false` during migration), and `evaluateCsrfRecovery()` (blocks retrying denied approvals as guest).
    - `sukant/fixtures/legacy.json` — synthetic legacy run fixture.
    - `sukant/tests/U01.test.tsx` — 7 unit tests covering every U01 gate.
- **Verification:**
  - `..\viewr\node_modules\.bin\vitest.cmd run --config vitest.config.ts` → **1 file passed, 7/7 tests passed** (exit 0).
  - `..\viewr\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json` → **0 errors** (exit 0).
- **Next step:** Start **U02** (Bound approval interaction: `console/ApprovalPanel.tsx`, `console/intent.ts`, `tests/U02.test.tsx`) or **U03** (Event reducer & live 7-agent board).
- **Blockers / Notes:** Local Node version is `v26.12.0` (docs specify Node 22). Waiting on teammate fixtures for upstream integration (`S01`, `Y06`/`Y08`, `S07`/`S09`, Pushkar SSE/approval conflict samples).

### 2026-12-22 — U02 Complete + Dev-Only Interactive Sandbox
- **Stage:** `locally tested` (mock/unit level + dev-only visual sandbox; not wired into `viewr/`).
- **What we did:**
  - Built **U02**:
    - `sukant/console/intent.ts` — pure candidate eligibility, bound payload builder (`confirm: true`, `action`, `commit_sha`, `diff_hash`), compatibility bindings (`/approve` & `/approval`), and conflict/denial outcome interpreter (`replayAllowed: false`).
    - `sukant/console/ApprovalPanel.tsx` — accessible React panel showing reviewed base SHA, artifact digest, schema version, distinct Remote Delivery (`pr`/`branch`) vs Local/Discard (`local`/`discard`) sections, read-only past attempts (no acceptance buttons), and conflict refresh without replay.
    - `sukant/tests/U02.test.tsx` — 6 tests covering all U02 gates.
  - Added **dev/test-only interactive sandbox** (`sukant/preview/index.html`, `sukant/preview/main.tsx`, `sukant/preview/vite.config.ts`) so the team can click through U01 + U02 visually with mock buttons on `http://localhost:5174/`. This is strictly test-only and NOT a second production app.
- **Verification:**
  - `..\viewr\node_modules\.bin\vitest.cmd run --config vitest.config.ts` → **2 files passed, 13/13 tests passed** (exit 0).
- **Next step:** Start **U03** (Event reducer & live 7-agent board: `console/events.ts`, `console/PipelineStatus.tsx`, `tests/U03.test.tsx`) and plug it into the sandbox!

### 2026-12-22 — Browser QA Pass on U01 + U02 (Real Bug Caught & Fixed!)
- **What we tested:** Live interactive verification in Chrome on `http://localhost:5174/`.
- **Bugs caught & fixed:**
  1. `ApprovalPanel.tsx`: A `409 Conflict` calling `onRefresh()` changed `baseSha` and accidentally wiped out the `Conflict — Refreshing (Not Replayed)` banner + `request_id` immediately. Fixed with `preserveConflictBannerRef` so the banner stays visible after refresh while confirmation resets and approval is **not** replayed.
  2. `preview/main.tsx`: Fixed React `border` / `borderColor` shorthand conflict warning and separated `Sign in as Alice (with data)` from `Switch to Bob (clean)` so account clearing is unmistakable.
  3. `ApprovalPanel.tsx`: Added `id` / `name` attributes to form inputs (0 DevTools form issues).
- **Result:** **ALL U01 + U02 browser checks PASSED**, Vitest **13/13 passed**, `tsc` **0 errors**.

### 2026-12-22 — U03 Complete (Vitest + tsc + Live Chrome QA Passed)
- **Stage:** `locally tested` (mock/unit + live Chrome QA; not yet wired into `viewr/`).
- **What we built:**
  - `sukant/console/events.ts` — pure sequence-aware reducer (`applyPipelineEvent`, `requestCancellation`, `detectSilentStream`, `reconcileFromSnapshot`) covering deduplication, gap detection, non-regression on out-of-order/late updates, pending/confirmed cancellation, and terminal lock.
  - `sukant/console/PipelineStatus.tsx` — live 7-agent board (`repo_analyzer`, `scanner`, `inspector`, `infra_analyzer`, `coder`, `reviewer`, `tester`) with distinct text labels (`unvisited`, `queued`, `running`, `completed`, `incomplete`, `unavailable`, `failed`, `skipped`, `cancelled`), stream health badge, gap warning banner, `Reconcile Now`, and pending/confirmed cancellation banners.
  - `sukant/tests/U03.test.tsx` — 5 unit/component tests covering **C4**, dedup, gap detection, silent stream, and pending cancellation.
  - Wired **U03** into `sukant/preview/main.tsx` for visual verification.
- **Browser QA quirk caught & fixed:** Sandbox `Reconcile Now` mock previously hardcoded `last_seq: Math.max(prev.last_seq, 5)`, jumping mid-stream from 2 → 5. Fixed to preserve `prev.last_seq`.
- **Verification:** Vitest **3/3 files, 18/18 tests passed** · `tsc` **0 errors** · All 9 Chrome QA checks **PASS** (0 React console errors/warnings).
- **Next step:** Start **U04** (Authorized target UI: `TargetManagerModal.tsx`, `TargetSelector.tsx`, `tests/U04.test.tsx`).

### 2026-12-22 — U04 Complete (Vitest + tsc + Live Chrome QA Passed)
- **Stage:** `locally tested` (mock/unit + live Chrome QA; not yet wired into `viewr/`).
- **What we built:**
  - `sukant/fixtures/s01_targets.json` — synthetic `S01` targets (`target-a` active, `target-pending`, `target-revoked`).
  - `sukant/console/TargetSelector.tsx` — code-only default (**C1** omits `target_id`), `read_only`-only selectable list, guest/demo block, auto-clear on target revocation, preserves `repo_url` and `ref`.
  - `sukant/console/TargetManagerModal.tsx` — owner-only enrollment with locked `read_only` mode, ephemeral one-use setup token (cleared on close), heartbeat, token rotation, and revocation.
  - `sukant/tests/U04.test.tsx` — 4 tests covering all U04 gates.
  - Plugged **U04** into `sukant/preview/main.tsx`.
- **Verification:** Vitest **4/4 files, 22/22 tests passed** · `tsc` **0 errors** · All **7/7** Chrome QA checks **PASS** (0 React console errors/warnings).
- **Next step:** Start **U05** (Findings, evidence, checks & inert host proposals: `EvidencePanel.tsx`, `InspectionFeed.tsx`, `VerificationTable.tsx`, `tests/U05.test.tsx`).

### 2026-12-22 — U05–U08 Complete + Full U01–U08 End-to-End QA Passed!
- **Stage:** `locally tested` across ALL **U01–U08** tasks (Vitest + `tsc` + **C1–C4** scenario suite + live Chrome QA across every section; not yet wired into `viewr/`).
- **What we built (via parallel swarm inside `sukant/`):**
  - **U05:** `fixtures/u05_evidence.json`, `console/EvidencePanel.tsx`, `console/InspectionFeed.tsx`, `console/VerificationTable.tsx`, `tests/U05.test.tsx` (all 5 check states as text, no host apply button, copy/download bound to active attempt, **C2** disconnect gap, **C3** `unresolved` warning).
  - **U06:** `fixtures/report.json`, `console/reports.ts`, `console/ReportsDrawer.tsx`, `tests/U06.test.tsx` (4 reader reports + `execution_history` appendix, escaped Markdown & JSON exports, exact count parity across DOM/JSON/MD, cross-account & stale session export denial).
  - **U07:** `console/SceneAdapter.tsx`, `console/accessibility.test.tsx`, `tests/U07.test.tsx` (1-to-1 board-to-scene node adapter, accessible 2D fallback on no-WebGL/reduced-motion, explicit `SCENE_DEFERRAL_RECORD`).
  - **U08:** `fixtures/outcomes.json`, `console/metrics.ts`, `console/EvaluationDashboard.tsx`, `tests/U08.test.tsx` (hand-calculated TP/FP/TN/FN + ratios with denominators, `unavailable` empty state, false-verification fails gate regardless of averages).
  - **Integration & E2E:** Updated `preview/main.tsx` to render all **U01–U08** interactively, and added `tests/scenarios.test.tsx` covering **C1–C4** and cross-cutting session/eval checks.
- **Verification:**
  - **Vitest:** **10/10 files passed, 54/54 tests passed** (exit `0`).
  - **TypeScript:** `tsc --noEmit -p tsconfig.json` → **0 errors** (exit `0`).
  - **Live Chrome QA (`http://localhost:5174/`):** **10/10 sections (U01 → U08) PASSED** — **0** React errors, **0** React warnings, **0** `border`/`borderColor` warnings, **0** form `id`/`name` issues.
- **Next step:** Ready for Pushkar handoff / coordinated integration into `viewr/` & `orchestr/` (and swapping mock fixtures for real backend/Yash/Soham fixtures once ready).
