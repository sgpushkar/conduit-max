# Sukant · Work queue

**Before every task**, record the current implementation, reuse decision and exact intended integration point. Treat proposed files as conditional on a real gap. Apply the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) before changing behavior.

All items are planned. Follow the linked task gates in [the full plan](IMPLEMENTATION_PLAN.md). Cross-team fixture dependencies permit local development but require a real compatibility test before release.

| Task | Roadmap | Deliverable | Depends on | Evidence for handoff |
|---|---|---|---|---|
| U01 | 01 and 04 | Contract and identity adapters · contracts.ts, session.ts, fixtures/legacy.json | Contract 1.0.0 | Account switch discards stale data. Unknown major blocks actions and legacy history cannot authorize delivery. |
| U02 | 05 | Bound approval interaction · ApprovalPanel.tsx, intent.ts | U01 | Changed base returns conflict and triggers refresh without replay. Past attempts expose no acceptance action. |
| U03 | 06 | Event reducer and live board · events.ts, PipelineStatus.tsx | U01 | C4, reconnect and late updates do not regress state. Failed or unvisited phases never appear successful. |
| U04 | 11–15 | Authorized target UI · TargetManagerModal.tsx, TargetSelector.tsx | U01 and S01 fixture | Guest and demo cannot select. Revoked targets invalidate pending selection. C1 sends no target_id. |
| U05 | 13–15 | Findings and proposals · EvidencePanel.tsx, InspectionFeed.tsx, VerificationTable.tsx | U02–U04 and Y06/S07 fixtures | All five check states render text. No host apply action. C2 and C3 expose gaps and evidence links. |
| U06 | 15 | Reports and exports · reports.ts, ReportsDrawer.tsx, fixtures/report.json | U05 | Compare JSON, Markdown and visible counts. Deny stale cross-account exports and preserve missing evidence warnings. |
| U07 | 16 | Accessible console and optional scene · accessibility.test.tsx, SceneAdapter.tsx | U06 | No-WebGL and reduced-motion users complete all actions. Scene events match board traces or record an explicit 3D deferral. |
| U08 | 17 | Evaluation dashboard · metrics.ts, EvaluationDashboard.tsx, fixtures/outcomes.json | U06, Y08 and S09 labels | Hand-calculate a mixed fixture. Empty denominators show unavailable. Any falsely verified case fails the gate, regardless of the average. |

## Handoff order

Ask Pushkar for masked snapshots, SSE sequences, review/check mappings and approval conflict responses. Ask Yash and Soham for labeled benign, vulnerable and unsupported fixtures. Supply pure report projections and expected exports. Pushkar owns backend serialization, access control and the production endpoint.

Record blocked dependencies and the exact scenario used in [the log](IMPLEMENTATION_LOG.md). Do not mark an adapter integrated on fixture-only evidence.
