"""Y06 replay with actual Y01–Y05 boundaries and the existing fixture parser."""
import copy
import json
import socket
import subprocess
from datetime import timedelta
from itertools import permutations
from pathlib import Path

import pytest

from repository_analysis import dependencies as deps, secrets_adapter as secrets
from repository_analysis.inventory import summarize
from repository_analysis.normalize import aggregate
from repository_analysis.semgrep_adapter import Policy, validate_record
from repository_analysis.snapshot import Budget, Error, Snapshot, inventory
from test_y03 import NOW, REQUEST, END, parser, payload, recording

HERE = Path(__file__).parents[2] / "fixtures" / "repository_analysis"
DATA = json.loads((HERE / "aggregate.json").read_text())
SECRET = json.loads((HERE / "secrets.json").read_text())


def build(root, limit=20):
    for path in DATA["paths"]:
        file = root / path
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(b"# inert\n" * 10)
    snap = Snapshot(scope=REQUEST.scope, root=root, approved_paths=tuple(DATA["paths"]),
                    expires_at=END, allowed=True, budget=Budget(max_files=limit, max_depth=2,
                    max_file_bytes=200, max_total_bytes=2000))
    inv = inventory(REQUEST, snap, now=lambda: NOW)
    return inv, summarize(REQUEST, inv, "main", now=NOW)


@pytest.fixture
def pair(tmp_path):
    return build(tmp_path)


def outputs(pair, empty=False, stale=False, optional=True, rows=None):
    inv, ctx = pair
    paths = [f.path for f in inv.files]
    if rows is None:
        rows = [] if empty else [payload("one")["results"][0] | {"path": "demo/main.py"}]
    raw = payload(results=rows, paths={"scanned": paths})
    policy = Policy(ruleset_id="rules-a", rules=tuple(DATA["rules"]), version="fixture-1", max_findings=10)
    scan = validate_record(REQUEST, inv, policy, recording(payload=json.dumps(raw),
                           checked_rules=DATA["rules"]), parser=parser, now=NOW)
    feed = DATA["provider"] | {"records": [] if empty else [DATA["advisory"]]}
    dep = deps.evaluate(REQUEST, inv, ctx, [] if empty else [DATA["dependency"]],
                        feed if optional else None, policy=deps.Policy(
                            at=NOW, max_age=timedelta(days=0 if stale else 1)))
    record = SECRET["empty" if empty else "populated"] | {"scanned": paths}
    config = {"demo/example.env": "MODE=demo"} if empty else DATA["config"]
    secret = secrets.evaluate(REQUEST, inv, ctx, record, config, now=NOW)
    return scan, dep, secret


def run(pair, results, cap=DATA["limit"]):
    return aggregate(REQUEST, *pair, results, max_findings=cap, now=NOW)


def test_all_sources(pair):
    result = run(pair, outputs(pair))
    assert result.status == "completed" and not result.no_findings_in_scope
    assert result.total_count == result.returned_count == 5
    assert {c.tool for c in result.coverage} == {
        "snapshot", "repo_context", "semgrep", "advisories", "gitleaks", "configuration"}
    assert any(c.root == "demo" and c.status == "completed" for c in result.coverage)
    by_kind = {f.category: f for f in result.findings}
    assert set(by_kind) == {"code", "dependency", "secret", "configuration"}
    assert by_kind["code"].confidence is None and by_kind["code"].line == 7
    assert by_kind["dependency"].severity is None
    assert by_kind["dependency"].package.version == "1.0.0"
    assert by_kind["configuration"].line == 2
    assert all(s.evidence == "[masked]" for f in result.findings for s in f.evidence_refs)
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_complete_zero(pair):
    result = run(pair, outputs(pair, empty=True))
    assert result.no_findings_in_scope and result.status == "completed"
    assert result.total_count == 0 and not result.findings


def test_order_repeat_duplicates_and_immutability(pair, monkeypatch):
    values = outputs(pair)
    before = copy.deepcopy((pair, values))
    baseline = run(pair, values).model_dump_json()

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected external operation")

    with monkeypatch.context() as patch:
        for obj, attr in [(Path, "open"), (subprocess, "Popen"), (socket.socket, "connect"),
                          (socket, "create_connection")]:
            patch.setattr(obj, attr, forbidden)
        for order in permutations(values):
            assert run(pair, order).model_dump_json() == baseline
        assert run(pair, values * 2).model_dump_json() == baseline
    assert before == (pair, values)


def test_rules_and_duplicate_filenames(pair):
    raw = payload("one")["results"][0]
    rows = [raw | {"path": path, "check_id": rule}
            for path in ("demo/main.py", "other/main.py") for rule in ("demo.one", "demo.two")]
    values = outputs(pair, rows=rows)
    result = run(pair, values)
    reverse = values[0].model_copy(update={"findings": values[0].findings[::-1]})
    assert run(pair, [reverse, *values[1:]]) == result
    code = [f for f in result.findings if f.category == "code"]
    assert len({f.id for f in code}) == 4
    assert len({f.id for f in result.findings}) == len(result.findings)


def test_cross_tool_merge_and_conflicts(pair):
    row = payload("one")["results"][0] | {"check_id": "synthetic-demo",
                                         "path": "demo/main.py", "start": {"line": 2}}
    scan, dep, secret = outputs(pair, rows=[row, row])
    original = run(pair, [scan, dep, secret])
    finding, = [f for f in original.findings if f.rule == "synthetic-demo"]
    assert {(s.tool, s.reference) for s in finding.evidence_refs} == {
        ("semgrep", "F1"), ("semgrep", "F2"), ("gitleaks", "synthetic-demo")}
    assert finding.confidence == "medium" and finding.severity == "high"
    changed = next(e for e in secret.evidence if e.rule == "synthetic-demo")
    changed = changed.model_copy(update={"severity": "low", "confidence": "high"})
    more = secret.model_copy(update={"evidence": (*secret.evidence, changed)})
    result = run(pair, [more, scan, dep])
    merged, = [f for f in result.findings if f.id == finding.id]
    assert merged.severity is merged.confidence is None
    assert merged.conflicts == ("severity", "confidence") and len(merged.evidence_refs) == 4
    assert result.status == "incomplete"


def test_package_identity_and_support(pair):
    scan, _, secret = outputs(pair)
    base = DATA["dependency"]
    rows = [base, base | {"source": "slot-2"},
            base | {"resolved": "2.0.0", "declared": "2.0.0", "source": "slot-3"},
            base | {"root": "other", "manifest": "other/pyproject.toml", "lockfile": "other/fixture.lock"}]
    adv = DATA["advisory"]
    dep = deps.evaluate(REQUEST, *pair, rows, DATA["provider"] | {"records": [
        adv, adv | {"version": "2.0.0"}, adv | {"reference": "SYNTHETIC-ADV-002"}]},
        policy=deps.Policy(at=NOW, max_age=timedelta(days=1)))
    result = run(pair, [scan, dep, secret])
    items = [f for f in result.findings if f.rule == adv["reference"]]
    assert {(f.package.root, f.package.version) for f in items} == {
        ("demo", "1.0.0"), ("other", "1.0.0"), ("demo", "2.0.0")}
    assert len({f.id for f in items}) == 3
    assert sorted(len(f.evidence_refs) for f in items) == [1, 1, 2]
    assert sum(f.rule == "SYNTHETIC-ADV-002" for f in result.findings) == 2


@pytest.mark.parametrize("mode", ["missing", "partial", "failed", "empty", "unsupported",
                                  "absent_coverage", "missing_count", "unavailable"])
def test_no_false_zero(pair, mode):
    scan, dep, secret = outputs(pair, empty=True, optional=mode != "unavailable")
    changes = {"partial": {"status": "incomplete"}, "failed": {"status": "failed"},
               "absent_coverage": {"coverage": ()}, "missing_count": {"retrieved_count": None}}
    results = [scan.model_copy(update=changes.get(mode, {})), dep, secret]
    if mode == "missing":
        results.pop(1)
    if mode == "empty":
        results = []
    if mode == "unsupported":
        results.append({"unsafe": "SYNTHETIC_CANARY"})
    result = run(pair, results)
    assert not result.findings and not result.no_findings_in_scope and result.status != "completed"
    assert result.warnings or result.errors
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_stale_and_unavailable(pair):
    for kwargs, reason in [({"stale": True}, "dataset_stale"),
                           ({"optional": False}, "provider_unavailable")]:
        result = run(pair, outputs(pair, **kwargs))
        assert result.status == "incomplete"
        assert {f.category for f in result.findings} == {"code", "secret", "configuration"}
        assert any(c.root == "demo" and c.reason == reason for c in result.coverage)


def test_truncated_inventory(tmp_path):
    pair = build(tmp_path, limit=5)
    result = run(pair, outputs(pair, empty=True))
    assert not result.no_findings_in_scope
    assert any(c.tool == "snapshot" and c.reason == "file_count" for c in result.coverage)


def test_cap_after_merge(pair):
    values = outputs(pair)
    exact = run(pair, values * 2, 5)
    assert not exact.truncated and exact.omitted_count == 0
    limited = run(pair, values * 2, 2)
    assert limited == run(pair, reversed(values), 2)
    assert limited.findings == exact.findings[:2] and limited.truncated
    assert (limited.total_count, limited.returned_count, limited.omitted_count) == (5, 2, 3)
    assert limited.status == "incomplete" and any(c.reason == "finding_limit" for c in limited.coverage)
    for bad in (0, -1, True):
        with pytest.raises(ValueError):
            run(pair, values, bad)


def test_nested_privacy_and_scope(pair):
    scan, dep, secret = outputs(pair)
    marker = "SYNTHETIC_CANARY"
    warning = Error(code=marker, message_redacted=marker, agent_id="scanner", request_id=marker)
    bad = scan.coverage[-1].model_copy(update={"reason": marker, "ruleset_id": marker})
    noisy = scan.model_copy(update={"warnings": (warning,), "errors": (warning,),
                                   "coverage": (*scan.coverage[:-1], bad)})
    result = run(pair, [noisy, dep, secret])
    assert marker not in result.model_dump_json() and marker not in repr(result)
    assert result.status == "incomplete"
    for field in ("base_sha", "request_id", "run_id"):
        wrong = dep.model_copy(update={field: "foreign"})
        rejected = run(pair, [scan, wrong, secret])
        assert not rejected.findings and rejected.status == "failed"
        assert rejected.errors[0].code == "scope_mismatch"


def test_unsupported_root_preserves_other_tools(pair):
    scan, _, secret = outputs(pair)
    dep = deps.evaluate(REQUEST, *pair, [DATA["dependency"] | {"root": "absent"}],
                        DATA["provider"] | {"records": []},
                        policy=deps.Policy(at=NOW, max_age=timedelta(days=1)))
    result = run(pair, [scan, dep, secret])
    assert result.status == "incomplete" and len(result.findings) == 4
    assert "unsupported_root" in {w.code for w in result.warnings}
    assert all(c.root != "absent" for c in result.coverage)


def test_contradictory_empty_records(pair):
    scan, dep, secret = outputs(pair, empty=True)
    for adapter, field in [(dep, "advisories"), (secret, "configuration")]:
        coverage = tuple(c.model_copy(update={"expected_count": 99, "inspected_count": 99})
                         if c.tool == field else c for c in adapter.coverage)
        changed = adapter.model_copy(update={"coverage": coverage})
        result = run(pair, [scan, changed, secret if adapter is dep else dep])
        assert not result.no_findings_in_scope
        assert any(c.tool == field and c.reason == "scope_count_mismatch" for c in result.coverage)


def test_failed_required_preserves_partial_evidence(pair):
    scan, dep, secret = outputs(pair)
    failed = scan.model_copy(update={"status": "failed"})
    result = run(pair, [failed, dep, secret])
    assert result.status == "incomplete" and result.returned_count == 5
    assert any(c.tool == "semgrep" and c.status == "failed" for c in result.coverage)


def test_cancellation_and_deadline(pair):
    scan, dep, secret = outputs(pair)
    cancelled = run(pair, [secret, dep, scan.model_copy(update={"status": "cancelled"})])
    assert cancelled.status == "cancelled" and not cancelled.findings
    late = aggregate(REQUEST, *pair, [scan, dep, secret], max_findings=5, now=END)
    assert late.status == "failed" and not late.no_findings_in_scope
