# CONDUIT team integration

## V1 hardening update • 22 December 2026

This update supersedes the release instructions below. The earlier 926-test integration record remains historical. [Current test evidence](TEST_RESULTS.md) · [Deployment boundaries](DEPLOYMENT_SECURITY_MODEL.md) · [Follow-up audit](IMPLEMENTATION_AUDIT_2026_12_22_FOLLOWUP.md)

Deploy the API, worker and console together only to a controlled test environment. The production worker requires the direct PostgreSQL checkpoint configuration and separate provisioning described in the [deployment model](DEPLOYMENT_SECURITY_MODEL.md). The existing run table holds cancellation and claim generation fields in its JSON document. Drain old workers before upgrading. The legacy host-test and dependency-install flags are inert. Fixture-only admission remains enforced.

| Interface | Behavior during the hold |
| --- | --- |
| GET /api/runtime | Reports queue, database, worker and sandbox observations without exposing host information. |
| GET /api/runs/{id}/events | Distributed clients receive redacted, authorized snapshots. Reconnecting with the latest event ID suppresses duplicate data. |
| POST /api/runs/{id}/reconcile | Requires owner access, CSRF and a user credential. Disabled during the remote hold. Tests simulate recovery with provider reads only. |
| /api/agent | Optional single-process fixture enrollment and heartbeat preview. No command dispatch or host changes. |
| GET /api/auth-config | `direct_scan=false` and additive `auto_publish=false`. The UI defaults to the bundled fixture. |
| POST /api/runs | Use `https://github.com/conduit-demo/vulnerable-fixture` as the fixture identifier. It is served locally with demo semantics. Existing demo sessions always map to that fixture. Remote runs, fixture targets and auto-PR requests return 403. |
| Branch discovery | Invalid repository URLs return 422 before Git or provider access. Remote discovery returns 403. Fixture branch is main. |
| Workspace picker | Recent owned non-target workspaces only for authenticated users. Guest sessions cannot enumerate checkouts. |
| Test reports | No supported suite or absent isolation now returns an explicit unavailable check. The production workflow cannot verify incomplete evidence. |

The API and worker must both be restarted to apply the hold. Do not leave older workers consuming jobs. The application does not support live target enrollment in this milestone.

## Original integration record

The `integration/conduit-team` branch combines main at `899d39e` with Pushkar at `4265f3f`, Yash at `b1b1558`, Soham at `b2eb22d` and Sukant at `27ad43b`. The checkout contains no separate tracked `agent/` application.

## Running the combined application

Use a fresh Python 3.11 environment. From `orchestr/`, run `python -m pip install -r requirements.txt`. The editable parent project supplies all three shared Python packages. Install `python -m pip install -e "..[integration]"` for the full test environment. From `viewr/`, run `npm ci`. Follow the README for application startup. Keep host tests disabled.

- The existing orchestrator uses the LangGraph builder in `pushkar/coordination/builder.py`. The API and worker share `orchestr/app/services/team.py` for bounded execution, Yash's tracked-file inventory and Soham's analysis of authorized observations. The existing scanner, coder, reviewer and tester continue to run.
- Set `CONDUIT_TARGET_RECORDS` only to a trusted operator-managed file outside workspaces. Use a JSON array matching `Recording` in `team.py`. See `orchestr/tests/test_team.py` for fixtures. Entries bind the owner, repository URL, base SHA, target ID, revision, expiry, read-only domains, observations and coverage. Keep the file identical on the API and worker. No file means no targets. Host proposals have no execution route.
- The console uses `GET /api/runs/targets` and `GET /api/runs/{id}/report?version=1.0.0`. The original report route remains available. Per-finding outcomes without supporting evidence remain unresolved.
- Upgrade the API, worker and UI together. Approval requires confirmation, the base SHA in `commit_sha`, the artifact digest in `diff_hash` and the current `attempt`. Re-run legacy candidates missing this evidence. Remote delivery requires account credentials. Demo history is scoped to a session. New run fields use the existing JSON column. No additional SQL migration is required.

## Local verification

Run each command in its indicated folder with the same environment activated. The 926 total counts each suite once.

| Folder | Command | Passed |
| --- | --- | ---: |
| pushkar | `python -m pytest -q tests` | 350 |
| yash | `python -m pytest -q tests` | 380 |
| soham | `python -m pytest -q tests` | 79 |
| pushkar | `python -m coordination.rehearsal` runs the backend tests with isolated settings | 57 |
| sukant | `../viewr/node_modules/.bin/vitest run --config vitest.config.ts` | 54 |
| viewr | `npm test` | 6 |

The backend rehearsal passed on Python 3.10 and 3.11, including four legacy traces and memory lifecycle shutdown. A clean Python 3.11 dependency check passed. Starlette and aiosqlite emitted deprecation warnings. The Sukant TypeScript check and `npm run build` in viewr passed.

Two additional checks passed from `orchestr/`.

- `python scripts/check_services.py` used disposable Docker services for Alembic, PostgreSQL, PgBouncer, Redis, worker replay, competing delivery claims, session revocation and notifications. It invoked the worker function in process.
- `python scripts/check_browser.py` used installed Chrome, the built UI and FastAPI with a synthetic session and pipeline. It checked history selection, report tabs and reauthorized JSON download.

## Release gates

1. Validate real OAuth, LLM, scanner and isolated test execution together on an approved staging fixture. GitHub delivery in application tests used doubles. No live target was inspected.
2. Exercise a separate ARQ process and crash recovery. The application stores run transitions and approval state. Durable graph checkpoint resume and automatic reconciliation of interrupted deliveries remain unwired. Inspect provider state before resolving a pending delivery intent.
3. Live collection and the standalone provider adapters remain outside the application path. The evaluation dashboard needs independently labeled data before it can show meaningful live metrics. Keep these capabilities disabled until separately reviewed.
