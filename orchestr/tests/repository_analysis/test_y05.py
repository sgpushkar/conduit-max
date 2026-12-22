"""Inert recorded evidence. No actual environment or configuration files are read."""
import copy
import json
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from repository_analysis.inventory import summarize
from repository_analysis.secrets_adapter import evaluate
from repository_analysis.snapshot import Budget, Request, Scope, Snapshot, inventory

FIXTURES = Path(__file__).parents[2] / "fixtures" / "repository_analysis"
CONFIG = json.loads((FIXTURES / "configurations.json").read_text())
RECORDS = json.loads((FIXTURES / "secrets.json").read_text())
NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
REQUEST = Request(scope=Scope(run_id="run-a", request_id="request-a", actor_id="actor-a",
                              repo_id="repo-a", base_sha="fixture-a"),
                  schema_version="1.0.0", deadline_at=NOW + timedelta(minutes=1),
                  cancellation_requested=False)


def upstream(root, extra=(), limit=20, proxy=True):
    paths = (*CONFIG["benign"], "demo/main.py", *extra)
    for path in paths:
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"# inert\n# fixture\n")
    snap = Snapshot(scope=REQUEST.scope, root=root, approved_paths=paths, allowed=True,
                    expires_at=REQUEST.deadline_at,
                    budget=Budget(max_files=limit, max_file_bytes=64, max_total_bytes=512, max_depth=3))
    inv = inventory(REQUEST, snap, now=lambda: NOW)
    claims = [{"path": "demo/proxy.conf", "proxy_config": True}] if proxy else []
    return inv, summarize(REQUEST, inv, "main", json.dumps({"files": claims}), now=NOW)


@pytest.fixture
def pair(tmp_path):
    return upstream(tmp_path)


def recorded(pair, name="empty", **updates):
    data = copy.deepcopy(RECORDS[name])
    if name != "missing":
        data["scanned"] = [entry.path for entry in pair[0].files]
    return data | updates


def run(pair, record, configs=CONFIG["benign"]):
    return evaluate(REQUEST, *pair, record, configs, now=NOW)


def private(result):
    for text in (repr(result), str(result.model_dump()), result.model_dump_json()):
        assert "SYNTHETIC_CANARY" not in text and "C:/private" not in text
    assert all(item.evidence == "[masked]" for item in result.evidence)


def test_benign_and_empty(pair):
    result = run(pair, recorded(pair))
    assert result.status == "completed" and not result.evidence
    assert not result.warnings and not result.errors
    assert result.coverage[:-2] == pair[1].coverage
    assert all(c.status == "completed" and c.inspected_count == c.expected_count
               for c in result.coverage)
    assert all(c.status == "recognized" and c.intent == "declared" for c in result.declarations)
    assert {c.format: c.ports for c in result.declarations} == {
        "proxy": (8080,), "dockerfile": (8080,), "compose_metadata": (8000, 8080),
        "environment": (8000,), "json": (8000,)}


def test_recorded_masking_and_nested_values(pair, caplog, capsys):
    result = run(pair, recorded(pair, "populated"), CONFIG["benign"] | CONFIG["markers"])
    private(result)
    assert result.status == "incomplete"  # unknown JSON key
    assert {(e.source, e.file, e.line, e.rule) for e in result.evidence} == {
        ("gitleaks", "demo/main.py", 2, "synthetic-demo"),
        ("gitleaks", "demo/example.env", 2, "synthetic-example"),
        ("configuration", "demo/example.env", 2, "synthetic-marker"),
        ("configuration", "demo/settings.json", 1, "synthetic-marker")}
    finding = next(e for e in result.evidence if e.rule == "synthetic-demo")
    assert (finding.severity, finding.confidence) == ("high", "medium")
    assert "SYNTHETIC_CANARY" not in caplog.text + str(capsys.readouterr())


def test_partial_diagnostics(pair):
    result = run(pair, recorded(pair, "partial"))
    private(result)
    assert len(result.evidence) == 1 and result.status == "incomplete"
    assert {"invalid_location", "unverified_diagnostics", "possible_truncation",
            "provider_incomplete"} <= {w.code for w in result.warnings}
    assert result.coverage[-2].status == "incomplete"


@pytest.mark.parametrize("name,status", [("missing", "unavailable"), (None, "unavailable"),
                                         ("malformed", "failed")])
def test_provider_gaps_preserve_config(pair, name, status):
    result = run(pair, recorded(pair, name) if name else None, CONFIG["benign"] | CONFIG["markers"])
    private(result)
    assert result.status == "incomplete" and result.coverage[-2].status == status
    assert result.coverage[-2].reason and result.coverage[-2].inspected_count is None
    assert len(result.evidence) == 2 and all(e.source == "configuration" for e in result.evidence)


@pytest.mark.parametrize("change", [
    {"RuleID": "SYNTHETIC_CANARY"}, {"File": "../demo/main.py"}, {"File": "C:/private/SYNTHETIC_CANARY"},
    {"File": "demo/missing.py"}, {"StartLine": 0}, {"StartLine": True}, {"StartLine": "2"},
])
def test_invalid_locations(pair, change):
    data = recorded(pair, "populated")
    data["results"][0].update(change)
    result = run(pair, data)
    private(result)
    assert result.status == "incomplete" and [e.rule for e in result.evidence] == ["synthetic-example"]


@pytest.mark.parametrize("updates", [
    {"results": None}, {"diagnostics": None}, {"scanned": []}, {"truncated": None},
    {"status": "unsupported"}, {"status": "failed"}, {"status": "unavailable"},
    {"diagnostics": [{"nested": ["SYNTHETIC_CANARY"]}]},
])
def test_no_false_empty_success(pair, updates):
    result = run(pair, recorded(pair, **updates))
    assert result.status == "incomplete" and result.coverage[-2].reason
    private(result)


@pytest.mark.parametrize("name,bad,unknown", [
    ("example.env", "PORT=oops", "OTHER=unused"),
    ("Dockerfile", "EXPOSE 99999", "UNKNOWN inert"),
    ("proxy.conf", "listen 0;", "other inert;"),
    ("settings.json", '{"port":80,"port":81}', '{"other":1}'),
    ("compose.yaml", '{"ports":[true]}', '{"other":1}'),
])
def test_configuration_parsers(pair, name, bad, unknown):
    path = "demo/" + name
    for text, status in [(bad, "malformed"), (unknown, "unknown"), ("", "malformed")]:
        result = run(pair, recorded(pair), CONFIG["benign"] | {path: text})
        assert result.status == "incomplete"
        assert next(d.status for d in result.declarations if d.file == path) == status
        assert result.coverage[-1].reason == "configuration_" + status
        assert text == "" or text not in result.model_dump_json()


def test_yaml_unsupported(tmp_path):
    pair = upstream(tmp_path, extra=("demo/settings.yaml",))
    result = run(pair, recorded(pair), CONFIG["benign"] | CONFIG["unsupported"])
    assert result.status == "incomplete" and result.coverage[-1].reason == "configuration_unsupported"
    assert next(d for d in result.declarations if d.format == "yaml").status == "unsupported"


def test_raw_compose_and_invalid_json(pair):
    configs = CONFIG["benign"] | {"demo/compose.yaml": "services: {}",
                                  "demo/settings.json": '{"value": NaN}'}
    result = run(pair, recorded(pair), configs)
    assert {w.code for w in result.warnings} == {"configuration_unsupported", "configuration_malformed"}


def test_y02_gap_and_untrusted_config_reference(pair):
    inv, _ = pair
    claims = [{"path": p, "proxy_config": True}
              for p in ("demo/proxy.conf", "demo/main.py", "missing.conf")]
    ctx = summarize(REQUEST, inv, "main", json.dumps({"files": claims}), now=NOW)
    assert inv.status == "completed" and ctx.status == "incomplete"
    result = run((inv, ctx), recorded(pair), CONFIG["benign"] | {"demo/main.py": "SYNTHETIC_CANARY"})
    assert result.coverage[:-2] == ctx.coverage
    assert {w.code for w in result.warnings} == {"upstream_incomplete", "unapproved_reference"}
    private(result)


def test_genuine_inventory_exclusion(tmp_path):
    pair = upstream(tmp_path, extra=("vendor/ignored.py",))
    data = recorded(pair, "populated")
    data["results"][0]["File"] = "vendor/ignored.py"
    result = run(pair, data)
    assert result.status == "incomplete" and pair[0].gaps[0].reason == "vendor"
    assert "ignored.py" not in result.model_dump_json()
    assert [e.file for e in result.evidence] == ["demo/example.env"]


def test_missing_and_unapproved_references(tmp_path):
    pair = upstream(tmp_path, proxy=False)
    configs = dict(CONFIG["benign"])
    del configs["demo/Dockerfile"]
    result = run(pair, recorded(pair), configs)
    assert {w.code for w in result.warnings} == {"missing_configuration", "unapproved_reference"}
    assert all(d.file not in {"demo/proxy.conf", "demo/Dockerfile"} for d in result.declarations)


def test_truncated_and_excluded_files(tmp_path):
    pair = upstream(tmp_path, extra=("vendor/ignored.py",), limit=3)
    result = run(pair, recorded(pair, "populated"), CONFIG["benign"] | CONFIG["markers"])
    assert result.status == "incomplete" and result.coverage[:-2] == pair[1].coverage
    assert result.coverage[0].reason == "file_count"
    assert "upstream_incomplete" in {w.code for w in result.warnings}
    assert all(e.file in {item.path for item in pair[0].files} for e in result.evidence)


def test_scope_and_deadline(pair):
    inv, ctx = pair
    for result in (run((inv.model_copy(update={"run_id": "other"}), ctx), recorded(pair)),
                   evaluate(REQUEST, inv, ctx, None, {}, now=REQUEST.deadline_at),
                   evaluate(REQUEST.model_copy(update={"cancellation_requested": True}),
                            inv, ctx, None, {}, now=NOW)):
        assert result.status in {"failed", "cancelled"} and not result.evidence
        assert result.errors[0].request_id == "request-a"


def test_deterministic_duplicate_and_offline(pair, monkeypatch):
    data = recorded(pair, "populated")
    configs = CONFIG["benign"]
    before = copy.deepcopy((pair, data, configs))

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected external operation")

    with monkeypatch.context() as patch:
        for owner, name in [(Path, "open"), (socket.socket, "connect"),
                            (socket, "create_connection"), (subprocess, "Popen")]:
            patch.setattr(owner, name, forbidden)
        patch.setattr(sys, "meta_path", [])
        result = run(pair, data, configs)
        again = run(pair, data | {"results": data["results"][::-1] * 2},
                    dict(reversed(list(configs.items()))))
    assert before == (pair, data, configs)
    assert result.status == "completed" and len(result.evidence) == 2
    assert result.model_dump_json() == again.model_dump_json()
    private(result)
