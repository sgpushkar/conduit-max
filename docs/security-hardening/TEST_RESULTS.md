# CONDUIT test evidence • 22 December 2026

Baseline measured on `main` at `6b2311a`. Final results cover the local isolation milestone. Windows, Python 3.11.18, installed viewr tooling. Each suite is counted once. Rehearsals and browser checks are additional.

| Suite | Baseline passed | Current passed | Reproduction from the named folder |
|---|---:|---:|---|
| orchestr | 57 | 76 | From pushkar, `python -B -m coordination.rehearsal` |
| pushkar | 350 | 350 | `python -B -m pytest -q -p no:cacheprovider -o asyncio_default_fixture_loop_scope=function tests` |
| yash | 392 | 392 | Same pytest command |
| soham | 79 | 79 | Same pytest command |
| sukant | 54 | 54 | `../viewr/node_modules/.bin/vitest run --no-cache --config vitest.config.ts` |
| viewr | 7 | 8 | `npm test -- --no-cache` |
| **Total** | **939** | **959** | Six suites passed |

The earlier 926 count predates 12 Y10 cases and one viewr approval regression. This milestone adds 19 backend cases and one console case. Starlette reported an AnyIO deprecation warning.

## Regression sequence

1. Eight initial isolation and admission tests failed on the old implementation. Inert fixtures and mocked process calls reproduced host fallback and the unsafe execution options without executing an untrusted host suite. Synthetic secrets were observed only inside the test double.
2. Six malformed branch cases and workspace enumeration failed before the discovery controls. Staged content, modified rescan inputs and a missing suite each failed before their checks were added. The fixture capability test documents new behavior.
3. Removing global Git configuration exposed CRLF display differences. Only the before-text projection is normalized. Patch comparison remains exact. Legacy tests now initialize release flags explicitly and use a local Git fixture. Fake-provider tests exercise gated paths by temporarily overriding the flag with pytest monkeypatch. Production configuration cannot set it.
4. One overlapping run had six Git setup failures. The cause was not established. The full backend subsequently passed 76/76 and a separate rerun of `orchestr/tests/test_isolation.py` passed 19/19. Run suites sequentially when diagnosing fixture setup. No skip or retry was added to the assertions.

## Additional checks

- Both TypeScript checks passed. Vite built the UI. From orchestr, `python scripts/check_browser.py` passed in headless Chrome with a synthetic session, FastAPI, local approval and reauthorized JSON export.
- From orchestr, `python scripts/check_sandbox.py` passed with the existing local node:20-slim image, ID prefix `2cf067cfed83`. The controlled suite verified UID, loopback-only interfaces, no Docker socket, no synthetic credential, no Git metadata, no untracked file, immutable input and disposable writes. Semgrep was stubbed. No image pull or network install was needed.
- From orchestr, `python scripts/check_services.py` passed against disposable PostgreSQL, PgBouncer and Redis. It covered migration, persistence, worker function replay, competing claims, session revocation and notification. Temporary containers and their network were removed.
- Four legacy traces and the A16 memory lifecycle passed. No independent ARQ restart, live GitHub delivery, real provider pipeline, host pilot or operational metrics were tested.

## Solo plan — baseline and A8

At `43a8e8c` all six suites passed **959** cases. On the implementation branch, five initial path-policy tests reproduced defects before the fix. Git fixture creation intermittently returned a Windows permission error on the D drive. With the same Python environment and Windows local application temp storage, all eight targeted cases passed. The final round passed **967** cases (84 orchestr, 350 pushkar, 392 yash, 79 soham, 54 sukant, 8 viewr). Both TypeScript checks, four parity traces and A16 shutdown passed. T/test_patch_paths.py used temporary Git repositories, hard links and an actual Windows junction. No remote publication was attempted. The A8 changes do not establish resistance to a hostile process modifying a checkout during verification.

## A7 destination checks

Eleven synthetic cases failed before the transport change. All 31 destination and isolation tests then passed, including a fail-closed Git capability check. All six suites passed **979** cases (96 orchestr, 350 pushkar, 392 yash, 79 soham, 54 sukant, 8 viewr). Both TypeScript checks, four parity traces and the A16 lifecycle passed. DNS answers, HTTP requests and Git transports were mocked for destination tests. No live GitHub, firewall or staging result is implied.

## A11 disclosure checks

Five synthetic cases reproduced query credential, prompt, exception and stream disclosure. Nine focused tests passed after filtering. The six suites passed **988** cases (105 orchestr, 350 pushkar, 392 yash, 79 soham, 54 sukant, 8 viewr), both TypeScript checks, four parity traces and A16 lifecycle. HTTPX send was replaced for canary tests. No external model or production log collector was exercised.

## A6/A13 run admission

Four failing admission tests passed after the change. All six suites passed **992** cases (109 orchestr, 350 pushkar, 392 yash, 79 soham, 54 sukant, 8 viewr), both TypeScript checks, four parity traces and A16 lifecycle. The disposable check_services.py stack passed with PostgreSQL 16, PgBouncer and Redis 7. Five concurrent guest reservations competed for one slot. One succeeded and cancellation allowed a replacement. The check uses concurrent sessions in one process. No API crash was injected.

## A12 OAuth consumption

Three failures before the fix covered anonymous session reuse, denial and revocation during exchange. All four focused cases passed after the change, including failed exchange replay. All six suites passed **996** cases (113 orchestr, 350 pushkar, 392 yash, 79 soham, 54 sukant, 8 viewr), both TypeScript checks, four parity traces and A16 lifecycle. The disposable service suite passed. Eight concurrent Redis claims returned one verifier and completion succeeded only once. Provider responses were simulated.

## A9/A14 local GitHub delivery

The original digest stayed constant across repository changes. The initial provider contract had no proof parameters. After binding scope and updating provider fixtures, 53 related checks passed, including nine new delivery cases. A simulated server failure produced one POST and one GET with no retry of the write. The complete six-suite round passed **1,005** tests (122 orchestr, 350 pushkar, 392 yash, 79 soham, 54 sukant, 8 viewr), both TypeScript checks, four parity traces and A16 lifecycle. Starlette still reports an AnyIO deprecation warning. No live GitHub calls, branch creation or PR delivery were tested.


## Worker recovery and dashboard observations

The six suites passed 1,015 tests (132 orchestr, 350 pushkar, 392 yash, 79 soham, 54 sukant and 8 viewr). Both TypeScript checks passed. A disposable service test interrupted a real ARQ process after an inert scan, advanced the row age to simulate lease expiry, then launched a separate replacement. It reached one completed state without repeating the scan. The parent process observed committed SSE snapshots. Chrome built and exercised the UI, switched the session while a report was open and checked that the second account received 404 for the previous report and diff. This does not establish recovery of arbitrary interrupted provider writes.


## PostgreSQL checkpoint follow-up

Eight focused cases passed including the saver-enabled resume path and changed workspace rejection. The disposable PostgreSQL stack passed a second process interruption exercise with AsyncPostgresSaver enabled. The test deliberately exited after the run snapshot commit and before the graph committed the next stage. A fresh process reconciled the checkpoint without rerunning the scan. The fixture had no findings. No real remote provider, private source or externally hosted database was used.


## Agent preview

The isolated outbound HTTPS client used an ASGI test transport. Three channel cases passed within 137 backend tests and the 79 inspection tests passed. No live agent installation, network inspection, Docker socket access or host remediation occurred.


## Evaluation dashboard and fixture replay

The six suite counts now total 1,021 (137 orchestr, 350 pushkar, 392 yash, 79 soham, 55 sukant, 8 viewr). Both TypeScript checks and the Chrome exercise passed. Run python -B orchestr/scripts/evaluate_fixtures.py from the project root in the development environment. The Y08 replay read 23 synthetic scenarios. All 23 matched expected status and finding counts. Twelve had binary labels with precision 7/7, recall 7/7 and false-positive rate 0/5. Eleven unsupported cases were excluded from those ratios. These inputs are recorded adapter examples. No live scanner accuracy, real user acceptance or production recovery percentage can be inferred.


## Final local recovery branch run

All six suites passed **1,029** cases (145 orchestr, 350 pushkar, 392 yash, 79 soham, 55 sukant and 8 viewr). Both TypeScript checks, four parity traces and memory lifecycle checks passed. The backend still reports the existing Starlette/AnyIO deprecation warning. The isolated Node sandbox test passed with a read-only snapshot, no external interface, isolated writes and an unchanged candidate. The Chrome test passed with updated metrics and report access checks.

T/test_reconcile.py covers a simulated interrupted branch push, an existing exact pull request, missing results, a changed candidate, cancellation and an absent delivery claim. Provider calls were reads only. T/test_recovery.py also covers stale queued fixture reservations, late dispatch and cancellation before claim. No live GitHub or VPS work was performed.


The final disposable service rerun passed migration, pooled persistence, PostgreSQL checkpoint recovery across two ARQ processes, snapshot delivery, replay, session revocation and Redis notification. The temporary Compose stack was removed.


## Candidate restart milestone

The baseline failed the patch interruption case with no safe recovery checkpoint. Eleven new cases in orchestr/tests/test_candidate_restart.py passed on temporary Git checkouts with controlled pipeline responses. The suite covers saved patch, approved review and passing test results, a graph already in sync, a row ahead of the graph, local mode without a saver, final-attempt retry, changed workspace or review, a tampered verification flag, cancellation and missing proof during an in-flight stage. Successful runs reached manual approval without repeating completed work.

All six suites passed **1,040** tests (156 orchestr, 350 pushkar, 392 yash, 79 soham, 55 sukant and 8 viewr). Both TypeScript checks, four parity traces and the memory lifecycle passed. The existing Starlette/AnyIO deprecation warning remains. The disposable service exercise passed after two independent process interruptions, one after scanning and one after an approved review. Each replacement used PostgreSQL checkpoints. The review case used a simulated tester and a real local Git commit. These results cover workflow recovery only. No live GitHub, model or VPS access was used.


## Interrupted local commit recovery

Before the fix, replacing a fixture worker after the branch advanced returned a failed run with ValueError. All six cases in orchestr/tests/test_commit_restart.py now pass. Interruptions on either side of the branch update produced exactly one commit and one transition to manual approval, even with repeated recovery. An amended commit, an unexpected branch and changed file contents blocked recovery. Cancellation stopped the run.

The disposable PostgreSQL, PgBouncer and Redis exercise passed separate ARQ process interruptions after scan, review and commit. In the third case the process exited after the branch moved and before approval state was saved. Its replacement confirmed the saved commit ID without repeating the pipeline. Snapshot delivery, migration, pooled persistence, replay, session revocation and Redis notification passed. The temporary stack was removed.

All six suites passed **1,046** tests (162 orchestr, 350 pushkar, 392 yash, 79 soham, 55 sukant and 8 viewr). Both TypeScript checks, four parity traces and the memory lifecycle passed. The existing Starlette/AnyIO deprecation warning remains. These tests used local fixtures and simulated pipeline responses. No live provider or VPS testing was performed.


## Cancellation across worker processes and stream recovery

The disposable service harness paused a separate ARQ worker immediately before saving manual approval, after the local branch had advanced. The cancellation endpoint rejected missing CSRF credentials (403) and a different owner (404). It accepted the owner request (200) and persisted cancellation. A live worker recorded one cancelled outcome. In a separate run the worker exited before saving, the harness aged the row to simulate lease expiry, and a replacement recorded one cancelled outcome. Neither run entered approval. A recovery job against the already cancelled run left its history unchanged.

With PostgreSQL, PgBouncer and Redis, an idle event reader received the final snapshot with complete transition history and a hidden local path. Revoking a second session ended its stream before the next snapshot. A queued cursor returned the latest snapshot and a current cursor returned a keepalive. These checks used ASGI transport for cancellation and the route response iterator for events. HTTP socket disconnects, proxy buffering, target authorization changes and API process restarts remain untested here.

All five process scenarios passed and the disposable stack was removed. All 1,046 regression tests passed (162 orchestr, 350 pushkar, 392 yash, 79 soham, 55 sukant and 8 viewr), along with both TypeScript checks, four parity traces and the memory lifecycle check. The Starlette/AnyIO deprecation warning remains. No live GitHub or VPS actions were taken.

## Loopback HTTP streaming, API restart and target revocation

orchestr/scripts/check_http_stream.py runs inside the disposable service exercise. It started the real API with uvicorn on loopback, opened an event stream over TCP and killed the API process. Two transitions were saved while it was down. A replacement API process, on a new loopback port, accepted the same session and last event ID and returned the latest snapshot with both transitions. A reader that delayed consuming received the final snapshot after a second reader had already received it, and the API stayed ready meanwhile. Removing the target authorization record ended both open streams. A new request then returned 403, and 401 after the session was deleted.

The full service exercise passed, including all five worker process scenarios, and its temporary stack was removed. It first failed from Git Bash because that shell's TEMP is a Windows 8.3 short path and recovery rejects a workspace whose path changes when resolved. The harness now resolves its temporary directory. Application code did not change.

All six suites passed 1,046 tests (162 orchestr, 350 pushkar, 392 yash, 79 soham, 55 sukant and 8 viewr), with both TypeScript checks, four parity traces and the memory lifecycle check. TCP backpressure, proxy buffering, stream load, same-address restart and stream revocation in single-process mode were not tested. No live GitHub or VPS actions were taken.

## Fixture end-to-end repair

Windows 11, Python 3.10.6, Docker 29.7.2, on a rebuilt `orchestr/.venv`. All six suites passed **1,064** cases (178 orchestr, 350 pushkar, 392 yash, 79 soham, 55 sukant, 10 viewr). Plain `pytest` in `orchestr/` also passed 178 and added nothing to `workspaces/`. Both TypeScript checks, the Vite build, four parity traces and A16 lifecycle passed.

Run from `orchestr/`: `check_sandbox.py`, `check_browser.py` and `check_services.py` passed. The sandbox check first failed because it used a Windows 8.3 temporary path; the script now resolves it.

Live fixture runs through the browser, with real Semgrep, the configured model and the `conduit-python:3.12` sandbox image: four runs reached `awaiting_approval` verified or were cancelled as intended. Keep local left the fix branch and patch in place. Discard returned the workspace to `main`, removed the fix branch and restored the file. Cancel during the scan ended `cancelled`; the running scan process was not killed and left an empty workspace folder behind.

Not tested: real GitHub sign-in, push or PR, and everything else still open in the release checklist.
