"""Y09 integration-readiness and real-tool compatibility tests."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from repository_analysis import (
    compatibility,
    dependencies,
    rescan,
    secrets_adapter,
    semgrep_adapter,
    snapshot,
)

NOW = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=5)
FIX = json.loads((Path(__file__).resolve().parents[2] / "fixtures" / "repository_analysis" / "compatibility.json").read_text(encoding="utf-8"))
CANARY = FIX["canary"]


def _setup(tmp_path: Path) -> tuple[compatibility.ProductionInput, snapshot.Request, snapshot.Snapshot]:
    for rel in FIX["paths"]:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"# {CANARY}\n", encoding="utf-8")
    prod = compatibility.ProductionInput(
        run_id="run-a",
        request_id="req-a",
        actor_id="actor-a",
        repo_id="repo-a",
        base_sha="cand-b",
        root=tmp_path,
        approved_paths=tuple(sorted(FIX["paths"])),
        deadline_at=END,
        expires_at=END,
        artifact_digest="digest-cand-b",
    )
    req, snap = compatibility.project_production_request(prod)
    return prod, req, snap


def _eval_semgrep(req: snapshot.Request, inv: snapshot.Inventory, raw_json: str | None, **kw) -> semgrep_adapter.Result:
    proj = compatibility.adapt_real_semgrep_output(raw_json, scope=req.scope, **kw)
    pol = semgrep_adapter.Policy(ruleset_id="rules-a", rules=("demo.one", "demo.two"), version="fixture-1", max_findings=20)
    return semgrep_adapter.validate_record(
        req, inv, pol, proj.recording, parser=compatibility.legacy_parse_semgrep_projection, now=NOW,
    )


def _ok_deps(req: snapshot.Request, inv: snapshot.Inventory, ctx, *, provider_status: str = "available", stamp: str = "2026-12-22T00:00:00Z"):
    pol = dependencies.Policy(at=NOW, max_age=timedelta(days=1))
    feed = {
        "status": provider_status,
        "revision": "fixture-1" if provider_status == "available" else None,
        "timestamp": stamp if provider_status == "available" else None,
        "truncated": False,
        "records": [] if provider_status == "available" else None,
        "diagnostics": [],
    }
    return dependencies.evaluate(req, inv, ctx, [], feed, policy=pol)


def _ok_secrets(req: snapshot.Request, inv: snapshot.Inventory, ctx, gitleaks_rows: list[dict] | None = None):
    scanned = sorted(e.path for e in inv.files)
    raw = {"status": "completed", "scanned": scanned, "truncated": False, "results": gitleaks_rows or [], "diagnostics": []}
    return secrets_adapter.evaluate(req, inv, ctx, raw, {}, now=NOW)


def test_real_semgrep_json_compatibility_and_legacy_projection(tmp_path: Path) -> None:
    prod, req, snap = _setup(tmp_path)
    inv = snapshot.inventory(req, snap, now=lambda: NOW)
    from repository_analysis import inventory as repo_inv
    ctx = repo_inv.summarize(req, inv, prod.ref, now=NOW)

    sg = _eval_semgrep(req, inv, json.dumps(FIX["real_semgrep_ok"]))
    assert sg.status == "completed"
    assert len(sg.findings) == 1
    assert sg.findings[0].file == "demo/main.py"
    assert sg.findings[0].line == 7
    assert sg.findings[0].rule == "demo.one"
    assert sg.findings[0].severity == "high"
    assert CANARY not in sg.model_dump_json(exclude_none=True)

    report = compatibility.run_compatibility_pipeline(
        prod, [sg, _ok_deps(req, inv, ctx), _ok_secrets(req, inv, ctx)], now=lambda: NOW,
    )
    assert report.legacy_scan_result.status == "ok"
    assert report.legacy_scan_result.findings[0].file == "demo/main.py"
    assert report.legacy_scan_result.findings[0].line == 7
    assert report.legacy_scan_result.findings[0].rule == "demo.one"
    assert CANARY not in report.model_dump_json(exclude_none=True)


@pytest.mark.parametrize("fixture_key,expected_status", [
    ("real_semgrep_errors_only", "incomplete"),
    ("real_semgrep_skipped", "incomplete"),
    ("real_semgrep_unknown_severity", "incomplete"),
])
def test_real_semgrep_errors_skipped_and_unknown_severity_cannot_be_clean(
    tmp_path: Path, fixture_key: str, expected_status: str,
) -> None:
    prod, req, snap = _setup(tmp_path)
    inv = snapshot.inventory(req, snap, now=lambda: NOW)
    sg = _eval_semgrep(req, inv, json.dumps(FIX[fixture_key]))
    assert sg.status == expected_status


def test_malformed_and_missing_metadata_semgrep_responses(tmp_path: Path) -> None:
    _, req, snap = _setup(tmp_path)
    inv = snapshot.inventory(req, snap, now=lambda: NOW)
    assert _eval_semgrep(req, inv, "{malformed").status == "failed"
    assert _eval_semgrep(req, inv, None, available=False, outcome="unavailable", exit_code=None).status == "unavailable"


def test_mismatched_repo_and_snapshot_and_missing_evidence_and_rescan_gaps(tmp_path: Path) -> None:
    prod, req, snap = _setup(tmp_path)
    inv = snapshot.inventory(req, snap, now=lambda: NOW)
    from repository_analysis import inventory as repo_inv
    ctx = repo_inv.summarize(req, inv, prod.ref, now=NOW)

    sg = _eval_semgrep(req, inv, json.dumps(FIX["real_semgrep_ok"]))
    report = compatibility.run_compatibility_pipeline(
        prod, [sg, _ok_deps(req, inv, ctx), _ok_secrets(req, inv, ctx)], now=lambda: NOW,
    )
    cand_snap = rescan.ScanSnapshot(
        repo_id="repo-a", snapshot_id="cand-b", ref="refs/heads/main",
        aggregate=report.scan_envelope.aggregate_result, ruleset_id="rules-a",
        ruleset_revision="rev-1", advisory_revision="fixture-1", advisory_freshness="current",
    )
    pol = rescan.RescanPolicy(
        run_id="run-a", request_id="req-a", repo_id="repo-a",
        expected_baseline_sha="base-a", expected_candidate_sha="cand-b", deadline_at=END,
    )

    # Repo mismatch
    bad_repo = cand_snap.model_copy(update={"repo_id": "other-repo"})
    assert rescan.compare_scans(cand_snap.model_copy(update={"snapshot_id": "base-a", "aggregate": cand_snap.aggregate.model_copy(update={"base_sha": "base-a"})}), bad_repo, pol, now=NOW).comparison_status == "failed"

    # Snapshot mismatch
    bad_sha = cand_snap.model_copy(update={"snapshot_id": "wrong-sha"})
    assert rescan.compare_scans(cand_snap.model_copy(update={"snapshot_id": "base-a", "aggregate": cand_snap.aggregate.model_copy(update={"base_sha": "base-a"})}), bad_sha, pol, now=NOW).comparison_status == "failed"

    # Missing rescan
    base_snap = cand_snap.model_copy(update={"snapshot_id": "base-a", "aggregate": cand_snap.aggregate.model_copy(update={"base_sha": "base-a"})})
    assert rescan.compare_scans(base_snap, None, pol, now=NOW).comparison_status == "inconclusive"

    # Changed ruleset revision
    changed_rules = cand_snap.model_copy(update={"ruleset_revision": "rev-2"})
    assert rescan.compare_scans(base_snap, changed_rules, pol, now=NOW).comparison_status == "inconclusive"

    # Incompatible snapshot relationship
    unauth = pol.model_copy(update={"relationship_authorized": False})
    assert rescan.compare_scans(base_snap, cand_snap, unauth, now=NOW).comparison_status == "failed"


def test_dependency_provider_stale_and_secret_masking_and_c2_c4_blockers(tmp_path: Path) -> None:
    prod, req, snap = _setup(tmp_path)
    inv = snapshot.inventory(req, snap, now=lambda: NOW)
    from repository_analysis import inventory as repo_inv
    ctx = repo_inv.summarize(req, inv, prod.ref, now=NOW)

    sg = _eval_semgrep(req, inv, json.dumps(FIX["real_semgrep_ok"]))
    stale_deps = _ok_deps(req, inv, ctx, stamp="2025-01-01T00:00:00Z")
    unavail_deps = _ok_deps(req, inv, ctx, provider_status="unavailable")

    r_stale = compatibility.run_compatibility_pipeline(prod, [sg, stale_deps, _ok_secrets(req, inv, ctx)], now=lambda: NOW)
    r_unavail = compatibility.run_compatibility_pipeline(prod, [sg, unavail_deps, _ok_secrets(req, inv, ctx)], now=lambda: NOW)
    assert r_stale.scan_envelope.status == "incomplete"
    assert r_unavail.scan_envelope.status == "incomplete"
    assert r_stale.legacy_scan_result.status == "failed"  # never downcast incomplete to ok
    assert r_stale.c2_blocker.status == "blocked"
    assert r_stale.c4_blocker.status == "blocked"
    assert "Soham" in r_stale.c2_blocker.responsible_owners
    assert "Pushkar" in r_stale.c4_blocker.responsible_owners
