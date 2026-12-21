# CONDUIT Repository Analysis & Security Scanner — Technical Handoff (Y01–Y08)

**Owner:** Yash Desai · **Branch:** `feat/yash-repository-analysis-security-scanner` · **Contract:** `1.0.0`  
**Independent Implementation:** `LOCALLY TESTED` · **Independent Review:** `PENDING` · **Production Integration:** `PENDING`

> [!IMPORTANT]
> All Y01–Y08 validations use offline synthetic fixtures and injected test doubles. Do not treat synthetic fixture accuracy (precision/recall = 1.0 on 12 labeled benign/positive cases) as real-world scanner accuracy.

---

## A. Module Overview

`yash/repository_analysis/` provides an independent, offline, deterministic repository inventory, static analysis normalization, and rescan comparison package. It supplies sanitized evidence and explicit coverage gaps to Pushkar's orchestration without executing submitted code, installing dependencies, or issuing final patch verification verdicts.

### Phase Summary (Y01–Y08)

| Phase | Module(s) | Responsibility |
|---|---|---|
| Y01 | `snapshot.py` | Bounded manifest-only reader; excludes `.git`, `vendor`, `node_modules`, symlinks/reparse points, binary/non-UTF-8, oversized files. |
| Y02 | `inventory.py`, `routes.py` | Projects `RepoContext` (languages, frameworks, manifests, entry points, static routes, ports, Docker/Compose/proxy configs, test roots). |
| Y03 | `semgrep_adapter.py` | Validates recorded Semgrep JSON, exit code, diagnostics, ruleset, and coverage to close Audit A2. |
| Y04 | `dependencies.py` | Associates manifest roots and exact lock versions with offline advisory revisions; keeps versions/roots separate and ranges qualified. |
| Y05 | `secrets_adapter.py`, `config_checks.py` | Replays masked Gitleaks projections and safe configuration declarations; strips all raw secret material. |
| Y06 | `normalize.py`, `coverage.py` | Derives deterministic per-run IDs (`F` + SHA-256), merges supporting evidence, preserves conflicts, enforces `max_findings` truncation. |
| Y07 | `adapter.py`, `rescan.py` | Exposes injectable `RepositoryAnalysisPorts` (`InventoryPort`, `ScanPort`, `RescanPort`) and two-tier baseline/candidate comparison. |
| Y08 | `fixtures/labels.json`, `tests/test_y08.py`, `handoff.md` | 23 independently labeled evaluation scenarios (5 benign, 7 positive, 11 unsupported/incomplete) with evidence traceability. |

### Architecture & Data Flow

```text
Approved Snapshot -> Y01 snapshot.inventory -> Y02 inventory.summarize (RepoContext)
  -> Y03 semgrep_adapter.validate_record + Y04 dependencies.evaluate + Y05 secrets_adapter.evaluate
  -> Y06 normalize.aggregate (Finding[], Check[]) -> Y07 adapter.RepositoryAnalysisPorts
  -> Y07 rescan.compare_scans (remaining, newly_observed, no_longer_observed, uncomparable)
```

### Directory Structure (`yash/`)

- `repository_analysis/`: `__init__.py`, `snapshot.py`, `inventory.py`, `routes.py`, `semgrep_adapter.py`, `dependencies.py`, `secrets_adapter.py`, `config_checks.py`, `normalize.py`, `coverage.py`, `adapter.py`, `rescan.py`, `demo.py`
- `fixtures/`: `tree.json`, `context.json`, `semgrep.json`, `advisories.json`, `secrets.json`, `configurations.json`, `aggregate.json`, `rescan.json`, `labels.json`
- `tests/`: `test_y01.py` through `test_y08.py`

---

## B. Reproducible Setup & Verification

- **Python:** `3.13.3` (isolated `yash/.venv`)
- **Pinned dependencies (`requirements-dev.txt`):** `pydantic==2.12.5`, `pytest==8.4.2`

From `yash/` in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_y08.py -q
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m repository_analysis.demo --scenario C1
.\.venv\Scripts\python.exe -m pip check
```

Expected outputs: `test_y08.py` 26 passed; full suite 373 passed; C1 demo prints `schema_version="1.0.0"`, `run_id="run-a"`, `status="completed"`, `tree.json` (`515` bytes), `1/1` coverage; `pip check` reports `No broken requirements found`.

---

## C. Contract 1.0.0 Mapping

- **`AgentInput`:** Projected locally via `snapshot.Request` (`schema_version`, `scope`, `deadline_at`, `cancellation_requested`) + `snapshot.Snapshot` + `adapter.CancellationState`.
- **`AgentOutput`:** Projected locally via `adapter.InventoryEnvelope` (`agent_id="repo_analyzer"`) and `adapter.ScanEnvelope` (`agent_id="scanner"`), carrying `findings`, `evidence_refs` (`EvidenceRefProjection`), `coverage`, `warnings`, `errors`, and `execution` (`ExecutionMeta`).
- **`RepoContext`:** `inventory.RepoContext` matches Contract 1.0.0 (`repo_id`, `ref`, `base_sha`, `languages`, `frameworks`, `manifests`, `entry_points`, `routes`, `declared_ports`, `configs`, `test_roots`).
- **`Finding` & `ScanResult`:** `adapter.to_legacy_finding` and `adapter.to_legacy_scan_result` project to `orchestr/app/models/schemas.py::Finding` (`id`, `rule`, `severity`, `file`, `line`, `message`, `evidence="[masked]"`) and `ScanResult`. `incomplete` and `cancelled` are never downcast to `ok`.
- **`ScanSnapshot` (requires shared contract review):** `rescan.ScanSnapshot` carries `ruleset_id`, `ruleset_revision`, `advisory_revision`, `advisory_freshness`, `artifact_digest`, `unsupported_roots`, and `missing_evidence_finding_ids`.

---

## D. Production Integration Mapping

> [!NOTE]
> `orchestr/app/agents/repo_analyzer.py` and `orchestr/app/graph/nodes.py` do not exist in the checkout yet and are marked **Proposed**. Production wiring belongs to Pushkar.

| Destination & Symbol | Status | Existing Behavior | Reusable Symbol | Translation / Wiring | Negative Tests & Rollback |
|---|---|---|---|---|---|
| `orchestr/app/agents/repo_analyzer.py` (Proposed) | Proposed | `Pipeline.clone`/`head_sha` only | `adapter.RepositoryAnalysisPorts.invoke_inventory` | Bind trusted `Request` + `Snapshot` before `Pipeline.scan` | Reject outside links, expired auth, `target_id` on C1; disable node to roll back |
| `orchestr/app/agents/scanner.py::scan` | Existing | `_resolve_semgrep` + `parse_semgrep` ignores nonzero exit/errors | `_resolve_semgrep`, `parse_semgrep`, `adapter.RepositoryAnalysisPorts.invoke_scan` | Wrap runner output with `semgrep_adapter.validate_record`, project via `to_legacy_scan_result` | Audit A2 (errors-only/nonzero exit != ok), missing tool; revert to legacy `scanner.scan` |
| `orchestr/app/agents/tester.py::verify_rescan` & `run_tests` | Existing | Compares `(file, rule)` Counter | `tester.verify_rescan`, `adapter.RepositoryAnalysisPorts.invoke_rescan` | Pass `ScanSnapshot` baseline/candidate; keep `verify_rescan` signature compatible | Missing/partial/truncated rescan -> `inconclusive`, moved lines != fixed; revert to Counter check |
| `orchestr/app/models/schemas.py::Finding`, `ScanResult` | Existing | Flat `Finding`, `ScanResult(ok/unavailable/failed)` | `Finding`, `ScanResult` | Add optional fields or keep boundary projection via `to_legacy_*` | `incomplete`/`cancelled` never mapped to `ok`; drop optional fields to roll back |
| `orchestr/app/services/orchestrator.py::Pipeline.scan` | Existing | Calls `scanner.scan(work)` | `Orchestrator`, `Pipeline` | Inject `RepositoryAnalysisPorts` into `Pipeline` | Preserve code-only runs and `orchestr/tests/test_improvements.py` |
| `orchestr/app/graph/nodes.py` (Proposed) | Proposed | Not present | `RepositoryAnalysisPorts` | Register `repo_analyzer` -> `scanner` -> `tester` rescan nodes | C1–C4 boundary tests; bypass graph node wiring to roll back |
| `orchestr/tests/test_improvements.py` | Existing | Tests `verify_rescan`, `detect`, `extract_windowed_context` | `test_verify_rescan_*`, `test_coder_windowed_context_*` | Keep passing without weakening assertions | Re-run full `orchestr/tests/` after wiring |

---

## E. Team-Specific Handoff

### Pushkar (Orchestration & Integration)
- Inject `adapter.RepositoryAnalysisPorts(inventory_fn=..., scan_fn=..., rescan_fn=...)` for offline/unit testing without live Semgrep/OSV/Gitleaks.
- Preserve `file`, `line`, `rule`, `severity` via `LegacyFindingProjection` for `coder.extract_windowed_context` and `tester.verify_rescan`.
- Bind `repo_id`, `snapshot_id` (`base_sha`), `ruleset_id`, `ruleset_revision`, `advisory_revision`, and `authorized_relationships` into `rescan.ScanSnapshot` and `rescan.RescanPolicy`.
- Missing, failed, partial, or truncated rescans return `comparison_status="inconclusive"` with baseline findings in `uncomparable_findings` — never `no_longer_observed`. `rescan.py` issues no final patch verification verdict.

### Soham (Infrastructure Inspection)
- Consume `RepoContext` from `InventoryEnvelope.repo_context`: `declared_ports`, `routes` (static literals only), `configs` (`Dockerfile`, Compose, proxy declarations), and `packages` (`root`, `manifest`, `ecosystem`, `manager`).
- Dynamic routes and unknown directives are omitted from `routes` and flagged via `warnings`; all outputs represent **declared intent**, never runtime host observations.

### Sukant (Frontend, Reports & Evaluation)
- Consume `yash/fixtures/labels.json` (23 scenarios: 5 benign, 7 positive, 11 unsupported/incomplete) and `tests/test_y08.py`.
- Findings keep `severity` and `confidence` independent, `evidence_refs` strictly `[masked]`, `coverage` status explicit with gap reasons, and `rescan` outputs separated into `remaining_findings`, `newly_observed_findings`, `no_longer_observed_findings`, and `uncomparable_findings`.

---

## F. Y09 Integration Readiness Addendum
See [INTEGRATION_READINESS.md](INTEGRATION_READINESS.md) for the full compatibility matrix, real-Semgrep recorded-response adapter (`compatibility.adapt_real_semgrep_output`), C2/C4 blocker analysis, and Stage A–H production integration plan (380/380 tests passing; Pushkar review and production wiring `PENDING`).
