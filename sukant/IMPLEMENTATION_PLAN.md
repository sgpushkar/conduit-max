# Sukant’s implementation plan

## Reuse and integration gate

Extend `viewr/src/App.tsx` and `viewr/src/lib/api.ts` through props, callbacks and existing session, run and SSE helpers. Reuse `viewr/src/components/ScannerHero.tsx`, `PipelineBoard.tsx`, `RunHistoryPanel.tsx` and `RemediationWorkspace.tsx` for selection, progress, history and evidence. Map report projections to `orchestr/app/api/runs.py::report` through Pushkar. Do not scaffold a second app, API client, authentication flow or event transport. Preserve the interactions in `viewr/src/__tests__/components.test.tsx` and test new panels through the existing toolchain.

All proposed task paths are conditional on a documented gap. If an existing implementation covers the task, test and reuse it. Record the exact integration diff scope in the log. Follow the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy). Independent tests and review precede Pushkar-coordinated production wiring. Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works.

## Objective and scope

Own isolated React components, typed view adapters, four reader reports, exports and evaluation views. Integrate into the existing viewr console under Pushkar’s coordination. Build no second application, router, production server or independent authority for verification.

## Current implementation and reuse

viewr/src/main.tsx mounts App.tsx. App manages identity, 15 recent runs, credentialed SSE and polling. Reuse components/ScannerHero.tsx, RepoExplorerModal.tsx, PipelineBoard.tsx, RunHistoryPanel.tsx, RemediationWorkspace.tsx and TokenModal.tsx. lib/api.ts centralizes session CSRF and calls. The dormant sections/Landing.tsx binds scenes/PipelineScene.tsx to scroll. hooks/useCapabilities.ts already checks motion and WebGL.

## Gaps and conflicts

A6 and A15–A18 cover automatic PR selection, idle stream staleness, account leakage and misleading stage/cancellation and attempt labels. The backend currently exposes one JSON report in orchestr/app/services/orchestrator.py::report. No target API, new statuses, structured bundle, evaluation dataset or live seven-agent scene exists.

## Proposed architecture

Use strict TypeScript projections, a sequence-aware event reducer, injectable fake transport and controlled React components. Test through a local Vitest/jsdom harness with no production entry point. Keep report mappings and metric calculations pure. Render authoritative backend outcomes. Use accessible HTML as the default and lazy-load optional 3D only after parity.

**Input and output** — Consume sanitized versioned snapshots, events, findings, proposals, ReportBundle and independently labeled fixture results. Emit user intents through typed callbacks, JSON and escaped Markdown downloads, and an evaluation view. Keep unknown, skipped, not_performed and inconclusive distinct. Never infer verification from a color, successful request or completed stage.

Use [contract 1.0.0 and setup](INTEGRATION_GUIDE.md). The independent package lives in `sukant/console/` with sibling tests/ and fixtures/. The paths below are future files relative to sukant/. Include the harness files listed in the guide with U01. No production files are independent edit targets.

**Dependencies** — Use Node 22 and the reviewed viewr lock in an isolated test harness. Match React 18, TypeScript 5, Vite 5, Vitest 2, jsdom 25 and Testing Library. No second production frontend, root package changes or new graphics packages. Use mock requests only.

## Implementation phases and task gates

Tasks are ordered by local prerequisites. Roadmap numbers identify where their outputs are consumed. Use reviewed mock inputs for cross-team dependencies and repeat against real adapters before integration acceptance.

### U01 · Contract and identity adapters

**Roadmap** 01 and 04 · **Requires** Contract 1.0.0

**Proposed files** — `console/contracts.ts`, `console/session.ts`, `fixtures/legacy.json` and `tests/U01.test.tsx`.

Map legacy snapshots and evidence, clear account state and isolate late responses. Test the proposed migration away from credential-driven auto-PR and restrict CSRF recovery to safe cases.

**Test and completion gate** — Account switch discards stale data. Unknown major blocks actions and legacy history cannot authorize delivery.

### U02 · Bound approval interaction

**Roadmap** 05 · **Requires** U01

**Proposed files** — `console/ApprovalPanel.tsx`, `console/intent.ts` and `tests/U02.test.tsx`.

Show current base SHA, artifact digest and chosen branch or PR. Submit explicit manual intent only for the current candidate. Keep local and discard choices distinct.

**Test and completion gate** — Changed base returns conflict and triggers refresh without replay. Past attempts expose no acceptance action.

### U03 · Event reducer and live board

**Roadmap** 06 · **Requires** U01

**Proposed files** — `console/events.ts`, `console/PipelineStatus.tsx` and `tests/U03.test.tsx`.

Track sequence by run, replay gaps, reconcile silent streams, and render seven agents plus controls. Display pending cancellation until authoritative state arrives.

**Test and completion gate** — C4, reconnect and late updates do not regress state. Failed or unvisited phases never appear successful.

### U04 · Authorized target UI

**Roadmap** 11–15 · **Requires** U01 and S01 fixture

**Proposed files** — `console/TargetManagerModal.tsx`, `console/TargetSelector.tsx` and `tests/U04.test.tsx`.

Support owner registration, one-use setup, heartbeat, rotation, revocation and deliberate per-run selection. Offer read_only only. Default to code-only.

**Test and completion gate** — Guest and demo cannot select. Revoked targets invalidate pending selection. C1 sends no target_id.

### U05 · Findings and proposals

**Roadmap** 13–15 · **Requires** U02–U04 and Y06/S07 fixtures

**Proposed files** — `console/EvidencePanel.tsx`, `console/InspectionFeed.tsx`, `console/VerificationTable.tsx` and `tests/U05.test.tsx`.

Present repo context, coverage, masked observations, severity, confidence, attempts, reviewer decisions, per-finding checks and inert host advice. Bind copy and download to displayed attempt.

**Test and completion gate** — All five check states render text. No host apply action. C2 and C3 expose gaps and evidence links.

### U06 · Reports and exports

**Roadmap** 15 · **Requires** U05

**Proposed files** — `console/reports.ts`, `console/ReportsDrawer.tsx`, `fixtures/report.json` and `tests/U06.test.tsx`.

Generate executive, repository, infrastructure and remediation/verification projections from ReportBundle. Preserve chronological history as an appendix. Escape Markdown and use owner-authorized data.

**Test and completion gate** — Compare JSON, Markdown and visible counts. Deny stale cross-account exports and preserve missing evidence warnings.

### U07 · Accessible console and optional scene

**Roadmap** 16 · **Requires** U06

**Proposed files** — `console/accessibility.test.tsx`, `console/SceneAdapter.tsx` and `tests/U07.test.tsx`.

Test responsive tables, labels, keyboard access and status announcements before adapting the existing scene to real events. Retain a complete 2D path.

**Test and completion gate** — No-WebGL and reduced-motion users complete all actions. Scene events match board traces or record an explicit 3D deferral.

### U08 · Evaluation dashboard

**Roadmap** 17 · **Requires** U06, Y08 and S09 labels

**Proposed files** — `console/metrics.ts`, `console/EvaluationDashboard.tsx`, `fixtures/outcomes.json` and `tests/U08.test.tsx`.

Show true and false positives and negatives, precision, recall, verification share, regressions, unsupported coverage, attempts and duration per finding. Use independent labels and show denominators.

**Test and completion gate** — Hand-calculate a mixed fixture. Empty denominators show unavailable. Any falsely verified case fails the gate, regardless of the average.

## Errors, security and blockers

Do not display credentials in URLs, logs, persistent storage, replay events or reports. Clear transient credentials and old identity data on session change. Never retry a denied approval as a guest. Block action on stale attempts, unknown schema, inactive target or missing proof.

Return typed redacted errors with request IDs. Do not retry a denial, invent evidence or hide a coverage gap. Check deadlines and cancellation around external work. Keep failed fixtures and decisions in the log without raw source or credentials.

## Integration and definition of done

Provide early integration patches for identity in 01, versioned readers in 04, bound approval in 05 and SSE in 06. In 15 Pushkar wires target management to ScannerHero, event projections to PipelineBoard, findings and proposals to RemediationWorkspace and exports to authorized report reads. Reuse existing App state and API helpers. Keep legacy GET output until version negotiation is enabled. Integrate optional visualization at 16 and compare evaluation outputs at 17.

Complete the [test matrix](TESTING_AND_ACCEPTANCE.md), attach reproducible results for every task and document any missing environment. Require a reviewed mapping from the independent package into the existing application, including dependencies, rollback and negative tests. Mark independent readiness and production integration separately. Only the latter requires Pushkar’s end-to-end acceptance.

Sources include [the audit](../IMPLEMENTATION_AUDIT.md), [roadmap](../IMPLEMENTATION_ROADMAP.md) and [updated plan §6](../CONDUIT_Updated_Implementation_Plan.md). Local paths and contract choices are proposed team decisions.
