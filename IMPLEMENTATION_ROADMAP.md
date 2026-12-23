# CONDUIT implementation roadmap

This document tracks what is implemented in the codebase and what remains open. See [the release checklist](docs/security-hardening/RELEASE_READINESS_CHECKLIST.md) for current V1 release gates and [integration status](docs/security-hardening/INTEGRATION_STATUS.md) for verified test counts.

## Implemented in code

- **V1 security holds (`orchestr/app/config.py`):** `ALLOW_HOST_TESTS = False`, `ALLOW_DOCKER_DEPENDENCY_INSTALL = False`, `REMOTE_RUNS_RELEASED = False`, `AUTO_PUBLISH_RELEASED = False`, `MAX_ATTEMPTS = 6`. Only the bundled fixture is admitted for new runs.
- **Seven-stage LangGraph orchestration (`orchestr/app/services/team.py`, `orchestr/coordination/builder.py`):** `repo_analyzer`, `scanner`, `inspector`, `infra_analyzer`, `coder`, `reviewer`, `tester`.
- **Repository inventory (`orchestr/repository_analysis/adapter.py::run_inventory`):** Connected in `orchestr/app/services/team.py` to enumerate tracked files without executing project code.
- **Recorded infrastructure analysis (`orchestr/inspection/analyzer.py`, `orchestr/inspection/proposals.py`):** Analyzes operator-provisioned target recordings (`CONDUIT_TARGET_RECORDS`) and produces inert, export-only host proposals.
- **Artifact-bound approval (`orchestr/coordination/delivery.py`, `orchestr/app/api/runs.py`):** Both `/approve` and `/approval` bind decisions to the current attempt, base SHA, and artifact digest.
- **Account-scoped reports (`orchestr/app/services/reports.py`):** `GET /api/runs/{id}/report?version=1.0.0` produces the structured report bundle while preserving the legacy report route.
- **Console UI (`viewr/src/`):** Seven-stage `PipelineBoard`, `EvidencePanel`, `InspectionFeed`, `VerificationTable`, `ReportsDrawer`, `EvaluationDashboard`, and the agents at work (`SceneAdapter`, drawn in 3D by `pipelineScene.ts`), with `AgentWork` as the list shown when WebGL is unavailable or reduced motion is on.
- **Local agent preview (`orchestr/app/api/agent.py`):** Single-process fixture enrollment, heartbeat, and poll preview when `CONDUIT_AGENT_PREVIEW=true` in non-production memory mode.

## Open items

- **Unmet release gates (`docs/security-hardening/RELEASE_READINESS_CHECKLIST.md`):**
  - **A4/A5:** Validate all runner images, timeout cleanup, output limits, execution isolation, and source identity under independent review.
  - **A6/A7/A8/A11/A13:** Verify aggregate guest quotas, destination enforcement, tracked-only edits and restoration, outbound filtering, and atomic reservations.
  - **A9/A12/A14:** Exercise live OAuth and validate a designated staging repository, exact commit, PR creation, and reconciliation with no duplicate effect.
  - **A10/A14/A15:** Restart separate API and ARQ processes across checkpoint and provider boundaries; confirm cancellation, a single terminal outcome, and authorized SSE recovery.
  - **A16–A18:** Prove capability reporting, account changes, authorization loss, reconnection, and evidence-driven outcomes in a browser.
  - **Testbed & evaluation:** Validate owner-scoped read-only infrastructure on an approved testbed (no Docker access for the deployment agent); evaluate independently labeled cases with zero false-verified outcomes; repeat regression, migration, restore, and integration tests on the exact release build.
- **Database proposals (0002 and 0003):** Not implemented. Only `orchestr/migrations/versions/0001_runs.py` exists (`0002_targets_audit.py` and `0003_job_claims.py` remain proposals).
- **Live infrastructure agent:** Only a local single-process preview (`/api/agent`, disabled in production and queue mode) exists. Live target enrollment, persistent machine credentials, and VPS deployment remain open.
- **Yash's scanning and rescan adapters (`orchestr/repository_analysis/`):** Dependency advisory (`Y04`), secret and configuration scanning (`Y05`), Semgrep record validation (`Y03`), normalization (`Y06`), and normalized rescan (`Y07` `ScanSnapshot`/`rescan`) are tested in `orchestr/tests/repository_analysis/` but not connected to `orchestr/app/`. `orchestr/app/agents/scanner.py::parse_semgrep` and `orchestr/app/agents/tester.py::verify_rescan` still use legacy paths.
- **Real parsers and live tool execution (`orchestr/repository_analysis/`):** Real lockfile parsers, a safe YAML parser for raw Compose/Kubernetes files, AST route/framework extraction, and live isolated Semgrep/OSV/Gitleaks container execution remain open.
- **Evaluation dashboard (`viewr/`, `viewr/src/fixtures/outcomes.json`):** Shows sample synthetic data from `viewr/src/fixtures/outcomes.json`, not live evaluation runs.
- **Remote GitHub runs:** Real GitHub repositories, remote branch discovery, and automated publication remain on a V1 security hold (`REMOTE_RUNS_RELEASED = False`, `AUTO_PUBLISH_RELEASED = False`).
- **Cancel:** the run is marked cancelled, but a scan or test process already running is not killed. Its empty workspace folder can remain until the next cleanup.
- **Discard on remote repositories:** without a chosen branch it checks out `main`; a repository with another default branch gets an error instead. Only matters once the remote hold is lifted.
- **Frontend dependencies:** `npm ci` in `viewr/` reports audit warnings that have not been reviewed.
