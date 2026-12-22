"""Offline replays only. Do not import app.config or launch a tool."""
import copy
import json
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from repository_analysis.inventory import summarize
from repository_analysis.semgrep_adapter import Policy, validate_record
from repository_analysis.snapshot import Budget, Request, Scope, Snapshot, inventory

FIXTURE = json.loads((Path(__file__).parents[2] / "fixtures/repository_analysis/semgrep.json").read_text())
CASES = {item["id"]: item for item in FIXTURE["scenarios"]}
NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
END = NOW + timedelta(seconds=30)
SCOPE = Scope(run_id="run-a", request_id="request-a", actor_id="actor-a",
              repo_id="repo-a", base_sha="fixture-a")
REQUEST = Request(scope=SCOPE, schema_version="1.0.0", cancellation_requested=False,
                  deadline_at=END)
POLICY = Policy(ruleset_id="rules-a", rules=("demo.one", "demo.two"),
                version="fixture-1", max_findings=10)


@pytest.fixture
def inv(tmp_path):
    paths = ("api/main.py", "web/main.js")
    for path in paths:
        (tmp_path / path).parent.mkdir()
        (tmp_path / path).write_bytes(b"# inert fixture\n" * 10)
    snapshot = Snapshot(scope=SCOPE, root=tmp_path, approved_paths=paths,
                        allowed=True, expires_at=END,
                        budget=Budget(max_files=2, max_file_bytes=256,
                                      max_total_bytes=512, max_depth=1))
    return inventory(REQUEST, snapshot, now=lambda: NOW)


def parser(raw):
    """Fixture double for scanner.parse_semgrep's single-row legacy projection."""
    row, = json.loads(raw)["results"]
    extra = row["extra"]
    assert extra["lines"] == "[masked]" and extra["message"] == "Recorded scanner finding."
    severity = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}[extra["severity"]]
    return [SimpleNamespace(id="F1", rule=row["check_id"], file=row["path"],
                            line=row["start"]["line"], severity=severity)]


def recording(case="zero", **changes):
    return copy.deepcopy(FIXTURE["defaults"] | CASES[case]["record"] | changes)


def payload(case="zero", **changes):
    return json.loads(recording(case)["payload"]) | changes


def replay(inv, run, **opts):
    return validate_record(REQUEST, inv, POLICY, run, now=NOW, parser=opts.get("parser", parser))


def output(inv, **changes):
    return replay(inv, recording(payload=json.dumps(payload(**changes))))


def warnings(result):
    return {item.code for item in result.warnings}


@pytest.mark.parametrize("case", CASES)
def test_recorded_scenarios(inv, case):
    expected = CASES[case]["expected"]
    run = recording(case)
    original = copy.deepcopy(run)
    result = replay(inv, run)
    assert result.status == expected["status"]
    assert result.coverage[-1].status == expected["coverage"]
    assert result.coverage[-1].reason == expected["reason"]
    assert result.coverage[:-1] == inv.coverage
    assert len(result.findings) == expected["findings"]
    if expected["warning"]:
        assert expected["warning"] in warnings(result)
    if result.status in {"failed", "unavailable", "cancelled"}:
        assert result.errors[0].code == expected["reason"]
        assert result.errors[0].request_id == SCOPE.request_id
    if result.status == "completed":
        assert result.coverage[-1].inspected_count == 2
        assert result.coverage[-1].ruleset_id == POLICY.ruleset_id
        assert not result.errors and not result.warnings
    if case == "missing_tool":
        assert result.retrieved_count is None and result.coverage[-1].inspected_count is None
    encoded = result.model_dump_json(exclude_none=True)
    assert "SYNTHETIC_CANARY" not in encoded and "C:/private" not in encoded
    assert encoded == replay(inv, run).model_dump_json(exclude_none=True)
    assert run == original


def test_a2_parseable_errors_are_not_clean(inv):
    result = replay(inv, recording("a2"))
    assert result.status == "incomplete" and result.findings == ()
    assert result.retrieved_count == 0
    assert warnings(result) == {"scanner_errors"}
    assert result.coverage[-1].status == "incomplete" and result.coverage[-1].reason
    assert replay(inv, recording()).status == "completed"


@pytest.mark.parametrize("raw", ["", " ", "null", "[]", "{}", '{"results":null}',
                                 '{"results":{}}', '{"results":"[]"}',
                                 '{"results":[1],"results":[],"errors":[],"paths":'
                                 '{"scanned":["api/main.py","web/main.js"]}}'])
def test_malformed_payload(inv, raw):
    result = replay(inv, recording(payload=raw))
    assert result.status == "failed" and result.retrieved_count is None


@pytest.mark.parametrize("field", ["scope", "available", "outcome", "exit_code", "truncated", "payload"])
def test_missing_execution_metadata(inv, field):
    run = recording()
    del run[field]
    assert replay(inv, run).status == "failed"


@pytest.mark.parametrize("changes", [
    {"exit_code": False}, {"exit_code": None}, {"available": 1}, {"truncated": "false"},
    {"outcome": "unknown"}, {"outcome": "failed"}, {"outcome": "unavailable"},
    {"outcome": "timeout", "exit_code": 0}, {"outcome": "exited", "exit_code": -1},
])
def test_bad_execution_never_succeeds(inv, changes):
    assert replay(inv, recording(**changes)).status == "failed"


@pytest.mark.parametrize("key", ["actor_id", "request_id", "repo_id", "run_id", "base_sha"])
def test_scope_binding(inv, key):
    run = recording("one")
    run["scope"][key] = "SYNTHETIC_CANARY"
    result = replay(inv, run)
    assert result.errors[0].code == "scope_mismatch" and not result.findings
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


@pytest.mark.parametrize("changes,code", [
    ({"ruleset_id": "other"}, "ruleset_changed"), ({"version": None}, "unverified_version"),
    ({"checked_rules": ["demo.one"]}, "unverified_checks"),
    ({"checked_rules": ["demo.one", "demo.one"]}, "unverified_checks"),
    ({"truncated": True}, "truncated"), ({"diagnostics": ["private"]}, "execution_diagnostics"),
])
def test_partial_metadata(inv, changes, code):
    result = replay(inv, recording("one", **changes))
    assert result.status == "incomplete" and code in warnings(result)
    assert result.findings[0].line == 7
    if code == "ruleset_changed":
        assert result.coverage[-1].ruleset_id is None


@pytest.mark.parametrize("changes,code", [
    ({"errors": None}, "invalid_errors"), ({"errors": {}}, "invalid_errors"),
    ({"skipped_rules": ["demo.one"]}, "skipped_rules"),
    ({"paths": {"scanned": ["api/main.py", "api/main.py"]}}, "invalid_coverage"),
    ({"paths": {"scanned": ["foreign"]}}, "invalid_coverage"),
    ({"paths": {"scanned": [], "skipped": ["unsupported"]}}, "unsupported_scope"),
    ({"paths": {"scanned": [None]}}, "invalid_coverage"),
    ({"warnings": [{"nested": "SYNTHETIC_CANARY"}]}, "scanner_warnings"),
    ({"unknown": True}, "unknown_output"),
])
def test_coverage_is_independent_of_result_count(inv, changes, code):
    result = output(inv, **changes)
    assert result.status == "incomplete" and code in warnings(result)
    assert not result.findings and "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_absent_errors_not_success(inv):
    data = payload()
    del data["errors"]
    assert replay(inv, recording(payload=json.dumps(data))).status == "incomplete"


def test_missing_diagnostics_and_unverified_location(inv):
    run = recording()
    del run["diagnostics"]
    result = replay(inv, run)
    assert result.status == "incomplete" and warnings(result) == {"missing_diagnostics"}
    data = payload("one", paths={"scanned": ["web/main.js"]})
    partial = replay(inv, recording(payload=json.dumps(data)))
    assert partial.status == "incomplete" and partial.findings[0].file == "api/main.py"
    assert warnings(partial) == {"partial_coverage", "unverified_location"}


def test_no_other_fixture_can_report_complete_zero(inv):
    results = {name: replay(inv, recording(name)) for name in CASES}
    assert {name for name, result in results.items()
            if result.status == "completed" and not result.findings} == {"zero"}


def test_parser_output_cannot_inject_messages(inv):
    def noisy(raw):
        item, = parser(raw)
        item.message = item.evidence = "SYNTHETIC_CANARY"
        return [item]

    result = replay(inv, recording("one"), parser=noisy)
    assert result.status == "completed" and result.findings[0].line == 7
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_deadline_during_parser_discards_evidence(inv, monkeypatch):
    class Clock:
        current = NOW

        @classmethod
        def now(cls, tz):
            return cls.current

    def slow(raw):
        Clock.current = END
        return parser(raw)

    monkeypatch.setattr("repository_analysis.semgrep_adapter.datetime", Clock)
    result = validate_record(REQUEST, inv, POLICY, recording("one"), parser=slow)
    assert result.status == "failed" and result.errors[0].code == "deadline"
    assert not result.findings


def test_severity_and_legacy_ordinals(inv):
    row = payload("one")["results"][0]
    rows = [row | {"extra": row["extra"] | {"severity": level}}
            for level in ("ERROR", "WARNING", "INFO")]
    rows[1].update(path="web/main.js", check_id="demo.two", start={"line": 1})
    result = output(inv, results=rows)
    assert result.status == "completed"
    assert [(f.id, f.file, f.line, f.rule, f.severity) for f in result.findings] == [
        ("F1", "api/main.py", 7, "demo.one", "high"),
        ("F2", "web/main.js", 1, "demo.two", "medium"),
        ("F3", "api/main.py", 7, "demo.one", "low")]
    assert all(f.evidence == "[masked]" for f in result.findings)


@pytest.mark.parametrize("bad", [
    None, {}, {"start": {"line": 0}}, {"start": {"line": True}}, {"start": {}},
    {"path": "../outside"}, {"path": "C:/private/SYNTHETIC_CANARY"},
    {"check_id": "SYNTHETIC_CANARY"}, {"extra": {"severity": "CRITICAL", "message": "x"}},
    {"extra": {"severity": "INFO"}}, {"extra": None},
])
def test_invalid_row_does_not_hide_valid_neighbor(inv, bad):
    row = payload("one")["results"][0]
    result = output(inv, results=[row | bad if bad else bad, row])
    assert result.status == "incomplete" and warnings(result) == {"invalid_finding"}
    assert result.retrieved_count == 2 and result.omitted_count == 1
    assert [f.id for f in result.findings] == ["F2"]
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_missing_evidence_and_failed_process(inv):
    row = payload("one")["results"][0]
    del row["extra"]["lines"]
    result = output(inv, results=[row])
    assert "missing_evidence" in warnings(result) and result.findings[0].line == 7
    failed = replay(inv, recording("one", exit_code=3))
    assert failed.status == "failed" and len(failed.findings) == 1


def test_limit_preserves_counts(inv):
    rows = payload("one")["results"] * 11
    result = output(inv, results=rows)
    assert result.retrieved_count == 11 and result.omitted_count == 1
    assert len(result.findings) == 10 and "finding_limit" in warnings(result)
    assert result.status == "incomplete"


def test_parser_failure_is_redacted(inv):
    def broken(raw):
        raise ValueError("SYNTHETIC_CANARY")

    for injected in (broken, lambda raw: [], lambda raw: [SimpleNamespace(id="F9")]):
        result = replay(inv, recording("one"), parser=injected)
        assert result.status == "incomplete" and "invalid_finding" in warnings(result)
        assert "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_prior_inventory_gaps_and_context(inv):
    prior = inv.coverage[0].model_copy(update={"status": "incomplete", "reason": "file_count",
                                               "expected_count": 3})
    partial = inv.model_copy(update={"status": "incomplete", "truncated": True, "coverage": (prior,)})
    ctx = summarize(REQUEST, partial, "main", now=NOW)
    before = ctx.model_dump_json()
    result = replay(partial, recording())
    assert result.status == "incomplete" and result.coverage[0] == prior
    assert warnings(result) == {"inventory_incomplete"}
    assert ctx.repo_context.languages == ("JavaScript", "Python")
    assert summarize(REQUEST, partial, "main", now=NOW).model_dump_json() == before


def test_authority_and_deadline(inv):
    for source in (inv.model_copy(update={"run_id": "other"}),
                   inv.model_copy(update={"status": "failed"})):
        assert replay(source, recording()).status == "failed"
    late = validate_record(REQUEST, inv, POLICY, recording("one"), now=END, parser=parser)
    assert late.errors[0].code == "deadline" and not late.findings
    cancelled = REQUEST.model_copy(update={"cancellation_requested": True})
    result = validate_record(cancelled, inv, POLICY, recording("one"), now=NOW, parser=parser)
    assert result.status == "cancelled" and not result.findings


def test_no_external_operations(inv, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected external operation")

    with monkeypatch.context() as patch:
        for owner, name in [(Path, "open"), (socket.socket, "connect"), (socket, "create_connection"),
                            (subprocess, "Popen")]:
            patch.setattr(owner, name, forbidden)
        patch.setattr(sys, "meta_path", [])
        result = replay(inv, recording("privacy"))
    assert result.findings[0].evidence == "[masked]"
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()
