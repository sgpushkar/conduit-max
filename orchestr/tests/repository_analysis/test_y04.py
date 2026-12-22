"""Synthetic replay through a real Y01 inventory and Y02 context."""
import copy
import json
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from repository_analysis.dependencies import Policy, evaluate
from repository_analysis.inventory import summarize
from repository_analysis.snapshot import Budget, Request, Scope, Snapshot, inventory

DATA = json.loads((Path(__file__).parents[2] / "fixtures/repository_analysis/advisories.json").read_text())
NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
POLICY = Policy(at=NOW, max_age=timedelta(days=1))
REQUEST = Request(schema_version="1.0.0", cancellation_requested=False,
                  deadline_at=NOW + timedelta(days=2),
                  scope=Scope(run_id="run-a", request_id="request-a", actor_id="actor-a",
                              repo_id="repo-a", base_sha="fixture-a"))


def upstream(root, limit=30, extra=(), omit=()):
    paths, claims = [], []
    for folder, (_, manifest, manager) in DATA["projects"].items():
        path = f"{folder}/{manifest}"
        paths.extend([path, f"{folder}/fixture.lock"])
        claims.append({"path": path, "manager": manager})
    paths = sorted(set(paths + ["api/requirements.txt"]) - set(omit))
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).touch()
    snap = Snapshot(scope=REQUEST.scope, root=root, approved_paths=tuple(paths), allowed=True,
                    expires_at=REQUEST.deadline_at, budget=Budget(max_files=limit,
                    max_file_bytes=100, max_total_bytes=1000, max_depth=4))
    inv = inventory(REQUEST, snap, now=lambda: NOW)
    ctx = summarize(REQUEST, inv, "main", json.dumps({"files": claims + list(extra)}), now=NOW)
    return inv, ctx


@pytest.fixture
def pair(tmp_path):
    return upstream(tmp_path)


def dep(name="api", **updates):
    return DATA["dependencies"][name] | updates


def row(name="api", **updates):
    return DATA["advisories"][name] | updates


def feed(*rows, **updates):
    return DATA["provider"] | {"records": list(rows)} | updates


def run(pair, deps, provider, policy=POLICY):
    return evaluate(REQUEST, *pair, deps, provider, policy=policy)


def codes(result):
    return {w.code for w in result.warnings}


@pytest.mark.parametrize("scenario", DATA["scenarios"], ids=lambda item: item["id"])
def test_scenario(tmp_path, scenario):
    pair = upstream(tmp_path, scenario.get("max_files", 30))
    deps = [dep(name) for name in scenario["items"]]
    provider = feed(*(row(name) for name in scenario["records"]), **scenario["overrides"])
    result = run(pair, deps, provider)
    expected = scenario["expected"]
    assert [item.certainty for item in result.dependencies] == expected["certainty"]
    assert [item.interpretation for item in result.dependencies] == expected["interpretation"]
    assert sorted(codes(result)) == sorted(expected["warnings"])
    assert result.coverage[:-1] == pair[1].coverage
    assert result.coverage[-1].status == expected["coverage"]
    assert result.status == ("incomplete" if expected["warnings"] else "completed")
    assert not result.errors
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()
    if scenario["id"] == "mixed":
        for evidence in result.dependencies:
            root = evidence.project.root
            ecosystem, manifest, manager = DATA["projects"][root]
            assert evidence.project.manifest == f"{root}/{manifest}"
            assert evidence.project.manager == manager and evidence.project.ecosystem == ecosystem
            assert evidence.lockfile == f"{root}/fixture.lock"
            assert evidence.references == (row(root)["reference"],)
    if scenario["id"] == "truncated":
        assert result.coverage[0].reason == "file_count"
    if scenario["id"] == "stale":
        assert result.freshness == "stale" and result.dependencies[0].references == ("SYNTHETIC-ADV-001",)


def test_versions_and_source_identity(pair):
    inputs = [dep("second"), dep(), dep("worker"), dep(manifest="api/requirements.txt")]
    result = run(pair, inputs, feed(row(), row("second")))
    assert result.status == "completed"
    assert [(d.project.manifest, d.resolved, d.references) for d in result.dependencies] == [
        ("api/pyproject.toml", "1.0.0", ("SYNTHETIC-ADV-001",)),
        ("api/pyproject.toml", "2.0.0", ("SYNTHETIC-ADV-007",)),
        ("api/requirements.txt", "1.0.0", ("SYNTHETIC-ADV-001",)),
        ("worker/pyproject.toml", "1.0.0", ("SYNTHETIC-ADV-001",))]


def test_same_slot_conflicts_and_exact_duplicates(pair):
    other = dep("second", source="slot-1")
    result = run(pair, [dep(), other, other], feed(row(), row("second")))
    assert {item.resolved for item in result.dependencies} == {"1.0.0", "2.0.0"}
    assert all(item.certainty == "conflict" and not item.references for item in result.dependencies)
    assert codes(result) == {"duplicate_dependency", "version_conflict"}


@pytest.mark.parametrize("updates,certainty", [
    ({"resolved": None, "lockfile": None}, "declared"),
    ({"declared": "?", "resolved": None}, "unknown"),
    ({"resolved": "?"}, "unknown"),
    ({"declared": "workspace:*", "resolved": None}, "unsupported"),
    ({"declared": "not a version"}, "malformed"),
    ({"resolved": "1.0"}, "malformed"),
    ({"lockfile": "worker/fixture.lock"}, "unverified"),
    ({"declared": "~1.0.0", "resolved": None}, "range"),
])
def test_uncertainty(pair, updates, certainty):
    result = run(pair, [dep(**updates)], feed(row()))
    item, = result.dependencies
    assert result.status == "incomplete" and item.certainty == certainty
    assert item.interpretation == "insufficient" and not item.references


def test_unapproved_lockfile(tmp_path):
    result = run(upstream(tmp_path, omit=["api/fixture.lock"]), [dep()], feed(row()))
    assert "missing_lockfile" in codes(result)
    assert result.dependencies[0].lockfile is None and not result.dependencies[0].references


@pytest.mark.parametrize("updates,reason", [
    ({"root": None}, "unsupported_root"), ({"root": "worker"}, "project_mismatch"),
    ({"manifest": None}, "missing_manifest"), ({"ecosystem": "Maven"}, "project_mismatch"),
    ({"resolved": 42}, "malformed_dependency"),
])
def test_unusable_identity(pair, updates, reason):
    result = run(pair, [dep(**updates)], feed(row()))
    assert not result.dependencies and reason in codes(result) and result.status == "incomplete"


@pytest.mark.parametrize("updates,warning", [
    ({"reference": "invalid"}, "malformed_advisory"),
    ({"relationship": "unknown"}, "malformed_advisory"),
    ({"revision": "fixture-2"}, "revision_conflict"),
    ({"timestamp": "2026-12-20T00:00:00Z"}, "timestamp_conflict"),
    ({"package": "synthetic-other"}, "missing_evidence"),
    ({"ecosystem": "Rust"}, "missing_evidence"), ({"version": "1.0.1"}, "missing_evidence"),
])
def test_evidence_scope(pair, updates, warning):
    result = run(pair, [dep()], feed(row(**updates)))
    assert result.status == "incomplete" and warning in codes(result)
    assert result.dependencies[0].interpretation == "insufficient"


def test_conflicting_advisories(pair):
    result = run(pair, [dep()], feed(row(), row(relationship="no_match")))
    assert result.dependencies[0].interpretation == "conflict"
    assert result.status == "incomplete" and "advisory_conflict" in codes(result)


@pytest.mark.parametrize("timestamp,freshness", [
    (None, "unknown"), ("2026-02-30T00:00:00Z", "invalid"), ("not-a-date", "invalid"),
    ("2026-12-22T00:00:01Z", "future"), ("2026-12-22T00:00:00Z", "current"),
    ("2026-12-21T00:00:00Z", "current"), ("2026-12-20T23:59:59Z", "stale"),
])
def test_freshness_boundaries(pair, timestamp, freshness):
    result = run(pair, [dep()], feed(row(timestamp=timestamp), timestamp=timestamp))
    assert result.freshness == freshness
    assert result.dependencies[0].certainty == "resolved"
    assert (result.status == "completed") == (freshness == "current")
    assert (result.dependencies[0].interpretation == "match") == (freshness == "current")


def test_clock_policy_is_injected(pair):
    result = run(pair, [dep()], feed(row()), Policy(at=NOW, max_age=timedelta(hours=1)))
    assert result.freshness == "stale"
    assert run(pair, [dep()], feed(row())).freshness == "current"


def test_missing_truncation_cannot_establish_negative(pair):
    provider = feed(row("second"))
    del provider["truncated"]
    result = run(pair, [dep("second")], provider)
    assert result.status == "incomplete" and "unknown_truncation" in codes(result)
    assert result.dependencies[0].interpretation == "insufficient"
    assert result.dependencies[0].recorded_relationships == (("SYNTHETIC-ADV-007", "no_match"),)


def test_stale_support_and_explicit_nonnumeric_declaration(pair):
    result = run(pair, [dep(declared="^1.0.0")], feed(row("old"), timestamp=row("old")["timestamp"]))
    evidence, = result.dependencies
    assert evidence.certainty == "resolved" and evidence.resolved == "1.0.0"
    assert evidence.interpretation == "stale"
    assert evidence.recorded_relationships == (("SYNTHETIC-ADV-001", "match"),)


def test_invalid_neighbor_is_not_competing_exact_evidence(pair):
    result = run(pair, [dep(), dep(resolved="malformed")], feed(row()))
    assert result.status == "incomplete" and codes(result) == {"version_malformed"}
    assert {item.interpretation for item in result.dependencies} == {"match", "insufficient"}


def test_tampered_context_does_not_forward_host_data(pair):
    inv, ctx = pair
    changed = tuple(p.model_copy(update={"manager": "C:/private/SYNTHETIC_CANARY"})
                    for p in ctx.packages)
    result = run((inv, ctx.model_copy(update={"packages": changed})), [dep()], feed(row()))
    assert "invalid_project" in codes(result)
    assert not result.dependencies and "SYNTHETIC_CANARY" not in result.model_dump_json()


@pytest.mark.parametrize("provider,status", [
    (None, "unavailable"), ({}, "failed"), (feed(status="failed"), "failed"),
    (feed(status="unsupported"), "skipped"), (feed(records="invalid"), "failed"),
    (feed(records=None), "incomplete"), (feed(), "incomplete"),
    (feed(row("second"), truncated=True), "incomplete"),
    (feed(row("second"), status="partial"), "incomplete"),
])
def test_provider_gap_keeps_identity(pair, provider, status):
    result = run(pair, [dep("second")], provider)
    assert result.status == "incomplete" and result.coverage[-1].status == status
    assert result.coverage[-1].reason
    assert result.dependencies[0].resolved == "2.0.0"
    assert result.dependencies[0].interpretation == "insufficient"
    if provider is None:
        assert result.provider == "unavailable" and not result.dependencies[0].references
        assert result.coverage[-1].inspected_count is None


def test_y02_gap_survives(tmp_path):
    pair = upstream(tmp_path, extra=[{"path": "missing.py"}])
    assert pair[0].status == "completed" and pair[1].status == "incomplete"
    result = run(pair, [dep()], feed(row()))
    assert result.status == "incomplete" and result.coverage[:-1] == pair[1].coverage
    assert result.dependencies[0].interpretation == "match"
    assert "upstream_incomplete" in codes(result)


def test_order_and_privacy(pair, monkeypatch):
    rows = [row(reference="SYNTHETIC-ADV-008"), row(), row("web")]
    deps = [dep("web"), dep(), dep(root="C:/SYNTHETIC_CANARY"), dep(resolved="$SYNTHETIC_CANARY")]
    provider = feed(*rows, diagnostics=[{"text": "SYNTHETIC_CANARY"}])
    before = copy.deepcopy((deps, provider, pair))

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected external operation")

    with monkeypatch.context() as patch:
        for owner, attr in [(Path, "open"), (socket, "create_connection"),
                            (socket.socket, "connect"), (subprocess, "Popen")]:
            patch.setattr(owner, attr, forbidden)
        patch.setattr(sys, "meta_path", [])
        result = run(pair, deps, provider)
        again = run(pair, deps[::-1], provider | {"records": rows[::-1]})
    assert before == (deps, provider, pair)
    encoded = result.model_dump_json(exclude_none=True)
    assert encoded == again.model_dump_json(exclude_none=True)
    assert "SYNTHETIC_CANARY" not in encoded and "C:/" not in encoded
    assert all(w.request_id == "request-a" for w in result.warnings)
    assert any(item.references == ("SYNTHETIC-ADV-001", "SYNTHETIC-ADV-008")
               for item in result.dependencies)


def test_invalid_scope_and_deadline(pair):
    inv, ctx = pair
    for changed in [(inv.model_copy(update={"run_id": "other"}), ctx),
                    (inv, ctx.model_copy(update={"status": "failed"}))]:
        result = run(changed, [dep()], feed(row()))
        assert result.status == "failed" and not result.dependencies
        assert result.provider is None and "provider_unavailable" not in codes(result)
    late = run(pair, [dep()], feed(row()), Policy(at=REQUEST.deadline_at, max_age=timedelta(days=1)))
    assert late.errors[0].code == "deadline" and not late.dependencies
    assert run(pair, None, feed()).status == "failed"


def test_cancelled_request_never_claims_provider_outcome(pair):
    cancelled = REQUEST.model_copy(update={"cancellation_requested": True})
    result = evaluate(cancelled, *pair, [dep()], feed(row()), policy=POLICY)
    assert result.status == "cancelled" and result.coverage[-1].status == "skipped"
    assert result.provider is None and not result.dependencies
