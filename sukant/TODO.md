# Sukant — Complete To-Do List (Simple & Exhaustive)

> **Status:** Planning only — nothing built yet  
> **Rule:** Keep language simple, skip nothing. Check items off `[x]` only when backed by real test evidence.  
> **Related:** [WALKTHROUGH.md](WALKTHROUGH.md) · [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) · [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) · [IMPLEMENTATION_LOG.md](IMPLEMENTATION_LOG.md)

---

## 0. Before Writing Any Code (Preservation & Setup Gate)

- [x] Get user approval to move from planning into coding.
- [x] Confirm git branch decision (team working on individual branches first; currently on `sukant`).
- [x] Read and inspect existing `viewr/src/` files so we reuse instead of rebuilding:
  - [x] `viewr/src/App.tsx` (identity, 15 recent runs, credentialed SSE, polling)
  - [x] `viewr/src/lib/api.ts` (session CSRF and API calls)
  - [ ] `viewr/src/components/ScannerHero.tsx`
  - [ ] `viewr/src/components/RepoExplorerModal.tsx`
  - [ ] `viewr/src/components/PipelineBoard.tsx`
  - [ ] `viewr/src/components/RunHistoryPanel.tsx`
  - [ ] `viewr/src/components/RemediationWorkspace.tsx`
  - [ ] `viewr/src/components/TokenModal.tsx`
  - [ ] `viewr/src/sections/Landing.tsx` (dormant, binds scroll to scene)
  - [ ] `viewr/src/scenes/PipelineScene.tsx`
  - [ ] `viewr/src/hooks/useCapabilities.ts` (checks motion and WebGL)
  - [x] `viewr/src/__tests__/components.test.tsx` (existing interaction tests to preserve)
- [ ] Inspect `orchestr/app/services/orchestrator.py::report` and `orchestr/app/api/runs.py` (read-only) to understand current legacy report format.
- [x] Log in `IMPLEMENTATION_LOG.md`: inspected git revision, current behavior, exact symbols to reuse, real gaps (A6, A15–A18), and proposed source → production mapping.
- [ ] Confirm cross-team handoffs (use reviewed mock fixtures locally while waiting):
  - [ ] Ask **Pushkar** for: masked snapshots, SSE sequences, review/check mappings, and approval conflict responses.
  - [ ] Ask **Yash & Soham** for: labeled benign, vulnerable, and unsupported fixtures (`Y06`/`Y08`, `S01`/`S07`/`S09`).
- [ ] Double-check rules we will never break:
  - [ ] Edit **only** inside `sukant/` (`viewr/`, `orchestr/`, `agent/`, `docs/`, root configs, locks, migrations, CI, and teammate folders are read-only).
  - [ ] Do **not** build a second React/Vite app, router, API client, auth flow, SSE transport, HTML entry point, or production server.
  - [ ] Do **not** copy `viewr/package.json` or lockfile or install new graphics/root dependencies without Pushkar's approval.
  - [ ] Keep all verification/policy authority on the backend (client never decides if a fix is verified).

---

## 1. Local Test Harness Setup (Inside `sukant/` Only)

- [x] Verify existing `viewr/node_modules` installed from lockfile (React 18, TypeScript 5, Vite 5, Vitest 2, jsdom 25, Testing Library). Note: local Node is `v26.12.0` (docs target Node 22).
- [x] Create `sukant/vitest.config.ts` reusing `viewr/node_modules` via test-only aliases (caches/root inside `sukant/`, jsdom environment).
- [x] Create `sukant/tsconfig.json` with strict TypeScript and path mappings to `viewr/node_modules`.
- [x] Use mock/memory transports only — no live API, no real credentials.
- [ ] Verify these 3 commands work from `sukant/` in PowerShell (as tests are added):
  - [ ] `..\viewr\node_modules\.bin\vitest.cmd run tests/scenarios.test.tsx --config vitest.config.ts`
  - [x] `..\viewr\node_modules\.bin\vitest.cmd run --config vitest.config.ts`
  - [x] `..\viewr\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json`

---

## 2. U01 — Contract & Identity Adapters (Roadmap 01 & 04)

**Depends on:** Contract 1.0.0  
**Files:** `console/contracts.ts`, `console/session.ts`, `fixtures/legacy.json`, `tests/U01.test.tsx`

- [x] Define strict TypeScript types matching **Contract 1.0.0** (UTF-8 JSON, `snake_case`, UTC RFC 3339 timestamps, `schema_version="1.0.0"`, `run_id`):
  - [x] `AgentInput`, `RepoContext`, `Operation`, `Policy`, `AgentOutput`
  - [x] 7 agent IDs: `repo_analyzer`, `scanner`, `inspector`, `infra_analyzer`, `coder`, `reviewer`, `tester`
  - [x] Agent statuses: `completed`, `incomplete`, `unavailable`, `failed`, `skipped`, `cancelled` (plus `queued`, `running` for lifecycle events)
  - [x] `Coverage` statuses: `completed`, `incomplete`, `unavailable`, `failed`, `skipped` (require `reason` for every gap; unknown counts stay absent)
  - [x] `EvidenceRef`, `Observation`, `Finding` (`observed` / `suspected` / `confirmed` / `unresolved` / `fixed_verified`, independent severity & confidence)
  - [x] `Error` / `Warning` (typed, redacted, `retryable`, `request_id`)
  - [x] `Cancellation` (`requested`, `revision`, `requested_at?`, `reason?`)
  - [x] Pipeline/agent events (`seq`, `at`, `type`, `state`, `summary_redacted`, etc.)
  - [x] `Proposal` (`repo_patch` or inert `host_instruction`, `artifact_digest`)
  - [x] `Review` (`approved`, `changes_requested`, `rejected`)
  - [x] `Check` (5 distinct states: `passed`, `failed`, `skipped`, `not_performed`, `inconclusive`; legacy `unavailable` → `not_performed` with source reason)
  - [x] `ReportBundle` (`executive_summary`, `application_security`, `infrastructure_security`, `remediation`, `execution_history`)
- [x] Map legacy snapshots and evidence safely (`scanning` → `scanning_app` for display; string evidence marked legacy).
- [x] Disable historical approval on legacy records (legacy history cannot authorize delivery).
- [x] Handle schema versions safely: ignore unknown optional display fields only; **reject/block actions on unknown major versions**, unknown policy fields, operations, or verification values.
- [x] Handle identity & session changes:
  - [x] Clear transient credentials, tokens, selected attempt, history, approvals, and stream results on account switch/logout.
  - [x] Isolate/discard late responses from previous account or run.
  - [x] Test migration away from credential-driven auto-PR (`auto_pr=false`).
  - [x] Restrict CSRF recovery to safe cases only.
  - [x] Never retry a denied approval as a guest.
- [x] **Pass gate:** Account switch discards stale data; unknown major blocks actions; legacy history cannot authorize delivery. (`7/7` tests passed, `tsc` 0 errors)

---

## 3. U02 — Bound Approval Interaction (Roadmap 05)

**Depends on:** U01  
**Files:** `console/ApprovalPanel.tsx`, `console/intent.ts`, `tests/U02.test.tsx`

- [x] Show current reviewed `base_sha` (`commit_sha`), canonical `artifact_digest` (`diff_hash`), and chosen action (`branch` vs `PR`).
- [x] Keep **local** and **discard** choices clearly distinct from branch/PR publishing.
- [x] Submit explicit manual intent (`confirm=true`, `action`, `commit_sha`, `diff_hash`) **only** for the current candidate.
- [x] Hide/disable acceptance actions on past/stale attempts.
- [x] On changed base / conflict response: show error, trigger state refresh, and **do not auto-replay** the approval.
- [x] Block approval if schema is unknown, target is inactive, or proof is missing.
- [x] Keep compatibility notes for both `POST /approve` and proposed `/approval` spelling.
- [x] **Pass gate:** Changed base returns conflict and triggers refresh without replay; past attempts expose no acceptance action. (`6/6` tests passed)

---

## 4. U03 — Event Reducer & Live Board (Roadmap 06)

**Depends on:** U01  
**Files:** `console/events.ts`, `console/PipelineStatus.tsx`, `tests/U03.test.tsx`

- [x] Build pure sequence-aware reducer keyed by `run_id` and strictly increasing `seq`:
  - [x] Deduplicate repeated events.
  - [x] Detect missing sequence gaps and trigger replay/refetch (`GET /api/runs/{id}`).
  - [x] Ignore late/out-of-order updates that would regress state.
- [x] Handle silent/idle SSE streams with reconciliation/polling fallback.
- [x] Render all 7 agents plus lifecycle controls (`queued` → `cloning` → `analyzing_repo` → `scanning_app` → optional `inspecting_infra` ↔ `analyzing_infra` → `patching` → `reviewing` → `testing` → `awaiting_approval` → `completed` / `failed` / `rejected` / `cancelled`).
- [x] Show **pending cancellation** after cancel request until the authoritative terminal event arrives; discard late results after cancellation.
- [x] Keep failed, skipped, incomplete, or unvisited phases visually and textually distinct (never show them as successful).
- [x] **Pass gate:** **C4** (replay seq 2, drop 3, receive 4 after cancel), reconnect, and late updates do not regress state; failed/unvisited phases never appear successful. (`5/5` tests passed + Chrome QA passed)

---

## 5. U04 — Authorized Target UI (Roadmap 11–15)

**Depends on:** U01 and S01 fixture  
**Files:** `console/TargetManagerModal.tsx`, `console/TargetSelector.tsx`, `tests/U04.test.tsx`

- [x] Owner target management UI:
  - [x] Register target
  - [x] One-use setup
  - [x] Heartbeat / connectivity status
  - [x] Credential/token rotation
  - [x] Revocation
- [x] Deliberate per-run target selection:
  - [x] Default to **code-only** (no target selected).
  - [x] Offer `read_only` mode only.
  - [x] Block **guest** and **demo** users from selecting a target.
  - [x] Revoking a target immediately invalidates any pending selection.
  - [x] Ensure **C1** (code-only run) sends **no `target_id`**.
- [x] Preserve `repo_url` and `ref` handling alongside optional `target_id`.
- [x] **Pass gate:** Guest/demo cannot select; revoked targets invalidate pending selection; C1 sends no `target_id`. (`4/4` tests passed + Chrome QA passed)

---

## 6. U05 — Findings, Evidence & Proposals (Roadmap 13–15)

**Depends on:** U02–U04 and Y06/S07 fixtures  
**Files:** `console/EvidencePanel.tsx`, `console/InspectionFeed.tsx`, `console/VerificationTable.tsx`, `tests/U05.test.tsx`

- [x] Show repository context (languages, frameworks, manifests, entry points, routes, declared ports, configs, test roots).
- [x] Show coverage status and explicit reasons for every coverage gap (never equate zero findings with safety when coverage is incomplete).
- [x] Show masked infrastructure observations (`InspectionFeed`) and linked evidence refs.
- [x] Show findings with layer (`code` / `infrastructure`), severity, confidence (kept separate), affected resource, status, impact, and remediation direction.
- [x] Show patch attempts, independent reviewer verdicts (`approved`, `changes_requested`, `rejected`), and review issues.
- [x] Show per-finding check table (`VerificationTable`) rendering **all 5 check states as text**: `passed`, `failed`, `skipped`, `not_performed`, `inconclusive` (plus reasons for all non-passes).
- [x] Show host remediation proposals (`host_instruction`) as **inert, export-only** advice — **no host apply button**.
- [x] Bind copy and download actions strictly to the currently displayed attempt.
- [x] Verify **C2** (zero code findings + `target-a` observation + disconnect gap → shows gap, no host action) and **C3** (1 pass + 1 missing required check → stays `unresolved`, shows gap & evidence links).
- [x] **Pass gate:** All 5 check states render as text; no host apply action; C2 and C3 expose gaps and evidence links. (`5/5` tests passed + Chrome QA passed)

---

## 7. U06 — Reports & Exports (Roadmap 15)

**Depends on:** U05  
**Files:** `console/reports.ts`, `console/ReportsDrawer.tsx`, `fixtures/report.json`, `tests/U06.test.tsx`

- [x] Build pure projections from `ReportBundle` for all **4 reader views**:
  - [x] Executive Security Summary (`executive_summary`)
  - [x] Repository Security Report (`application_security`)
  - [x] Infrastructure Security Report (`infrastructure_security`)
  - [x] Remediation and Verification Report (`remediation`)
- [x] Preserve chronological `execution_history` as an exportable shared appendix.
- [x] Implement **JSON** download and properly **escaped Markdown** download.
- [x] Preserve missing-evidence warnings and coverage gaps in UI, JSON, and Markdown.
- [x] Ensure counts and **C3** outcomes match identically across DOM, JSON, and Markdown.
- [x] Use owner-authorized data only; **deny stale cross-account exports**.
- [x] Produce golden expected JSON/Markdown export examples for Pushkar's backend parity check (`orchestr/app/api/runs.py::report`).
- [x] **Pass gate:** JSON, Markdown, and visible counts match; stale cross-account exports are denied; missing-evidence warnings preserved. (`6/6` tests passed + Chrome QA passed)

---

## 8. U07 — Accessible Console & Optional 3D Scene (Roadmap 16)

**Depends on:** U06  
**Files:** `console/accessibility.test.tsx`, `console/SceneAdapter.tsx`, `tests/U07.test.tsx`

- [x] Verify responsive tables at narrow widths.
- [x] Verify accessible labels, readable status text, and live status announcements (no color-only meaning).
- [x] Verify full **keyboard-only** flow: enrollment, target selection, revoke, stale approval, and export — with proper focus return.
- [x] Verify complete **2D / no-WebGL / reduced-motion** path (users can finish every action).
- [x] Adapt optional `PipelineScene` via `SceneAdapter.tsx` to real board events **only after 2D parity** — OR record an explicit 3D deferral in the log.
- [x] **Pass gate:** No-WebGL and reduced-motion users complete all actions; scene events match board traces (or explicit 3D deferral recorded). (`9/9` tests passed + Chrome QA passed)

---

## 9. U08 — Evaluation Dashboard (Roadmap 17)

**Depends on:** U06, Y08 & S09 labeled fixtures  
**Files:** `console/metrics.ts`, `console/EvaluationDashboard.tsx`, `fixtures/outcomes.json`, `tests/U08.test.tsx`

- [x] Write pure metric functions using independently labeled fixtures (never invent zeros for missing data):
  - [x] True Positives (TP), False Positives (FP), True Negatives (TN), False Negatives (FN)
  - [x] Precision: `TP / (TP + FP)`
  - [x] Recall: `TP / (TP + FN)`
  - [x] False-positive rate: `FP / (FP + TN)`
  - [x] Verification share (with numerator & denominator)
  - [x] Regressions
  - [x] Unsupported coverage
  - [x] Attempts and duration per finding
  - [x] False verification count against independently adjudicated negative cases
- [x] Always display **both numerator and denominator**.
- [x] Show `unavailable` for empty denominators (never `0` or `NaN` or "passed").
- [x] Render evaluation dashboard separately from live run execution.
- [x] **Pass gate:** Hand-calculate a mixed fixture to confirm exact math; empty denominators show `unavailable`; **any falsely verified case fails the gate regardless of average**. (`6/6` tests passed + Chrome QA passed)

---

## 10. Cross-Cutting Acceptance Tests (All 4 Suites)

- [x] **Session suite:** Log out mid-run with delayed fetch, sign in as different user → no old token, attempt, history, approval, or stream data leaks.
- [x] **Interaction suite:** Keyboard-only enrollment, selection, revoke, stale approval, export at narrow widths; focus return; readable status text; reduced motion + no WebGL.
- [x] **Stream suite:** Duplicate, missing, and out-of-order events + silent heartbeat → poll/reconcile to committed state; cancel stays pending until confirmed.
- [x] **Evidence suite:** Compare **C3** across DOM, JSON, and Markdown; mixed outcomes stay partial; empty benchmark shows `unavailable`; known false verification fails gate.
- [x] **Scenario suite (`C1`–`C4`):** (`tests/scenarios.test.tsx` — `6/6` passed)
  - [x] C1 — Code-only, zero findings, complete coverage (no inspector/coder/delivery)
  - [x] C2 — `target-a` (`read_only`), zero code findings, 1 observation, disconnect gap (gap shown, no host action)
  - [x] C3 — Approved `d1`, 1 required pass + 1 missing (`unresolved`, no push, consistent across DOM/JSON/MD)
  - [x] C4 — Replay seq 2, drop 3, receive 4 after cancel (reconciled, no duplicate effects, no resumed work)
- [x] **Security checks across all modules:**
  - [x] No credentials/tokens in URLs, logs, persistent storage, replay events, or reports.
  - [x] Typed, redacted errors with `request_id` (no silent retry on denial, no invented evidence, no hidden coverage gap).
  - [x] Never infer verification from color, HTTP 200, or completed stage.
  - [x] Uninvoked stages marked uninvoked; unavailable environments marked untested.

---

## 11. Documentation, Handoff & Coordinated Integration (With Pushkar)

- [ ] Keep [WALKTHROUGH.md](WALKTHROUGH.md) updated after every milestone so teammates can follow progress.
- [ ] Record every task in [IMPLEMENTATION_LOG.md](IMPLEMENTATION_LOG.md) with: date, task ID, author, revision, files, contract version, setup changes, commands, exit status, expected vs actual, sanitized evidence location, blockers, and next owner (status: `planned` / `in progress` / `blocked` / `locally tested` / `integration accepted`).
- [ ] Note contract change proposals (if any) with producer, consumers, sample before/after, and migration tests — coordinate with all 4 owners before editing contract text.
- [ ] Deliver to Pushkar:
  - [ ] Tested `sukant/` modules + golden report exports + reproducible test evidence (clearly marking mocked vs real integration)
  - [ ] Exact source → production integration map (including dependencies, rollback, and negative tests):
    - [ ] `session.ts`, `contracts.ts`, `events.ts` → `viewr/src/App.tsx`, `viewr/src/lib/api.ts`
    - [ ] `TargetSelector.tsx`, `TargetManagerModal.tsx` → `ScannerHero.tsx`, `RepoExplorerModal.tsx`
    - [ ] `PipelineStatus.tsx`, `InspectionFeed.tsx` → `PipelineBoard.tsx`, `RunHistoryPanel.tsx`
    - [ ] `EvidencePanel.tsx`, `VerificationTable.tsx`, `ApprovalPanel.tsx`, `ReportsDrawer.tsx` → `RemediationWorkspace.tsx` + `orchestr/app/api/runs.py::report`
    - [ ] `EvaluationDashboard.tsx`, optional `SceneAdapter.tsx` → existing console + `viewr/src/scenes/PipelineScene.tsx`
- [ ] Wait for Pushkar to rerun existing `viewr/src/__tests__/components.test.tsx` + new suites in **both memory and separate-worker (PostgreSQL/Redis) modes**, including owner isolation, cancellation, missing evidence, and code-only manual-delivery regression.
- [ ] Do **not** mark any adapter "integration accepted" on fixture-only evidence.
- [ ] Push protocol: claim single push slot → stage **individual owned paths only** → inspect `git diff --cached --name-only` & staged diff → commit → `git pull --ff-only` → push → release slot (no force-push, no `git add .`, no secrets/env/deps).
