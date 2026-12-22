"""Independent Y07 tests for graph ports, rescan comparison, and C1/C3 scenarios."""
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from repository_analysis import (
    adapter,
    dependencies,
    inventory as repo_inv,
    normalize,
    rescan,
    secrets_adapter,
    semgrep_adapter,
    snapshot,
)

NOW = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=5)
FIX = json.loads((Path(__file__).resolve().parents[2] / "fixtures" / "repository_analysis" / "rescan.json").read_text(encoding="utf-8"))
CANARY = FIX["canary"]


def _scope(run_id: str = "run-a", req_id: str = "req-a", repo_id: str = "repo-a", base_sha: str = "base-a") -> snapshot.Scope:
    return snapshot.Scope(run_id=run_id, request_id=req_id, actor_id="actor-a", repo_id=repo_id, base_sha=base_sha)


def _request(scope: snapshot.Scope, *, cancelled: bool = False, deadline: datetime = END) -> snapshot.Request:
    return snapshot.Request(schema_version="1.0.0", scope=scope, deadline_at=deadline, cancellation_requested=cancelled)


def _build_tree(tmp_path: Path, paths: list[str] | None = None) -> tuple[Path, tuple[str, ...]]:
    use_paths = tuple(sorted(paths or FIX["paths"]))
    for rel in use_paths:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith(".env"):
            p.write_text(f"MODE=demo\nSECRET={CANARY}\n", encoding="utf-8")
        else:
            p.write_text("# synthetic fixture\n", encoding="utf-8")
    return tmp_path, use_paths


def _semgrep_parser(raw: str) -> list[semgrep_adapter.Finding]:
    data = json.loads(raw)
    out = []
    for i, r in enumerate(data.get("results", []), start=1):
        x = r.get("extra", {})
        out.append(semgrep_adapter.Finding(
            id=f"F{i}",
            rule=r["check_id"],
            severity={"ERROR": "high", "WARNING": "medium", "INFO": "low"}[x["severity"]],
            file=r["path"],
            line=r["start"]["line"],
        ))
    return out


def _make_semgrep(
    scope: snapshot.Scope,
    inv: snapshot.Inventory,
    rows: list[dict],
    *,
    available: bool = True,
    outcome: str = "exited",
    exit_code: int | None = 0,
    truncated: bool = False,
    ruleset_id: str = "rules-a",
) -> semgrep_adapter.Result:
    policy = semgrep_adapter.Policy(
        ruleset_id=ruleset_id,
        rules=tuple(FIX["rules"][:2]),
        version="fixture-1",
        max_findings=20,
    )
    scanned = sorted(e.path for e in inv.files)
    payload = json.dumps({"results": rows, "errors": [], "paths": {"scanned": scanned}}) if available and outcome == "exited" else None
    rec = {
        "scope": scope.model_dump(),
        "available": available,
        "outcome": outcome,
        "exit_code": exit_code,
        "truncated": truncated,
        "payload": payload,
        "ruleset_id": ruleset_id,
        "checked_rules": list(FIX["rules"][:2]),
        "version": "fixture-1",
        "diagnostics": [],
    }
    return semgrep_adapter.validate_record(
        _request(scope), inv, policy, rec, parser=_semgrep_parser, now=NOW,
    )


def _make_deps(
    scope: snapshot.Scope,
    inv: snapshot.Inventory,
    ctx: repo_inv.Result,
    *,
    version: str | None = "1.0.0",
    root: str = "demo",
    provider_status: str = "available",
    advisory_rev: str = "fixture-1",
    advisory_stamp: str = "2026-12-22T00:00:00Z",
    relationship: str = "match",
) -> dependencies.Result:
    policy = dependencies.Policy(at=NOW, max_age=timedelta(days=1))
    deps = []
    advs = []
    if version is not None:
        deps.append({
            "source": "slot-1",
            "package": "synthetic-orbit",
            "ecosystem": "Python",
            "root": root,
            "manifest": f"{root}/pyproject.toml",
            "lockfile": f"{root}/fixture.lock",
            "declared": version,
            "resolved": version,
        })
        advs.append({
            "reference": "SYNTHETIC-ADV-001" if version == "1.0.0" else "SYNTHETIC-ADV-007",
            "ecosystem": "Python",
            "package": "synthetic-orbit",
            "version": version,
            "relationship": relationship,
            "revision": advisory_rev,
            "timestamp": advisory_stamp,
        })
    feed = {
        "status": provider_status,
        "revision": advisory_rev if provider_status in {"available", "partial"} else None,
        "timestamp": advisory_stamp if provider_status in {"available", "partial"} else None,
        "truncated": False,
        "records": advs if provider_status in {"available", "partial"} else None,
        "diagnostics": [],
    }
    return dependencies.evaluate(_request(scope), inv, ctx, deps, feed, policy=policy)


def _make_secrets(
    scope: snapshot.Scope,
    inv: snapshot.Inventory,
    ctx: repo_inv.Result,
    *,
    gitleaks_rows: list[dict] | None = None,
    provider_status: str = "completed",
) -> secrets_adapter.Result:
    scanned = sorted(e.path for e in inv.files)
    raw = {
        "status": provider_status,
        "scanned": scanned if provider_status != "unavailable" else None,
        "truncated": False if provider_status != "unavailable" else None,
        "results": (gitleaks_rows or []) if provider_status != "unavailable" else None,
        "diagnostics": [] if provider_status != "unavailable" else None,
    }
    configs = {"demo/example.env": f"MODE=demo\nDEMO_VALUE={CANARY}\n"} if "demo/example.env" in scanned else {}
    return secrets_adapter.evaluate(_request(scope), inv, ctx, raw, configs, now=NOW)


def _run_full_scan(
    tmp_path: Path,
    *,
    run_id: str = "run-a",
    req_id: str = "req-a",
    base_sha: str = "base-a",
    semgrep_rows: list[dict] | None = None,
    dep_version: str | None = "1.0.0",
    dep_root: str = "demo",
    dep_relationship: str = "match",
    dep_provider: str = "available",
    advisory_rev: str = "fixture-1",
    advisory_stamp: str = "2026-12-22T00:00:00Z",
    gitleaks_rows: list[dict] | None = None,
    secrets_provider: str = "completed",
    semgrep_available: bool = True,
    semgrep_outcome: str = "exited",
    semgrep_exit: int | None = 0,
    semgrep_truncated: bool = False,
    ruleset_id: str = "rules-a",
    ruleset_revision: str = "rev-1",
    max_findings: int = 20,
    include_deps: bool = True,
    include_secrets: bool = True,
    unsupported_roots: tuple[str, ...] = (),
) -> tuple[adapter.InventoryEnvelope, adapter.ScanEnvelope, rescan.ScanSnapshot]:
    root, paths = _build_tree(tmp_path)
    sc = _scope(run_id=run_id, req_id=req_id, base_sha=base_sha)
    req = _request(sc)
    snap = snapshot.Snapshot(
        scope=sc, root=root, approved_paths=paths, allowed=True, expires_at=END,
        budget=snapshot.Budget(max_files=20, max_file_bytes=4096, max_total_bytes=65536, max_depth=4),
    )
    inv_env = adapter.run_inventory(req, snap, "refs/heads/main", now=lambda: NOW)
    assert inv_env.inventory is not None and inv_env.context_result is not None
    outputs: list[object] = [
        _make_semgrep(
            sc, inv_env.inventory, semgrep_rows or [],
            available=semgrep_available, outcome=semgrep_outcome,
            exit_code=semgrep_exit, truncated=semgrep_truncated, ruleset_id=ruleset_id,
        )
    ]
    if include_deps:
        outputs.append(
            _make_deps(
                sc, inv_env.inventory, inv_env.context_result,
                version=dep_version, root=dep_root, provider_status=dep_provider,
                advisory_rev=advisory_rev, advisory_stamp=advisory_stamp, relationship=dep_relationship,
            )
        )
    if include_secrets:
        outputs.append(
            _make_secrets(
                sc, inv_env.inventory, inv_env.context_result,
                gitleaks_rows=gitleaks_rows, provider_status=secrets_provider,
            )
        )
    scan_env = adapter.process_scan_results(
        req, inv_env.inventory, inv_env.context_result, outputs,
        max_findings=max_findings, now=NOW, artifact_digest=f"digest-{base_sha}",
        ruleset_id=ruleset_id, advisory_revision=advisory_rev,
    )
    assert scan_env.aggregate_result is not None
    freshness = "stale" if advisory_stamp.startswith("2025-") else "current"
    snap_obj = rescan.ScanSnapshot(
        repo_id=sc.repo_id,
        snapshot_id=base_sha,
        ref="refs/heads/main",
        aggregate=scan_env.aggregate_result,
        ruleset_id=ruleset_id,
        ruleset_revision=ruleset_revision,
        advisory_revision=advisory_rev,
        advisory_freshness=freshness,
        artifact_digest=f"digest-{base_sha}",
        unsupported_roots=unsupported_roots,
    )
    return inv_env, scan_env, snap_obj


def _sg_row(rule: str = "demo.one", path: str = "demo/main.py", line: int = 7, sev: str = "ERROR") -> dict:
    return {
        "check_id": rule,
        "path": path,
        "start": {"line": line},
        "extra": {"severity": sev, "message": f"raw {CANARY}", "lines": CANARY},
    }


def _policy(
    *,
    base_sha: str = "base-a",
    cand_sha: str = "cand-b",
    required: tuple[str, ...] = ("semgrep", "advisories", "gitleaks", "configuration"),
    optional: tuple[str, ...] = (),
    authorized: bool = True,
    relationships: tuple[tuple[str, str], ...] = (),
    cancelled: bool = False,
    deadline: datetime = END,
    expires_at: datetime | None = END,
) -> rescan.RescanPolicy:
    return rescan.RescanPolicy(
        run_id="run-a",
        request_id="req-rescan",
        repo_id="repo-a",
        expected_baseline_sha=base_sha,
        expected_candidate_sha=cand_sha,
        relationship_authorized=authorized,
        authorized_relationships=relationships,
        required_providers=required,
        optional_providers=optional,
        deadline_at=deadline,
        expires_at=expires_at,
        cancellation_requested=cancelled,
    )


# --- BASIC COMPARISON ---

def test_basic_identical_baseline_and_candidate(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", semgrep_rows=[_sg_row()])
    _, _, cand = _run_full_scan(tmp_path / "c", base_sha="cand-b", semgrep_rows=[_sg_row()])
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "completed"
    assert out.baseline_finding_count == 3
    assert out.candidate_finding_count == 3
    assert len(out.remaining_findings) == 3
    assert not out.newly_observed_findings
    assert not out.no_longer_observed_findings
    assert not out.uncomparable_findings


def test_basic_one_remaining_one_new_one_no_longer_observed(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(
        tmp_path / "b", base_sha="base-a",
        semgrep_rows=[_sg_row("demo.one", "demo/main.py", 7), _sg_row("demo.two", "other/main.py", 12)],
    )
    _, _, cand = _run_full_scan(
        tmp_path / "c", base_sha="cand-b",
        semgrep_rows=[_sg_row("demo.one", "demo/main.py", 7), _sg_row("demo.two", "demo/main.py", 30)],
    )
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "completed"
    assert len(out.remaining_findings) == 3  # demo.one + dep + config
    assert len(out.newly_observed_findings) == 1
    assert out.newly_observed_findings[0].finding.rule == "demo.two"
    assert len(out.no_longer_observed_findings) == 1
    assert out.no_longer_observed_findings[0].finding.file == "other/main.py"


def test_basic_multiple_simultaneous_changes(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(
        tmp_path / "b", base_sha="base-a",
        semgrep_rows=[_sg_row("demo.one", "demo/main.py", 7), _sg_row("demo.two", "other/main.py", 12)],
        dep_version="1.0.0",
    )
    _, _, cand = _run_full_scan(
        tmp_path / "c", base_sha="cand-b",
        semgrep_rows=[_sg_row("demo.one", "demo/main.py", 15)],
        dep_version="2.0.0",
        gitleaks_rows=[{"RuleID": "synthetic-demo", "File": "demo/example.env", "StartLine": 2}],
    )
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "completed"
    assert len(out.remaining_findings) == 2  # demo.one (moved) + config
    assert any(r.finding.rule == "demo.one" and r.match_kind == "moved_line" for r in out.remaining_findings)
    assert len(out.newly_observed_findings) == 2  # dep 2.0.0 + secret
    assert len(out.no_longer_observed_findings) == 2  # demo.two + dep 1.0.0


@pytest.mark.parametrize("empty_side", ["baseline", "candidate", "both"])
def test_basic_empty_baseline_and_candidate(tmp_path: Path, empty_side: str) -> None:
    b_rows = [] if empty_side in {"baseline", "both"} else [_sg_row()]
    c_rows = [] if empty_side in {"candidate", "both"} else [_sg_row()]
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", dep_version=None, semgrep_rows=b_rows)
    _, _, cand = _run_full_scan(tmp_path / "c", base_sha="cand-b", dep_version=None, semgrep_rows=c_rows)
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "completed"
    if empty_side == "baseline":
        assert len(out.newly_observed_findings) == 1
    elif empty_side == "candidate":
        assert len(out.no_longer_observed_findings) == 1
    else:
        assert out.baseline_finding_count == 1 and out.candidate_finding_count == 1  # config marker only


# --- MATCHING AND IDENTITY ---

def test_matching_reordered_and_changed_line_numbers(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(
        tmp_path / "b", base_sha="base-a", dep_version=None,
        semgrep_rows=[_sg_row("demo.one", "demo/main.py", 5), _sg_row("demo.two", "other/main.py", 10)],
    )
    _, _, cand = _run_full_scan(
        tmp_path / "c", base_sha="cand-b", dep_version=None,
        semgrep_rows=[_sg_row("demo.two", "other/main.py", 10), _sg_row("demo.one", "demo/main.py", 25)],
    )
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "completed"
    assert len(out.remaining_findings) == 3
    kinds = {r.finding.rule: r.match_kind for r in out.remaining_findings}
    assert kinds == {"demo.one": "moved_line", "demo.two": "exact", "synthetic-marker": "exact"}
    assert not out.no_longer_observed_findings


def test_matching_duplicate_multiple_in_file_and_different_rules_same_location(tmp_path: Path) -> None:
    rows = [
        _sg_row("demo.one", "demo/main.py", 7),
        _sg_row("demo.one", "demo/main.py", 7),  # duplicate merged by Y06
        _sg_row("demo.two", "demo/main.py", 7),  # different rule at same location
        _sg_row("demo.one", "demo/main.py", 20),  # second finding in same file
    ]
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", dep_version=None, semgrep_rows=rows)
    _, _, cand = _run_full_scan(tmp_path / "c", base_sha="cand-b", dep_version=None, semgrep_rows=list(reversed(rows)))
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "completed"
    assert len(out.remaining_findings) == 4  # 3 semgrep + 1 config
    assert {(r.finding.rule, r.finding.line) for r in out.remaining_findings} == {
        ("demo.one", 7), ("demo.two", 7), ("demo.one", 20), ("synthetic-marker", 2),
    }


def test_matching_different_dependency_versions_and_roots(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", dep_version="1.0.0", dep_root="demo")
    _, _, cand = _run_full_scan(tmp_path / "c", base_sha="cand-b", dep_version="2.0.0", dep_root="other")
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "completed"
    assert len(out.remaining_findings) == 1  # config
    assert len(out.no_longer_observed_findings) == 1
    assert out.no_longer_observed_findings[0].finding.package.version == "1.0.0"
    assert out.no_longer_observed_findings[0].finding.package.root == "demo"
    assert len(out.newly_observed_findings) == 1
    assert out.newly_observed_findings[0].finding.package.version == "2.0.0"
    assert out.newly_observed_findings[0].finding.package.root == "other"


def test_matching_ambiguous_multi_line_move(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(
        tmp_path / "b", base_sha="base-a", dep_version=None,
        semgrep_rows=[_sg_row("demo.one", "demo/main.py", 10), _sg_row("demo.one", "demo/main.py", 20)],
    )
    _, _, cand = _run_full_scan(
        tmp_path / "c", base_sha="cand-b", dep_version=None,
        semgrep_rows=[_sg_row("demo.one", "demo/main.py", 15)],
    )
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "inconclusive"
    assert "ambiguous_match" in out.comparison_limitations
    assert len(out.uncomparable_findings) == 3
    assert not out.no_longer_observed_findings


def test_unrelated_repository_rejected(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", semgrep_rows=[_sg_row()])
    _, _, cand = _run_full_scan(tmp_path / "c", base_sha="cand-b", semgrep_rows=[])
    cand_other = cand.model_copy(update={"repo_id": "other-repo"})
    out = rescan.compare_scans(base, cand_other, _policy(), now=NOW)
    assert out.comparison_status == "failed"
    assert "repository_mismatch" in out.comparison_limitations
    assert not out.no_longer_observed_findings
    assert [u for u in out.uncomparable_findings if u.origin == "baseline"] and len(
        [u for u in out.uncomparable_findings if u.origin == "baseline"]
    ) == base.aggregate.returned_count


# --- COMPARISON LIMITATIONS ---

@pytest.mark.parametrize("missing_side,lim", [("candidate", "missing_candidate"), ("baseline", "missing_baseline")])
def test_missing_baseline_or_candidate(tmp_path: Path, missing_side: str, lim: str) -> None:
    _, _, snap = _run_full_scan(tmp_path / "s", base_sha="base-a" if missing_side == "candidate" else "cand-b", semgrep_rows=[_sg_row()])
    base = None if missing_side == "baseline" else snap
    cand = None if missing_side == "candidate" else snap
    out = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out.comparison_status == "inconclusive"
    assert lim in out.comparison_limitations
    assert not out.no_longer_observed_findings
    assert len(out.uncomparable_findings) == snap.aggregate.returned_count


def test_failed_and_partial_candidate_cannot_clear_findings(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", semgrep_rows=[_sg_row()])
    _, _, cand_failed = _run_full_scan(tmp_path / "cf", base_sha="cand-b", semgrep_outcome="failed", semgrep_exit=2)
    out_f = rescan.compare_scans(base, cand_failed, _policy(), now=NOW)
    assert out_f.comparison_status == "inconclusive"
    assert not out_f.no_longer_observed_findings

    _, _, cand_partial = _run_full_scan(tmp_path / "cp", base_sha="cand-b", semgrep_exit=1, semgrep_rows=[])
    out_p = rescan.compare_scans(base, cand_partial, _policy(), now=NOW)
    assert out_p.comparison_status == "inconclusive"
    assert not out_p.no_longer_observed_findings


def test_unavailable_required_vs_missing_optional_provider(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", semgrep_rows=[_sg_row()])
    _, _, cand = _run_full_scan(tmp_path / "c", base_sha="cand-b", semgrep_rows=[_sg_row()], dep_provider="unavailable")
    out_req = rescan.compare_scans(base, cand, _policy(required=("semgrep", "advisories")), now=NOW)
    assert out_req.comparison_status == "inconclusive"
    assert not out_req.no_longer_observed_findings

    out_opt = rescan.compare_scans(
        base, cand, _policy(required=("semgrep", "gitleaks", "configuration"), optional=("advisories",)), now=NOW,
    )
    assert out_opt.comparison_status == "inconclusive"
    assert "optional_provider_gap" in out_opt.comparison_limitations
    assert any(u.origin == "baseline" and u.finding.category == "dependency" for u in out_opt.uncomparable_findings)


def test_changed_rules_and_advisory_revisions_and_stale_advisory(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", semgrep_rows=[_sg_row()], ruleset_revision="rev-1", advisory_rev="fixture-1")
    _, _, cand_rule = _run_full_scan(tmp_path / "cr", base_sha="cand-b", semgrep_rows=[], ruleset_revision="rev-2", advisory_rev="fixture-1")
    out_r = rescan.compare_scans(base, cand_rule, _policy(), now=NOW)
    assert out_r.comparison_status == "inconclusive"
    assert "ruleset_changed" in out_r.comparison_limitations
    assert not out_r.no_longer_observed_findings

    _, _, cand_adv = _run_full_scan(tmp_path / "ca", base_sha="cand-b", semgrep_rows=[], advisory_rev="fixture-2", advisory_stamp="2025-01-01T00:00:00Z")
    out_a = rescan.compare_scans(base, cand_adv, _policy(), now=NOW)
    assert out_a.comparison_status == "inconclusive"
    assert "advisory_revision_changed" in out_a.comparison_limitations
    assert "stale_advisory_evidence" in out_a.comparison_limitations
    assert not out_a.no_longer_observed_findings


def test_truncated_missing_evidence_unsupported_scope_and_snapshot_relationship(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", semgrep_rows=[_sg_row()])
    _, _, cand_trunc = _run_full_scan(tmp_path / "ct", base_sha="cand-b", semgrep_rows=[], max_findings=1)
    # Force truncation by having 2 findings with max_findings=1
    _, _, cand_trunc2 = _run_full_scan(
        tmp_path / "ct2", base_sha="cand-b",
        semgrep_rows=[_sg_row("demo.one", "demo/main.py", 7), _sg_row("demo.two", "other/main.py", 9)],
        max_findings=1,
    )
    assert cand_trunc2.aggregate.truncated is True
    out_t = rescan.compare_scans(base, cand_trunc2, _policy(), now=NOW)
    assert out_t.comparison_status == "inconclusive"
    assert "candidate_truncated" in out_t.comparison_limitations

    # Missing evidence
    base_missing_ev = base.model_copy(update={"missing_evidence_finding_ids": (base.aggregate.findings[0].id,)})
    out_me = rescan.compare_scans(base_missing_ev, cand_trunc, _policy(), now=NOW)
    assert out_me.comparison_status == "inconclusive"
    assert "missing_evidence" in out_me.comparison_limitations

    # Unsupported scope
    cand_unsup = cand_trunc.model_copy(update={"unsupported_roots": ("demo",)})
    out_us = rescan.compare_scans(base, cand_unsup, _policy(), now=NOW)
    assert out_us.comparison_status == "inconclusive"
    assert "unsupported_scope" in out_us.comparison_limitations

    # Incompatible snapshot relationship
    out_rel = rescan.compare_scans(base, cand_trunc, _policy(authorized=False), now=NOW)
    assert out_rel.comparison_status == "failed"
    assert "snapshot_relationship_invalid" in out_rel.comparison_limitations


def test_cancellation_deadline_and_expired_authorization(tmp_path: Path) -> None:
    _, _, base = _run_full_scan(tmp_path / "b", base_sha="base-a", semgrep_rows=[_sg_row()])
    _, _, cand = _run_full_scan(tmp_path / "c", base_sha="cand-b", semgrep_rows=[])
    assert rescan.compare_scans(base, cand, _policy(cancelled=True), now=NOW).comparison_status == "cancelled"
    assert rescan.compare_scans(base, cand, _policy(deadline=NOW), now=NOW).comparison_status == "inconclusive"
    assert rescan.compare_scans(base, cand, _policy(expires_at=NOW), now=NOW).comparison_status == "inconclusive"


# --- INTEGRATION AND REGRESSION ---

def test_c1_scenario_via_adapter_port(tmp_path: Path) -> None:
    root, paths = _build_tree(tmp_path, ["demo/main.py"])
    c1 = FIX["c1"]
    sc = _scope(run_id=c1["run_id"], repo_id=c1["repo_id"], base_sha=c1["base_sha"])
    req = _request(sc)
    snap = snapshot.Snapshot(
        scope=sc, root=root, approved_paths=paths, allowed=True, expires_at=END,
        budget=snapshot.Budget(max_files=5, max_file_bytes=4096, max_total_bytes=16384, max_depth=3),
    )
    ports = adapter.RepositoryAnalysisPorts()
    inv_env = ports.invoke_inventory(req, snap, c1["ref"], now=lambda: NOW, target_id=c1["target_id"])
    assert inv_env.status == "completed"
    assert inv_env.target_id is None
    assert inv_env.repo_context is not None
    assert inv_env.repo_context.repo_id == "repo-a"


def test_c3_scenario_unresolved_when_required_provider_missing(tmp_path: Path) -> None:
    c3 = FIX["c3"]
    _, _, base = _run_full_scan(tmp_path / "b", base_sha=c3["baseline_sha"], semgrep_rows=[_sg_row()])
    _, _, cand = _run_full_scan(
        tmp_path / "c", base_sha=c3["candidate_sha"], semgrep_rows=[], dep_provider="unavailable",
    )
    ports = adapter.RepositoryAnalysisPorts()
    out = ports.invoke_rescan(
        base, cand,
        _policy(base_sha=c3["baseline_sha"], cand_sha=c3["candidate_sha"], required=tuple(c3["required_providers"])),
        now=NOW,
    )
    assert out.comparison_status == "inconclusive"
    assert not out.no_longer_observed_findings
    assert not hasattr(out, "verified")


def test_injectable_ports_missing_adapter_legacy_projection_masking_and_immutability(tmp_path: Path) -> None:
    _, scan_env, base = _run_full_scan(
        tmp_path / "b", base_sha="base-a",
        semgrep_rows=[_sg_row()],
        gitleaks_rows=[{"RuleID": "synthetic-demo", "File": "demo/example.env", "StartLine": 2}],
    )
    _, _, cand = _run_full_scan(tmp_path / "c", base_sha="cand-b", semgrep_rows=[_sg_row()])

    # Missing adapter handling
    empty_ports = adapter.RepositoryAnalysisPorts(inventory_fn=None, scan_fn=None, rescan_fn=None)
    assert empty_ports.invoke_rescan(base, cand, _policy(), now=NOW).comparison_status == "inconclusive"
    sc = _scope()
    snap = snapshot.Snapshot(
        scope=sc, root=tmp_path / "b", approved_paths=("demo/main.py",), allowed=True, expires_at=END,
        budget=snapshot.Budget(max_files=5, max_file_bytes=4096, max_total_bytes=4096, max_depth=3),
    )
    assert empty_ports.invoke_inventory(_request(sc), snap, "refs/heads/main", now=lambda: NOW).status == "unavailable"

    # Legacy projection preserves file/line and never downcasts incomplete to ok
    legacy = adapter.to_legacy_scan_result(scan_env)
    assert legacy.status == "ok"
    assert any(f.file == "demo/main.py" and f.line == 7 and f.rule == "demo.one" for f in legacy.findings)
    incomplete_env = scan_env.model_copy(update={"status": "incomplete"})
    assert adapter.to_legacy_scan_result(incomplete_env).status == "failed"

    # Immutability, determinism, and canary masking
    base_copy = copy.deepcopy(base.model_dump())
    cand_copy = copy.deepcopy(cand.model_dump())
    out1 = rescan.compare_scans(base, cand, _policy(), now=NOW)
    out2 = rescan.compare_scans(base, cand, _policy(), now=NOW)
    assert out1.model_dump_json(exclude_none=True) == out2.model_dump_json(exclude_none=True)
    assert base.model_dump() == base_copy
    assert cand.model_dump() == cand_copy
    assert CANARY not in out1.model_dump_json(exclude_none=True)
    assert CANARY not in scan_env.model_dump_json(exclude_none=True)
