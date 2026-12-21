# CONDUIT — Y09 Integration Readiness & Real-Tool Compatibility

**Owner:** Yash Desai · **Branch:** `feat/yash-repository-analysis-security-scanner` · **Contract:** `1.0.0`  
**Independent Implementation:** `LOCALLY TESTED` · **Independent Review:** `PENDING` (Pushkar) · **Production Integration:** `PENDING`

---

## 1. Current Implementation Status
Y01–Y08 are complete and locally validated (`373` passing tests, `23/23` synthetic evaluation scenarios matched, zero canary leaks). Y09 adds `compatibility.py`, `fixtures/compatibility.json`, `tests/test_y09.py`, and this readiness assessment strictly inside `yash/`.

## 2. Existing Production Architecture (Read-Only Audit)
- **Scanner boundary:** `orchestr/app/agents/scanner.py` (`_resolve_semgrep`, `parse_semgrep`, `scan(workdir, run=None)`). `parse_semgrep` defaults absent `results` to `[]` and ignores `errors` / nonzero exits (Audit A2).
- **Cloning & orchestration:** `orchestr/app/services/orchestrator.py` (`Pipeline.clone`, `Pipeline.head_sha`, `Pipeline.scan`, `Orchestrator._execute`).
- **Context & safety:** `orchestr/app/agents/coder.py` (`extract_windowed_context` requires `file`, `line`, `rule`, `severity`).
- **Rescan:** `orchestr/app/agents/tester.py` (`verify_rescan(before, after, modified_files)` compares `(file, rule)` `Counter`s; `run_tests` calls `scanner.scan(workdir)`).
- **Models:** `orchestr/app/models/schemas.py` (`Finding`, `ScanResult`, `Run`, `CheckResult`, `TestReport`).
- **Missing proposed paths:** `orchestr/app/agents/repo_analyzer.py` (`False`) and `orchestr/app/graph/nodes.py` (`False`) do not exist yet. `orchestr/tests/test_improvements.py` exists (`True`).

## 3. Independent-to-Production Compatibility Matrix

| Concept | Production (`schemas.py` / `orchestrator.py`) | Independent (`yash/repository_analysis`) | Classification | Notes / Owner |
|---|---|---|---|---|
| `AgentInput` | `Run` + `Pipeline.scan(workdir)` | `snapshot.Request` + `Snapshot` | `TRANSLATION_REQUIRED` | `compatibility.project_production_request` |
| `AgentOutput` | `ScanResult` / `TestReport` | `InventoryEnvelope`, `ScanEnvelope` | `CONTRACT_CHANGE_REQUIRED` | Shared `AgentOutput` not yet in `schemas.py` |
| `RepoContext` | Absent (only `Run.files`) | `inventory.RepoContext` | `CONTRACT_CHANGE_REQUIRED` | Proposed `repo_analyzer.py` |
| `Finding` | `schemas.Finding(id,rule,severity,file,line,message,evidence)` | `normalize.Finding` + `LegacyFindingProjection` | `TRANSLATION_REQUIRED` | `adapter.to_legacy_finding` preserves all legacy fields |
| `ScanResult` | `schemas.ScanResult(ok/unavailable/failed)` | `adapter.ScanEnvelope` + `LegacyScanResultProjection` | `TRANSLATION_REQUIRED` | `incomplete`/`cancelled` map to `failed` (never `ok`) |
| `ScanSnapshot` | `Run.base_sha` only | `rescan.ScanSnapshot` | `CONTRACT_CHANGE_REQUIRED` | Needs `ruleset_revision`, `advisory_revision`, `advisory_freshness`, `unsupported_roots` |
| `Coverage` | Absent | `snapshot.Coverage`, `coverage.Check` | `CONTRACT_CHANGE_REQUIRED` | Required to prevent empty-as-safe |
| `Error` | `Run.error: str`, `ScanResult.note: str` | `snapshot.Error` (redacted, typed) | `TRANSLATION_REQUIRED` | Sanitized `message_redacted` |
| Repo / Snapshot ID | `Run.repo_url`, `Run.base_sha` | `Scope.repo_id`, `Scope.base_sha` | `COMPATIBLE` | Bound at resolver |
| Rule / Advisory rev | `config.SEMGREP_CONFIG` only | `ruleset_id`, `ruleset_revision`, `advisory_revision` | `CONTRACT_CHANGE_REQUIRED` | Needed for comparable rescans |
| Evidence refs | `Finding.evidence: str` (`[:500]`) | `Support` (`[masked]`), `EvidenceRefProjection` | `TRANSLATION_REQUIRED` | Raw secrets stripped |
| Severity / Confidence | `Finding.severity` only | Separate `severity` and `confidence` | `COMPATIBLE` / `TRANSLATION_REQUIRED` | Confidence optional in legacy |
| File & Line | `Finding.file`, `Finding.line` | `Identity.file`, `Identity.line` | `COMPATIBLE` | Preserved for `coder` and `tester` |

## 4. Real-Tool Compatibility Findings
- **Semgrep (recorded-response compatibility):** `compatibility.adapt_real_semgrep_output` adapts real Semgrep CLI JSON (`version`, `time`, `end`, `extra.metadata`, `paths.skipped`, `skipped_rules`, `errors`) into Y03 `Recording`. Errors-only, skipped files/rules, and unknown severities (`CRITICAL`) are flagged `incomplete`, never clean. **Live Semgrep execution is NOT tested** (not authorized/installed in `yash/.venv`).
- **Dependencies (Y04):** Supports synthetic manifest/lockfile projections for Python, Node.js, Go, Rust, Maven. Real lockfile parsers (`poetry.lock`, `package-lock.json`, `go.sum`, `Cargo.lock`, `pom.xml`) and live OSV API/DB queries remain unimplemented.
- **Secrets & Config (Y05):** Supports masked Gitleaks projections and `.env`/JSON/Compose-projection checks. Raw YAML parsing requires Pushkar/team approval of a pinned safe YAML library (e.g., `PyYAML` `safe_load`); not installed without authorization.

## 5. Remaining Functional Gaps
- Real-source framework/entry-point/route AST extraction (Y02 currently uses path inference + synthetic declarations).
- Real lockfile parsing and ecosystem-specific version range resolution (Y04).
- Approved safe YAML parser for raw Compose/Kubernetes files (Y05).
- Live isolated container execution of Semgrep, OSV, and Gitleaks.

## 6. `ScanSnapshot` Contract Proposal
Add `ScanSnapshot` fields to shared Contract 1.0.0 / `schemas.py` (coordinated with Pushkar): `repo_id`, `snapshot_id`, `ref`, `ruleset_id`, `ruleset_revision`, `advisory_revision`, `advisory_freshness`, `artifact_digest`, `unsupported_roots`, `missing_evidence_finding_ids`. Preserve `remaining_findings`, `newly_observed_findings`, `no_longer_observed_findings`, `uncomparable_findings`, and `comparison_status` (`completed`/`inconclusive`/`failed`/`cancelled`), with no final verification verdict issued by `rescan.py`.

## 7. C2 and C4 Blocker Analysis
- **C2 (`BLOCKED`):** Requires Soham's `read_only` infrastructure inspection adapter (`target-a` observation) and Pushkar's runtime broker authorization/disconnect handling. **Next action:** Soham delivers `Observation` producer; Pushkar wires `inspecting_infra`. **Evidence:** Masked observation + disconnect gap with zero host mutation.
- **C4 (`BLOCKED`):** Requires Pushkar's event-bus sequence replay/gap reconciliation (`seq 2`, omit `3`, late `4` after cancellation) in `orchestrator.py` / `events.py`. **Next action:** Pushkar implements seq deduplication and terminal cancellation guard. **Evidence:** Reconciled event log, no duplicate effects, no resumed work.

## 8. Production Integration Sequence for Pushkar (Stages A–H)
- **Stage A (P0) — Contract alignment:** `orchestr/app/models/schemas.py` (`Finding`, `ScanResult`, `Run`) — add optional `Coverage`/`ScanSnapshot` fields. *Owner:* Pushkar. *Risk:* SSE/API serializer breakage. *Rollback:* Revert optional fields.
- **Stage B (P0) — Inventory & context:** Proposed `orchestr/app/agents/repo_analyzer.py` + `orchestr/app/services/orchestrator.py::Pipeline.clone`/`head_sha` — call `RepositoryAnalysisPorts.invoke_inventory`. *Owner:* Pushkar. *Risk:* Path budget mismatch. *Rollback:* Bypass `repo_analyzer` node.
- **Stage C (P0) — Scanner validation:** `orchestr/app/agents/scanner.py::scan` (`_resolve_semgrep`, `parse_semgrep`) — wrap with `compatibility.adapt_real_semgrep_output` + `semgrep_adapter.validate_record` + `to_legacy_scan_result`. *Owner:* Pushkar. *Risk:* Legacy `ok` vs `incomplete` handling. *Rollback:* Restore direct `parse_semgrep` return.
- **Stage D (P1) — Deps, secrets, config:** `orchestr/app/agents/scanner.py::scan` — wire Y04/Y05 adapters behind `RepositoryAnalysisPorts.invoke_scan`. *Owner:* Pushkar/Yash. *Rollback:* Disable optional adapters.
- **Stage E (P0) — Normalized findings & coverage:** `orchestr/app/services/orchestrator.py::Pipeline.scan` — propagate `ScanEnvelope` + `LegacyFindingProjection` to `coder.extract_windowed_context`. *Owner:* Pushkar. *Rollback:* Pass legacy `Finding` list only.
- **Stage F (P0) — Rescan port:** `orchestr/app/agents/tester.py::verify_rescan` & `run_tests` — call `RepositoryAnalysisPorts.invoke_rescan` with `ScanSnapshot`. *Owner:* Pushkar. *Risk:* `inconclusive` blocking auto-pass. *Rollback:* Fallback to `verify_rescan` Counter.
- **Stage G (P1) — Reporting:** `viewr/` / Sukant's report bundle — consume `findings`, `coverage`, `rescan_result`. *Owner:* Sukant/Pushkar. *Rollback:* Keep legacy `Run` projection.
- **Stage H (P0) — Regression & E2E:** `orchestr/tests/test_improvements.py` + memory/Redis worker E2E (C1–C4). *Owner:* Pushkar. *Rollback:* Revert feature wiring.

## 9–13. Ownership, Approvals, Evidence, Rollback & Priorities
- **Approvals needed:** Pushkar review of Y08 labels (Gate L) and `ScanSnapshot` contract; team approval before adding `PyYAML` or live tool images.
- **Priorities:** **P0** (Stages A, B, C, E, F, H — required for working E2E demo); **P1** (Stages D, G, real lockfile/YAML parsers); **P2** (AST framework/route extraction).
- **Test evidence:** Run `pytest tests/test_y09.py -q`, `pytest -q`, `python -m repository_analysis.demo --scenario C1`, and `pip check` from `yash/`.
