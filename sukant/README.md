# Sukant · Frontend, reports and evaluation

Provides React console components, event reducer, report projections, and evaluation views in `console/`.

## What exists

- `console/`: Contracts and session handling (`contracts.ts`, `session.ts`), sequence-aware event reducer and pipeline status (`events.ts`, `PipelineStatus.tsx`), bound approval (`ApprovalPanel.tsx`, `intent.ts`), target UI (`TargetManagerModal.tsx`, `TargetSelector.tsx`), evidence and verification views (`EvidencePanel.tsx`, `InspectionFeed.tsx`, `VerificationTable.tsx`), report exports (`reports.ts`, `ReportsDrawer.tsx`), evaluation metrics (`metrics.ts`, `EvaluationDashboard.tsx`), and optional 3D adapter (`SceneAdapter.tsx`).
- `viewr/src/` integrates these components into the main console. `EvaluationDashboard` displays sample benchmark data from `sukant/fixtures/outcomes.json`.
- `preview/` (local test sandbox), `fixtures/`, `tests/` (`U01.test.tsx` through `U08.test.tsx`, `scenarios.test.tsx`), `tsconfig.json`, and `vitest.config.ts`.

## Documents

- [Integration guide](INTEGRATION_GUIDE.md)
