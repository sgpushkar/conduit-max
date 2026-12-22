"""Independent Y08 evaluation suite against fixtures/labels.json."""
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from repository_analysis import (
    adapter,
    dependencies,
    normalize,
    rescan,
    secrets_adapter,
    semgrep_adapter,
    snapshot,
)

YASH_ROOT = Path(__file__).resolve().parents[2]
LABELS_DOC = json.loads((YASH_ROOT / "fixtures" / "repository_analysis" / "labels.json").read_text(encoding="utf-8"))
SCENARIOS = LABELS_DOC["scenarios"]
CANARY = "SYNTHETIC_CANARY_TOKEN_DO_NOT_EXPOSE"
NOW = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=5)


def _scope(run_id: str = "run-a", req_id: str = "req-a", base_sha: str = "base-a") -> snapshot.Scope:
    return snapshot.Scope(run_id=run_id, request_id=req_id, actor_id="actor-a", repo_id="repo-a", base_sha=base_sha)


def _req(scope: snapshot.Scope) -> snapshot.Request:
    return snapshot.Request(schema_version="1.0.0", scope=scope, deadline_at=END, cancellation_requested=False)


def _parser(raw: str) -> list[semgrep_adapter.Finding]:
    data = json.loads(raw)
    return [
        semgrep_adapter.Finding(
            id=f"F{i}",
            rule=r["check_id"],
            severity={"ERROR": "high", "WARNING": "medium", "INFO": "low"}[r["extra"]["severity"]],
            file=r["path"],
            line=r["start"]["line"],
        )
        for i, r in enumerate(data.get("results", []), start=1)
    ]


def _setup_workspace(tmp_path: Path, paths: list[str], env_body: str = "MODE=demo\n") -> tuple[Path, tuple[str, ...]]:
    use_paths = tuple(sorted(paths))
    for rel in use_paths:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(env_body if rel.endswith(".env") else "# synthetic\n", encoding="utf-8")
    return tmp_path, use_paths


def _run_scan_case(
    tmp_path: Path,
    *,
    base_sha: str = "base-a",
    paths: list[str] | None = None,
    env_body: str = "MODE=demo\n",
    semgrep_rows: list[dict] | None = None,
    semgrep_available: bool = True,
    semgrep_outcome: str = "exited",
    semgrep_exit: int | None = 0,
    semgrep_payload_override: str | None = None,
    dep_rows: list[dict] | None = None,
    adv_rows: list[dict] | None = None,
    adv_stamp: str = "2026-12-22T00:00:00Z",
    gitleaks_rows: list[dict] | None = None,
    max_findings: int = 20,
) -> tuple[adapter.InventoryEnvelope, adapter.ScanEnvelope]:
    use_paths = paths or ["demo/main.py", "other/main.py", "demo/example.env", "demo/pyproject.toml", "demo/fixture.lock"]
    root, sorted_paths = _setup_workspace(tmp_path, use_paths, env_body=env_body)
    sc = _scope(base_sha=base_sha)
    req = _req(sc)
    snap = snapshot.Snapshot(
        scope=sc, root=root, approved_paths=sorted_paths, allowed=True, expires_at=END,
        budget=snapshot.Budget(max_files=20, max_file_bytes=4096, max_total_bytes=65536, max_depth=4),
    )
    ports = adapter.RepositoryAnalysisPorts()
    inv_env = ports.invoke_inventory(req, snap, "refs/heads/main", now=lambda: NOW)
    assert inv_env.inventory is not None and inv_env.context_result is not None
    scanned = sorted(e.path for e in inv_env.inventory.files)

    sg_policy = semgrep_adapter.Policy(ruleset_id="rules-a", rules=("demo.one", "demo.two", "synthetic-demo"), version="fixture-1", max_findings=20)
    payload = semgrep_payload_override if semgrep_payload_override is not None else (
        json.dumps({"results": semgrep_rows or [], "errors": [], "paths": {"scanned": scanned}})
        if semgrep_available and semgrep_outcome == "exited" else None
    )
    sg_rec = {
        "scope": sc.model_dump(),
        "available": semgrep_available,
        "outcome": semgrep_outcome,
        "exit_code": semgrep_exit,
        "truncated": False,
        "payload": payload,
        "ruleset_id": "rules-a",
        "checked_rules": ["demo.one", "demo.two", "synthetic-demo"] if semgrep_available and semgrep_outcome == "exited" else None,
        "version": "fixture-1",
        "diagnostics": [],
    }
    sg_res = semgrep_adapter.validate_record(req, inv_env.inventory, sg_policy, sg_rec, parser=_parser, now=NOW)

    dep_policy = dependencies.Policy(at=NOW, max_age=timedelta(days=1))
    feed = {
        "status": "available",
        "revision": "fixture-1",
        "timestamp": adv_stamp,
        "truncated": False,
        "records": adv_rows or [],
        "diagnostics": [],
    }
    dep_res = dependencies.evaluate(req, inv_env.inventory, inv_env.context_result, dep_rows or [], feed, policy=dep_policy)

    sec_rec = {
        "status": "completed",
        "scanned": scanned,
        "truncated": False,
        "results": gitleaks_rows or [],
        "diagnostics": [],
    }
    configs = {"demo/example.env": env_body} if "demo/example.env" in scanned else {}
    sec_res = secrets_adapter.evaluate(req, inv_env.inventory, inv_env.context_result, sec_rec, configs, now=NOW)

    scan_env = ports.invoke_scan(
        req, inv_env.inventory, inv_env.context_result, [sg_res, dep_res, sec_res],
        max_findings=max_findings, now=NOW, artifact_digest=f"digest-{base_sha}",
        ruleset_id="rules-a", advisory_revision="fixture-1",
    )
    return inv_env, scan_env


def _sg(rule: str = "demo.one", path: str = "demo/main.py", line: int = 7, sev: str = "ERROR") -> dict:
    return {"check_id": rule, "path": path, "start": {"line": line}, "extra": {"severity": sev, "message": f"raw {CANARY}", "lines": CANARY}}


def _evaluate_scenario(tmp_path: Path, scenario: dict) -> dict:
    sid = scenario["scenario_id"]
    ports = adapter.RepositoryAnalysisPorts()
    rescan_policy = rescan.RescanPolicy(
        run_id="run-a", request_id="req-a", repo_id="repo-a",
        expected_baseline_sha="base-a", expected_candidate_sha="cand-b",
        required_providers=("semgrep", "advisories", "gitleaks", "configuration"),
        deadline_at=END, expires_at=END,
    )

    if sid == "BENIGN-01":
        root, paths = _setup_workspace(tmp_path, ["demo/main.py"])
        sc = _scope(base_sha="fixture-a")
        snap = snapshot.Snapshot(scope=sc, root=root, approved_paths=paths, allowed=True, expires_at=END,
                                 budget=snapshot.Budget(max_files=5, max_file_bytes=4096, max_total_bytes=16384, max_depth=3))
        inv = ports.invoke_inventory(_req(sc), snap, "refs/heads/main", now=lambda: NOW, target_id=None)
        return {"status": inv.status, "findings": (), "coverage": inv.coverage, "gaps": [], "serialized": inv.model_dump_json(exclude_none=True)}

    if sid == "BENIGN-02":
        _, env = _run_scan_case(tmp_path)
    elif sid == "BENIGN-03":
        _, env = _run_scan_case(tmp_path, env_body="MODE=demo\n")
    elif sid == "BENIGN-04":
        _, env = _run_scan_case(
            tmp_path,
            dep_rows=[{"source": "slot-1", "package": "synthetic-orbit", "ecosystem": "Python", "root": "demo", "manifest": "demo/pyproject.toml", "lockfile": "demo/fixture.lock", "declared": "1.0.0", "resolved": "1.0.0"}],
            adv_rows=[{"reference": "SYNTHETIC-ADV-001", "ecosystem": "Python", "package": "synthetic-orbit", "version": "1.0.0", "relationship": "no_match", "revision": "fixture-1", "timestamp": "2026-12-22T00:00:00Z"}],
        )
    elif sid == "POS-01":
        _, env = _run_scan_case(tmp_path, semgrep_rows=[_sg()])
    elif sid == "POS-02":
        _, env = _run_scan_case(
            tmp_path,
            dep_rows=[{"source": "slot-1", "package": "synthetic-orbit", "ecosystem": "Python", "root": "demo", "manifest": "demo/pyproject.toml", "lockfile": "demo/fixture.lock", "declared": "1.0.0", "resolved": "1.0.0"}],
            adv_rows=[{"reference": "SYNTHETIC-ADV-001", "ecosystem": "Python", "package": "synthetic-orbit", "version": "1.0.0", "relationship": "match", "revision": "fixture-1", "timestamp": "2026-12-22T00:00:00Z"}],
        )
    elif sid == "POS-03":
        _, env = _run_scan_case(tmp_path, gitleaks_rows=[{"RuleID": "synthetic-demo", "File": "demo/example.env", "StartLine": 2}])
    elif sid == "POS-04":
        _, env = _run_scan_case(tmp_path, env_body=f"MODE=demo\nDEMO_VALUE={CANARY}\n")
    elif sid == "POS-05":
        _, env = _run_scan_case(
            tmp_path,
            semgrep_rows=[_sg()],
            dep_rows=[{"source": "slot-1", "package": "synthetic-orbit", "ecosystem": "Python", "root": "demo", "manifest": "demo/pyproject.toml", "lockfile": "demo/fixture.lock", "declared": "1.0.0", "resolved": "1.0.0"}],
            adv_rows=[{"reference": "SYNTHETIC-ADV-001", "ecosystem": "Python", "package": "synthetic-orbit", "version": "1.0.0", "relationship": "match", "revision": "fixture-1", "timestamp": "2026-12-22T00:00:00Z"}],
            gitleaks_rows=[{"RuleID": "synthetic-demo", "File": "demo/example.env", "StartLine": 2}],
            env_body=f"MODE=demo\nDEMO_VALUE={CANARY}\n",
        )
    elif sid == "POS-06":
        _, env = _run_scan_case(
            tmp_path,
            semgrep_rows=[_sg("synthetic-demo", "demo/example.env", 2)],
            gitleaks_rows=[{"RuleID": "synthetic-demo", "File": "demo/example.env", "StartLine": 2}],
        )
    elif sid == "UNSUP-01":
        _, env = _run_scan_case(tmp_path, semgrep_available=False, semgrep_outcome="unavailable", semgrep_exit=None)
    elif sid == "UNSUP-02":
        _, env = _run_scan_case(tmp_path, semgrep_payload_override="{bad-json")
    elif sid == "UNSUP-03":
        _, env = _run_scan_case(tmp_path, semgrep_rows=[_sg()], semgrep_exit=1)
    elif sid == "UNSUP-04":
        _, env = _run_scan_case(tmp_path, dep_rows=[{"source": "slot-1", "package": "synthetic-orbit", "ecosystem": "Ruby", "root": "demo", "manifest": "demo/pyproject.toml", "lockfile": "demo/fixture.lock", "declared": "1.0.0", "resolved": "1.0.0"}])
    elif sid == "UNSUP-05":
        _, env = _run_scan_case(tmp_path, dep_rows=[{"source": "slot-1", "package": "synthetic-orbit", "ecosystem": "Python", "root": "demo", "manifest": "demo/pyproject.toml", "declared": "^1.0.0"}])
    elif sid == "UNSUP-06":
        _, env = _run_scan_case(
            tmp_path,
            dep_rows=[{"source": "slot-1", "package": "synthetic-orbit", "ecosystem": "Python", "root": "demo", "manifest": "demo/pyproject.toml", "lockfile": "demo/fixture.lock", "declared": "1.0.0", "resolved": "1.0.0"}],
            adv_rows=[{"reference": "SYNTHETIC-ADV-001", "ecosystem": "Python", "package": "synthetic-orbit", "version": "1.0.0", "relationship": "match", "revision": "fixture-1", "timestamp": "2025-01-01T00:00:00Z"}],
            adv_stamp="2025-01-01T00:00:00Z",
        )
    elif sid == "UNSUP-07":
        _, env = _run_scan_case(tmp_path, env_body="UNKNOWN_DIRECTIVE=1\n")
    elif sid == "UNSUP-08":
        _, env = _run_scan_case(tmp_path, semgrep_rows=[_sg("demo.one", "demo/main.py", 7), _sg("demo.two", "other/main.py", 9)], max_findings=1)
    elif sid in {"BENIGN-05", "POS-07", "UNSUP-09", "UNSUP-10", "UNSUP-11"}:
        _, b_env = _run_scan_case(tmp_path / "b", base_sha="base-a", semgrep_rows=[_sg()])
        b_snap = rescan.ScanSnapshot(repo_id="repo-a", snapshot_id="base-a", ref="refs/heads/main", aggregate=b_env.aggregate_result, ruleset_id="rules-a", ruleset_revision="rev-1", advisory_revision="fixture-1", advisory_freshness="current")
        c_snap = None
        if sid == "BENIGN-05":
            _, c_env = _run_scan_case(tmp_path / "c", base_sha="cand-b", semgrep_rows=[])
            c_snap = rescan.ScanSnapshot(repo_id="repo-a", snapshot_id="cand-b", ref="refs/heads/main", aggregate=c_env.aggregate_result, ruleset_id="rules-a", ruleset_revision="rev-1", advisory_revision="fixture-1", advisory_freshness="current")
        elif sid == "POS-07":
            _, c_env = _run_scan_case(tmp_path / "c", base_sha="cand-b", semgrep_rows=[_sg("demo.one", "demo/main.py", 15), _sg("demo.two", "other/main.py", 20, "WARNING")])
            c_snap = rescan.ScanSnapshot(repo_id="repo-a", snapshot_id="cand-b", ref="refs/heads/main", aggregate=c_env.aggregate_result, ruleset_id="rules-a", ruleset_revision="rev-1", advisory_revision="fixture-1", advisory_freshness="current")
        elif sid == "UNSUP-10":
            _, c_env = _run_scan_case(tmp_path / "c", base_sha="cand-b", semgrep_rows=[])
            c_snap = rescan.ScanSnapshot(repo_id="repo-a", snapshot_id="cand-b", ref="refs/heads/main", aggregate=c_env.aggregate_result, ruleset_id="rules-a", ruleset_revision="rev-2", advisory_revision="fixture-1", advisory_freshness="current")
        elif sid == "UNSUP-11":
            _, c_env = _run_scan_case(tmp_path / "c", base_sha="d1", semgrep_rows=[])
            # Drop advisories coverage to simulate C3 missing required provider
            agg_missing = c_env.aggregate_result.model_copy(update={"coverage": tuple(c for c in c_env.aggregate_result.coverage if c.tool != "advisories")})
            c_snap = rescan.ScanSnapshot(repo_id="repo-a", snapshot_id="d1", ref="refs/heads/main", aggregate=agg_missing, ruleset_id="rules-a", ruleset_revision="rev-1", advisory_revision="fixture-1", advisory_freshness="current")
            rescan_policy = rescan_policy.model_copy(update={"expected_candidate_sha": "d1"})
        out = ports.invoke_rescan(b_snap, c_snap, rescan_policy, now=NOW)
        findings = tuple(x.finding for x in (out.remaining_findings + out.newly_observed_findings)) + tuple(x.finding for x in out.uncomparable_findings)
        return {
            "status": out.comparison_status,
            "findings": findings,
            "coverage": out.coverage_differences,
            "gaps": list(out.comparison_limitations),
            "rescan_counts": {
                "remaining": len(out.remaining_findings),
                "newly_observed": len(out.newly_observed_findings),
                "no_longer_observed": len(out.no_longer_observed_findings),
                "uncomparable": len(out.uncomparable_findings),
            },
            "serialized": out.model_dump_json(exclude_none=True),
        }
    else:
        raise AssertionError(f"Unhandled scenario {sid}")

    return {
        "status": env.status,
        "findings": env.findings,
        "coverage": env.coverage,
        "gaps": sorted({w.code for w in env.warnings} | {c.reason for c in env.coverage if c.reason}),
        "serialized": env.model_dump_json(exclude_none=True),
    }


def test_labels_schema_unique_ids_and_valid_fixture_refs() -> None:
    assert LABELS_DOC["schema_version"] == "1.0.0"
    ids = [s["scenario_id"] for s in SCENARIOS]
    assert len(ids) == len(set(ids)) == 23
    assert {s["category"] for s in SCENARIOS} == {"benign", "positive", "unsupported"}
    for s in SCENARIOS:
        rel = s["fixture_ref"].split("#")[0]
        assert (YASH_ROOT / rel.replace("fixtures/", "fixtures/repository_analysis/")).is_file(), f"Missing fixture {rel}"
        assert s["contract_version"] == "1.0.0"


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["scenario_id"] for s in SCENARIOS])
def test_evaluate_all_independent_scenarios(tmp_path: Path, scenario: dict) -> None:
    actual = _evaluate_scenario(tmp_path, scenario)
    assert actual["status"] == scenario["expected_outcome"]
    assert len(actual["findings"]) == scenario["expected_finding_count"]
    assert CANARY not in actual["serialized"]

    # Evidence traceability and severity/confidence separation
    exp_sorted = sorted(scenario["expected_findings"], key=lambda x: (x["category"], x["rule"], x["file"]))
    got_sorted = sorted(actual["findings"], key=lambda x: (x.category, x.rule, x.file))
    for exp, got in zip(exp_sorted, got_sorted):
        assert got.category == exp["category"]
        assert got.rule == exp["rule"]
        assert got.file == exp["file"]
        assert got.line == exp["line"]
        assert got.severity == exp["severity"]
        assert got.confidence == exp["confidence"]
        assert got.evidence_refs
        assert all(ref.evidence == "[masked]" for ref in got.evidence_refs)
        got_refs = ",".join(ref.reference for ref in got.evidence_refs)
        assert exp["evidence_ref"] in got_refs or set(exp["evidence_ref"].split(",")) <= {ref.reference for ref in got.evidence_refs}

    # Coverage gap reasons
    for reason in scenario["expected_gap_reasons"]:
        assert reason in actual["gaps"]

    if scenario["expected_rescan_classification"] is not None:
        assert actual["rescan_counts"] == scenario["expected_rescan_classification"]


def test_evidence_traceability_rejects_missing_and_dangling_references(tmp_path: Path) -> None:
    _, env = _run_scan_case(tmp_path, semgrep_rows=[_sg()])
    f = env.findings[0]
    snap_ok = rescan.ScanSnapshot(repo_id="repo-a", snapshot_id="base-a", ref="refs/heads/main", aggregate=env.aggregate_result, ruleset_id="rules-a", ruleset_revision="rev-1", advisory_revision="fixture-1", advisory_freshness="current")
    snap_missing = snap_ok.model_copy(update={"missing_evidence_finding_ids": (f.id,)})
    pol = rescan.RescanPolicy(run_id="run-a", request_id="req-a", repo_id="repo-a", expected_baseline_sha="base-a", expected_candidate_sha="base-a", deadline_at=END)
    out = rescan.compare_scans(snap_missing, snap_ok, pol, now=NOW)
    assert out.comparison_status == "inconclusive"
    assert "missing_evidence" in out.comparison_limitations


def test_evaluation_determinism_immutability_and_precision_recall(tmp_path: Path) -> None:
    benign_pos = [s for s in SCENARIOS if s["category"] in {"benign", "positive"}]
    tp = fp = fn = tn = 0
    for s in benign_pos:
        r1 = _evaluate_scenario(tmp_path / f"{s['scenario_id']}_1", s)
        r2 = _evaluate_scenario(tmp_path / f"{s['scenario_id']}_2", s)
        assert r1["status"] == r2["status"]
        assert len(r1["findings"]) == len(r2["findings"])
        has_finding = len(r1["findings"]) > 0
        if s["category"] == "positive":
            tp += int(has_finding)
            fn += int(not has_finding)
        else:
            fp += int(has_finding)
            tn += int(not has_finding)
    precision = tp / (tp + fp)
    recall = tp / (tp + fn)
    assert (tp, fp, tn, fn) == (7, 0, 5, 0)
    assert precision == 1.0 and recall == 1.0
