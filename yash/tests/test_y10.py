"""Y10 integrated repository analysis and security scanning validation tests."""
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from repository_analysis import (
    adapter,
    compatibility,
    dependencies,
    inventory as repo_inv,
    rescan,
    secrets_adapter,
    semgrep_adapter,
    snapshot,
)

ORCHESTR_DIR = Path(__file__).resolve().parents[2] / "orchestr"
if str(ORCHESTR_DIR) not in sys.path:
    sys.path.insert(0, str(ORCHESTR_DIR))

from app.agents import scanner as prod_scanner  # noqa: E402
from app.agents import tester as prod_tester  # noqa: E402
from app.models import schemas as prod_schemas  # noqa: E402

NOW = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=5)
CANARY = "SYNTHETIC_Y10_CANARY_DO_NOT_EXPOSE"


def _scope(base_sha: str = "a" * 40) -> snapshot.Scope:
    return snapshot.Scope(run_id="run-y10", request_id="req-y10", actor_id="actor-y10", repo_id="repo-y10", base_sha=base_sha)


def _req(scope: snapshot.Scope) -> snapshot.Request:
    return snapshot.Request(schema_version="1.0.0", scope=scope, deadline_at=END, cancellation_requested=False)


def test_y10_repository_analysis_positive_and_negative(tmp_path: Path) -> None:
    repo = tmp_path / "inert_repo"
    repo.mkdir()
    files = {
        "api/app.py": "# python service\n",
        "api/pyproject.toml": "[project]\nname='demo'\n",
        "web/package.json": "{\"name\":\"web\"}\n",
        "tests/test_app.py": "# test\n",
        "Dockerfile": "FROM python:3.13-slim\nEXPOSE 8000\n",
        "compose.yaml": "services:\n  api:\n    ports:\n      - '8000:8000'\n",
    }
    for rel, content in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    decls = json.dumps({
        "files": [
            {"path": "api/app.py", "framework": "FastAPI", "entry_point": True, "routes": [{"kind": "static", "path": "/health"}], "ports": [8000]},
            {"path": "web/package.json", "manager": "npm"},
        ]
    })
    sc = _scope()
    snap = snapshot.Snapshot(
        scope=sc, root=repo, approved_paths=tuple(sorted(files)), allowed=True, expires_at=END,
        budget=snapshot.Budget(max_files=20, max_file_bytes=4096, max_total_bytes=65536, max_depth=4),
    )
    env = adapter.RepositoryAnalysisPorts().invoke_inventory(_req(sc), snap, "refs/heads/main", decls, now=lambda: NOW)
    assert env.status == "completed"
    ctx = env.repo_context
    assert ctx is not None
    assert "Python" in ctx.languages
    assert "FastAPI" in ctx.frameworks
    assert "api/app.py" in ctx.entry_points
    assert "/health" in ctx.routes
    assert 8000 in ctx.declared_ports
    assert "Dockerfile" in ctx.configs and "compose.yaml" in ctx.configs
    assert "tests" in ctx.test_roots

    # Negative: empty repo and oversized file
    empty_snap = snapshot.Snapshot(
        scope=sc, root=repo, approved_paths=(), allowed=True, expires_at=END,
        budget=snapshot.Budget(max_files=20, max_file_bytes=4096, max_total_bytes=65536, max_depth=4),
    )
    empty_env = adapter.RepositoryAnalysisPorts().invoke_inventory(_req(sc), empty_snap, "refs/heads/main", now=lambda: NOW)
    assert empty_env.status == "completed"
    assert empty_env.repo_context.languages == ()

    # Oversized file
    (repo / "big.txt").write_text("x" * 5000, encoding="utf-8")
    big_snap = snapshot.Snapshot(
        scope=sc, root=repo, approved_paths=("big.txt",), allowed=True, expires_at=END,
        budget=snapshot.Budget(max_files=20, max_file_bytes=100, max_total_bytes=65536, max_depth=4),
    )
    big_inv = snapshot.inventory(_req(sc), big_snap, now=lambda: NOW)
    assert big_inv.status == "incomplete"
    assert any(g.reason == "oversized" for g in big_inv.gaps)


def test_y10_production_scanner_boundary_and_live_tool_absence(tmp_path: Path) -> None:
    # Live semgrep is not installed in this environment
    if prod_scanner._resolve_semgrep() is None:
        res = asyncio.run(prod_scanner.scan(tmp_path))
        assert res.status == "unavailable"

    # Legacy parse_semgrep compatibility with compatibility.legacy_parse_semgrep_projection
    raw = json.dumps({
        "results": [{
            "check_id": "demo.one",
            "path": "api/app.py",
            "start": {"line": 7},
            "extra": {"severity": "ERROR", "message": "sqli", "lines": CANARY},
        }],
        "errors": [],
    })
    prod_findings = prod_scanner.parse_semgrep(raw)
    compat_findings = compatibility.legacy_parse_semgrep_projection(raw)
    assert len(prod_findings) == len(compat_findings) == 1
    assert prod_findings[0].file == compat_findings[0].file == "api/app.py"
    assert prod_findings[0].line == compat_findings[0].line == 7
    assert prod_findings[0].rule == compat_findings[0].rule == "demo.one"
    assert prod_findings[0].severity == compat_findings[0].severity == "high"


def test_y10_production_schemas_coder_and_tester_compatibility(tmp_path: Path) -> None:
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "main.py").write_text("x = 1\n", encoding="utf-8")
    sc = _scope("b" * 40)
    req = _req(sc)
    snap = snapshot.Snapshot(
        scope=sc, root=tmp_path, approved_paths=("demo/main.py",), allowed=True, expires_at=END,
        budget=snapshot.Budget(max_files=10, max_file_bytes=4096, max_total_bytes=16384, max_depth=4),
    )
    ports = adapter.RepositoryAnalysisPorts()
    inv_env = ports.invoke_inventory(req, snap, "refs/heads/main", now=lambda: NOW)
    sg_pol = semgrep_adapter.Policy(ruleset_id="rules-a", rules=("demo.one",), version="fixture-1", max_findings=10)
    sg_rec = {
        "scope": sc.model_dump(),
        "available": True,
        "outcome": "exited",
        "exit_code": 0,
        "truncated": False,
        "payload": json.dumps({
            "results": [{"check_id": "demo.one", "path": "demo/main.py", "start": {"line": 1}, "extra": {"severity": "ERROR", "message": "m", "lines": CANARY}}],
            "errors": [],
            "paths": {"scanned": ["demo/main.py"]},
        }),
        "ruleset_id": "rules-a",
        "checked_rules": ["demo.one"],
        "version": "fixture-1",
        "diagnostics": [],
    }
    sg = semgrep_adapter.validate_record(req, inv_env.inventory, sg_pol, sg_rec, parser=compatibility.legacy_parse_semgrep_projection, now=NOW)
    dep = dependencies.evaluate(req, inv_env.inventory, inv_env.context_result, [], {"status": "available", "revision": "fixture-1", "timestamp": "2026-12-22T00:00:00Z", "truncated": False, "records": [], "diagnostics": []}, policy=dependencies.Policy(at=NOW, max_age=timedelta(days=1)))
    sec = secrets_adapter.evaluate(req, inv_env.inventory, inv_env.context_result, {"status": "completed", "scanned": ["demo/main.py"], "truncated": False, "results": [], "diagnostics": []}, {}, now=NOW)
    scan_env = ports.invoke_scan(req, inv_env.inventory, inv_env.context_result, [sg, dep, sec], max_findings=10, now=NOW)
    assert CANARY not in scan_env.model_dump_json(exclude_none=True)

    # Project to production orchestr/app/models/schemas.py::Finding & ScanResult
    legacy_proj = adapter.to_legacy_scan_result(scan_env)
    prod_scan = prod_schemas.ScanResult.model_validate(legacy_proj.model_dump())
    assert prod_scan.status == "ok"
    assert len(prod_scan.findings) == 1
    assert CANARY not in prod_scan.model_dump_json()

    # Verify compatibility with tester.verify_rescan (coder.extract_windowed_context requires httpx via app.services.llm)
    ok, _ = prod_tester.verify_rescan(prod_scan.findings, [], ["demo/main.py"])
    assert ok is True
    still_bad, _ = prod_tester.verify_rescan(prod_scan.findings, prod_scan.findings, ["demo/main.py"])
    assert still_bad is False


@pytest.mark.parametrize("case_id", ["A_remaining", "B_cleared", "C_new", "D_failed", "E_incomplete", "F_rules", "G_snapshot", "H_moved", "I_truncated"])
def test_y10_rescan_scenarios_a_through_i(tmp_path: Path, case_id: str) -> None:
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "main.py").write_text("x = 1\n", encoding="utf-8")

    def make_snap(sha: str, rows: list[dict], *, outcome: str = "exited", exit_code: int = 0, ruleset_rev: str = "rev-1", max_f: int = 10) -> rescan.ScanSnapshot:
        sc = _scope(sha)
        req = _req(sc)
        snap = snapshot.Snapshot(
            scope=sc, root=tmp_path, approved_paths=("demo/main.py",), allowed=True, expires_at=END,
            budget=snapshot.Budget(max_files=10, max_file_bytes=4096, max_total_bytes=16384, max_depth=4),
        )
        ports = adapter.RepositoryAnalysisPorts()
        inv_env = ports.invoke_inventory(req, snap, "refs/heads/main", now=lambda: NOW)
        sg_pol = semgrep_adapter.Policy(ruleset_id="rules-a", rules=("demo.one", "demo.two"), version="fixture-1", max_findings=10)
        sg_rec = {
            "scope": sc.model_dump(), "available": True, "outcome": outcome, "exit_code": exit_code,
            "truncated": False, "ruleset_id": "rules-a", "checked_rules": ["demo.one", "demo.two"],
            "version": "fixture-1", "diagnostics": [],
            "payload": json.dumps({"results": rows, "errors": [], "paths": {"scanned": ["demo/main.py"]}}) if outcome == "exited" else None,
        }
        sg = semgrep_adapter.validate_record(req, inv_env.inventory, sg_pol, sg_rec, parser=compatibility.legacy_parse_semgrep_projection, now=NOW)
        dep = dependencies.evaluate(req, inv_env.inventory, inv_env.context_result, [], {"status": "available", "revision": "fixture-1", "timestamp": "2026-12-22T00:00:00Z", "truncated": False, "records": [], "diagnostics": []}, policy=dependencies.Policy(at=NOW, max_age=timedelta(days=1)))
        sec = secrets_adapter.evaluate(req, inv_env.inventory, inv_env.context_result, {"status": "completed", "scanned": ["demo/main.py"], "truncated": False, "results": [], "diagnostics": []}, {}, now=NOW)
        env = ports.invoke_scan(req, inv_env.inventory, inv_env.context_result, [sg, dep, sec], max_findings=max_f, now=NOW)
        return rescan.ScanSnapshot(repo_id="repo-y10", snapshot_id=sha, ref="refs/heads/main", aggregate=env.aggregate_result, ruleset_id="rules-a", ruleset_revision=ruleset_rev, advisory_revision="fixture-1", advisory_freshness="current")

    r1 = {"check_id": "demo.one", "path": "demo/main.py", "start": {"line": 1}, "extra": {"severity": "ERROR", "message": "m", "lines": "x"}}
    r2 = {"check_id": "demo.two", "path": "demo/main.py", "start": {"line": 5}, "extra": {"severity": "WARNING", "message": "m", "lines": "y"}}
    base = make_snap("a" * 40, [r1])
    pol = rescan.RescanPolicy(run_id="run-y10", request_id="req-y10", repo_id="repo-y10", expected_baseline_sha="a" * 40, expected_candidate_sha="b" * 40, required_providers=("semgrep", "advisories", "gitleaks", "configuration"), deadline_at=END)

    if case_id == "A_remaining":
        out = rescan.compare_scans(base, make_snap("b" * 40, [r1]), pol, now=NOW)
        assert out.comparison_status == "completed" and len(out.remaining_findings) == 1
    elif case_id == "B_cleared":
        out = rescan.compare_scans(base, make_snap("b" * 40, []), pol, now=NOW)
        assert out.comparison_status == "completed" and len(out.no_longer_observed_findings) == 1
    elif case_id == "C_new":
        out = rescan.compare_scans(base, make_snap("b" * 40, [r1, r2]), pol, now=NOW)
        assert out.comparison_status == "completed" and len(out.newly_observed_findings) == 1
    elif case_id == "D_failed":
        out = rescan.compare_scans(base, make_snap("b" * 40, [], outcome="failed", exit_code=2), pol, now=NOW)
        assert out.comparison_status == "inconclusive" and not out.no_longer_observed_findings
    elif case_id == "E_incomplete":
        out = rescan.compare_scans(base, make_snap("b" * 40, [], exit_code=1), pol, now=NOW)
        assert out.comparison_status == "inconclusive" and not out.no_longer_observed_findings
    elif case_id == "F_rules":
        out = rescan.compare_scans(base, make_snap("b" * 40, [], ruleset_rev="rev-2"), pol, now=NOW)
        assert out.comparison_status == "inconclusive" and "ruleset_changed" in out.comparison_limitations
    elif case_id == "G_snapshot":
        out = rescan.compare_scans(base, make_snap("c" * 40, []), pol, now=NOW)
        assert out.comparison_status == "failed" and "snapshot_relationship_invalid" in out.comparison_limitations
    elif case_id == "H_moved":
        moved = {**r1, "start": {"line": 12}}
        out = rescan.compare_scans(base, make_snap("b" * 40, [moved]), pol, now=NOW)
        assert out.comparison_status == "completed" and out.remaining_findings[0].match_kind == "moved_line"
    elif case_id == "I_truncated":
        out = rescan.compare_scans(base, make_snap("b" * 40, [r1, r2], max_f=1), pol, now=NOW)
        assert out.comparison_status == "inconclusive" and "candidate_truncated" in out.comparison_limitations
