# CONDUIT — Y10 Integrated Repository Analysis & Security Scanning Report

**Tested Branch & Revision:** `main` · `1b849f4c263fe6fb28bb0819425f6cfbc09e983c` (`1b849f4`)  
**Tester / Owner:** Yash Desai · **Environment:** Python `3.13.3`, Pydantic `2.12.5`, pytest `8.4.2` (`yash/.venv`)

---

## 1. Regression & New Integration Test Results
- **Independent Y01–Y09 baseline:** `380 passed in 6.32 s` (exit `0`).
- **Y10 integrated validation (`tests/test_y10.py`):** `12 passed in 0.86 s` (exit `0`).
- **Combined `yash/` suite (`pytest -q`):** `392 passed in 12.49 s` (exit `0`, zero failures/skips).
- **`pip check`:** `No broken requirements found` (exit `0`).
- **C1 demo (`python -m repository_analysis.demo --scenario C1`):** `completed`, `tree.json` `531` bytes, `1/1` covered (exit `0`).

---

## 2. Production Integration Matrix (Actual Call-Site Audit)

| Component | Status | Actual Production Call Site / Evidence |
|---|---|---|
| Snapshot Reader & Inventory (`Y01`) | **INTEGRATED** | `orchestr/app/services/team.py::inventory` calls `repository_analysis.adapter.run_inventory` with `git ls-files -z` |
| Repository Context (`Y02`) | **INTEGRATED** | `orchestr/app/services/team.py::analyze` validates `env.repo_context` into `inspection.policy.RepoContext` and populates `run.inventory` |
| Semgrep Validation (`Y03`) | **NOT INTEGRATED** | `orchestr/app/agents/scanner.py::scan` has inline `code != 0` / `errors` check, does not call `semgrep_adapter.validate_record` |
| Dependency Advisory (`Y04`) | **NOT INTEGRATED** | Not invoked by `orchestr/app/`; documented in `INTEGRATION_STATUS.md` Release Gate 3 |
| Secrets & Config (`Y05`) | **NOT INTEGRATED** | Not invoked by `orchestr/app/` |
| Normalization & Coverage (`Y06`) | **NOT INTEGRATED** | `orchestr/app/services/reports.py::bundle` still reports `sast` coverage as `incomplete` (`"Per-file coverage is unavailable"`) |
| `RepositoryAnalysisPorts` (`Y07`) | **PARTIALLY INTEGRATED** | `team.py` imports `run_inventory` directly; `invoke_scan` and `invoke_rescan` are not wired |
| `ScanSnapshot` & Rescan (`Y07`) | **NOT INTEGRATED** | `orchestr/app/agents/tester.py::verify_rescan` uses legacy `(file, rule)` `Counter`; `reports.py` marks outcomes `unresolved` |
| Soham Infra Boundary | **INTEGRATED** | `team.py::correlate` passes Yash's `RepoContext` to `inspection.analyzer.analyze_infrastructure` |
| Sukant Reporting Boundary | **PARTIALLY INTEGRATED** | `reports.py::bundle` reads `run.inventory` and `run.scan.findings`, with legacy evidence withheld |

---

## 3. Live-Tool, Smoke Test & C1–C4 Status
- **Live Semgrep:** `BLOCKED` — `semgrep` executable not installed in environment (`_resolve_semgrep()` returns `None`; `scanner.scan` returns `unavailable`). Recorded Semgrep replay passed.
- **Live OSV / Dependency Feeds:** `BLOCKED` — no live advisory provider wired; offline fixture evaluation passed.
- **Live Gitleaks:** `BLOCKED` — `gitleaks` executable not installed; masked replay passed.
- **End-to-End Production Smoke Test:** `BLOCKED` — `orchestr/.venv` (with `httpx`, `langgraph`, etc.) and live `semgrep` are not installed in this environment.
- **C1–C4 Scenarios:**
  - **C1:** `PASS` (independent demo & `test_y07.py` / `test_y10.py`; `team.py` code-only path).
  - **C2:** `BLOCKED` in live environment (`CONDUIT_TARGET_RECORDS` / live target transport not configured; Pushkar/Soham recorded-target tests live in `orchestr/tests/test_team.py`).
  - **C3:** `PASS` at module boundary (`test_y07.py` / `test_y08.py` / `test_y10.py` rescan inconclusive when required provider missing; `reports.py` marks outcomes `unresolved`).
  - **C4:** `BLOCKED` for live ARQ worker crash recovery (`INTEGRATION_STATUS.md` Release Gate 2); cancellation guard exists in `team.py::execute`.

---

## 4. Rescan, Security & Privacy Verification
- **Rescan Scenarios A–I (`test_y10.py`):** All 9 scenarios passed (`remaining`, `cleared`, `new`, `failed`, `incomplete`, `changed_rules`, `incompatible_snapshot`, `moved_line`, `truncated`).
- **Privacy & Masking:** Synthetic canary (`SYNTHETIC_Y10_CANARY_DO_NOT_EXPOSE`) absent from all serialized `yash/` envelopes and `prod_schemas.ScanResult` projections.

---

## 5. Discovered Production Defects

| ID | Severity | File & Symbol | Reproduction & Behavior | Proposed Fix | Owner |
|---|---|---|---|---|---|
| `DEF-Y10-01` | **P1** | `orchestr/app/agents/scanner.py::parse_semgrep` | Pass `extra.severity="CRITICAL"` or raw `extra.lines` with secret; `parse_semgrep` silently maps unknown severity to `"info"` and retains up to 500 chars of unmasked `evidence`. | Route `scanner.scan` through `compatibility.adapt_real_semgrep_output` + `semgrep_adapter.validate_record` + `to_legacy_scan_result`. | Pushkar / Yash |
| `DEF-Y10-02` | **P1** | `orchestr/app/agents/tester.py::verify_rescan` | Run rescan with changed `ruleset_revision`, truncated results, or `unavailable` provider; `verify_rescan` lacks `ScanSnapshot` metadata and cannot distinguish `uncomparable` vs `no_longer_observed`. | Wire `RepositoryAnalysisPorts.invoke_rescan` with `ScanSnapshot` into `tester.run_tests`. | Pushkar |
| `DEF-Y10-03` | **P2** | `orchestr/app/services/team.py::analyze` | When `inventory(run, work)` raises `OSError`/`ValueError` or returns `None`, `analyze()` sets `context=None` and proceeds to `scan` with `run.inventory={"status":"unavailable"}` without surfacing inventory errors. | Record sanitized inventory error/gap on `run.inventory` when `inventory()` fails. | Pushkar |

---

## 6. Final Acceptance Gates (A–P)

| Gate | Status | Evidence |
|---|---|---|
| A. 380-test baseline preserved | **PASS** | `380 passed in 6.32 s` |
| B. Merged architecture inspected | **PASS** | Audited `main` (`1b849f4`), `team.py`, `reports.py`, `scanner.py`, `tester.py`, `schemas.py` |
| C. Production invocation paths verified | **PASS** | `team.py` invokes `run_inventory`; `scanner`/`tester` legacy status confirmed |
| D. Repository analysis validated | **PASS** | `test_y10.py` positive & negative cases |
| E. Live Semgrep execution verified | **BLOCKED** | `semgrep` binary not installed in environment |
| F. Dependency advisory integration | **BLOCKED** | Y04 not wired into `orchestr/app/`; offline suite passed |
| G. Secrets & config integration | **BLOCKED** | `gitleaks` not installed & Y05 not wired into `orchestr/app/` |
| H. Aggregation & coverage verified | **PASS** | `test_y10.py` + Y06 suite (`392 passed`) |
| I. Shared contract compatibility | **PASS** | `prod_schemas.ScanResult` & `prod_tester.verify_rescan` verified in `test_y10.py` |
| J. Rescan comparison verified | **PASS** | Scenarios A–I passed in `test_y10.py` |
| K. Reporting integration verified | **PASS** | Audited `orchestr/app/services/reports.py::bundle` |
| L. C1–C4 scenarios evaluated | **PASS** | C1/C3 passed; C2/C4 blockers documented |
| M. End-to-end smoke test | **BLOCKED** | Missing `orchestr/.venv` and live `semgrep` |
| N. No sensitive information leaked | **PASS** | Canary absent from all outputs |
| O. No teammate-owned files modified | **PASS** | All changes strictly inside `yash/` |
| P. No unauthorized Git operations | **PASS** | Stayed on `main`; no commits/pushes |
