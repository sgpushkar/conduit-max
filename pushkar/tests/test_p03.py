"""Local P03 evidence and retry cases. No real repositories or scanners."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from coordination.contracts import Candidate, Coverage
from coordination.demo import FIXTURES
from coordination.retries import History
from coordination.verdict import Execution, Requirements, Results, evaluate


NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
CASES = json.loads((FIXTURES / "p03_rescans.json").read_bytes())
IDS = ("integrity", "rescan", "pytest")


@pytest.fixture
def data():
    # Extend the incomplete C3 candidate with independent, synthetic evidence.
    original = json.loads((FIXTURES / "C3.json").read_bytes())
    original["required_check_ids"] = list(IDS)
    template = original["checks"].pop()
    for key in IDS:
        ref = dict(template["evidence_refs"][0], id=f"ev-{key}", base_sha="base",
                   captured_at=NOW.isoformat(), ref_id=f"request-{key}", excerpt_redacted=key)
        original["checks"].append(dict(template, id=key, evidence_refs=[ref]))
    return original


def assess(data, **changes):
    binding = dict(schema_version="1.0.0", run_id="run-a", artifact_digest="d1")
    plan = Requirements(**binding, finding_id="f1", base_sha="base", base_tree="original",
                        candidate_tree="edited", started_at=NOW, ruleset_id="rules",
                        expected_files=2, suites=("pytest",))
    scan = Coverage(domain="sast", tool="fixture", status="completed", ruleset_id="rules",
                    expected_count=2, inspected_count=2)
    facts = dict(**binding, tested_tree="edited", patch_bytes=25, finished_at=NOW,
                 rescan=scan, remaining_findings=(), executions=executions())
    facts.update(changes)
    return evaluate(plan, Candidate.model_validate_json(json.dumps(data)), Results(**facts))


def executions(reverse=0, scan=0, suite=0, count=2):
    return tuple(Execution(check_id=key, evidence_id=f"ev-{key}", exit_code=code,
                           tests_run=count if key == "pytest" else None)
                 for key, code in zip(IDS, (reverse, scan, suite)))


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["case"])
def test_scanner_equivalents(data, case):
    scan = Coverage(domain="sast", tool="fixture", status=case["status"], ruleset_id="rules",
                    expected_count=2, inspected_count=2, reason=case["case"])
    decision = assess(data, executions=executions(scan=case["exit"]), rescan=scan,
                      remaining_findings=None if case["remaining"] is None else tuple(case["remaining"]))
    assert decision.outcome == case["expected"]
    if case["expected"] == "unresolved":
        assert History(3).assessed(decision).route == "unresolved"


@pytest.mark.parametrize("overrides,reason", [
    ({"executions": executions(reverse=1)}, "integrity:exit"),
    ({"executions": executions(reverse=None)}, "integrity:exit"),
    ({"executions": executions(count=0)}, "pytest:zero_tests"),
    ({"executions": executions(count=None)}, "pytest:zero_tests"),
    ({"executions": executions()[:-1]}, "pytest"),
    ({"executions": executions() * 2}, "integrity"),
    ({"rescan": None}, "rescan:coverage"),
    ({"rescan": Coverage(domain="sast", tool="fixture", status="completed", ruleset_id="rules",
                         expected_count=1, inspected_count=1)}, "rescan:coverage"),
    ({"rescan": Coverage(domain="sast", tool="fixture", status="completed", ruleset_id="other",
                         expected_count=2, inspected_count=2)}, "rescan:coverage"),
    ({"remaining_findings": None}, "rescan:coverage"),
    ({"remaining_findings": ("residual",)}, "rescan:remaining"),
    ({"patch_bytes": 0}, "tree"),
    ({"tested_tree": "modified_after_review"}, "tree"),
    ({"artifact_digest": "stale"}, "binding"),
    ({"run_id": "another"}, "binding"),
])
def test_pass_labels_cannot_override_runner_facts(data, overrides, reason):
    decision = assess(data, **overrides)
    assert decision.outcome == "unresolved" and reason in decision.blockers
    assert History(3).assessed(decision).route == "unresolved"


def test_cannot_remove_expected_suite(data):
    data["required_check_ids"].pop()
    data["checks"].pop()
    assert "requirements" in assess(data).blockers


@pytest.mark.parametrize("status", ["skipped", "not_performed", "inconclusive", "failed"])
def test_required_nonpass(data, status):
    data["checks"][2].update(status=status, reason="fixture")
    assert assess(data).outcome == "unresolved"


@pytest.mark.parametrize("change", [
    {"captured_at": (NOW - timedelta(seconds=1)).isoformat()},
    {"captured_at": (NOW + timedelta(seconds=1)).isoformat()},
    {"base_sha": "foreign"}, {"id": "foreign"}, {"source_agent": "coder"},
    {"target_id": "target-a"},
])
def test_stale_or_foreign_evidence(data, change):
    data["checks"][0]["evidence_refs"][0].update(change)
    assert "integrity:evidence" in assess(data).blockers


def test_empty_suite_plan_fails_closed():
    with pytest.raises(ValidationError, match="suites"):
        Requirements(schema_version="1.0.0", run_id="r", artifact_digest="d", finding_id="f",
                     base_sha="b", base_tree="old", candidate_tree="new", started_at=NOW,
                     ruleset_id="rules", expected_files=2, suites=())


def test_duplicate_evidence_is_not_proof(data):
    refs = data["checks"][2]["evidence_refs"]
    refs.append(data["checks"][0]["evidence_refs"][0])
    assert "pytest:evidence" in assess(data).blockers


def test_raw_failure_retained_in_history(data):
    result = assess(data, executions=executions(reverse=1))
    history = History(2).assessed(result)
    assert history.attempts[0].executions[0].exit_code == 1
    assert history.route == "unresolved"


def test_generation_retry_and_exhaustion(data):
    history = History(2).generation_failed("invalid_patch")
    assert history.route == "restore" and history.attempts[0].digest is None
    with pytest.raises(ValueError):
        history.assessed(assess(data))
    assert history.restored(expected_tree="base", actual_tree="other").reason == "restore_failed"
    ready = history.restored(expected_tree="base", actual_tree="base")
    assert ready.assessed(assess(data)).route == "awaiting_approval"
    spent = ready.generation_failed("invalid_patch")
    assert spent.reason == "budget_exhausted"
    assert [a.number for a in spent.attempts] == [1, 2]
    with pytest.raises(ValueError):
        spent.generation_failed("invalid_patch")


def test_terminal_rejection(data):
    data["review"]["verdict"] = "rejected"
    history = History(3).assessed(assess(data))
    assert history.route == "rejected"
    with pytest.raises(ValueError):
        history.generation_failed("invalid_patch")


def test_repeat_without_new_evidence_stops(data):
    data["review"]["verdict"] = "changes_requested"
    result = assess(data)
    history = History(6).assessed(result)
    assert history.route == "restore"
    history = history.restored(expected_tree="original", actual_tree="original").assessed(result)
    assert history.reason == "no_progress" and history.route == "unresolved"


def test_rescan_retry_preserves_only_supported_residuals(data):
    data["checks"][1].update(status="failed", reason="remaining")
    result = assess(data, remaining_findings=("f2",))
    history = History(3).assessed(result)
    assert history.route == "patch" and history.attempts[0].remaining == ("f2",)
    missing = assess(data, remaining_findings=("f2",), executions=executions(count=0))
    assert not missing.remaining_findings
    assert History(3).assessed(missing).route == "unresolved"


def test_only_a_real_suite_failure_can_retry(data):
    data["checks"][2].update(status="failed", reason="failed assertion")
    result = assess(data, executions=executions(suite=1))
    assert result.failed_suites == ("pytest",)
    assert History(3).assessed(result).route == "restore"
    for facts in (executions(suite=124), executions(suite=1, count=0), executions(suite=1, reverse=1)):
        assert History(3).assessed(assess(data, executions=facts)).route == "unresolved"


@pytest.mark.parametrize("limit", [0, -1, True])
def test_invalid_limits(limit):
    with pytest.raises(ValueError):
        History(limit)
