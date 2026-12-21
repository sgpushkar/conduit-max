import json

import pytest
from pydantic import ValidationError

from coordination.demo import FIXTURES, SCENARIOS, replay


def fixture(scenario):
    return json.loads((FIXTURES / f"{scenario}.json").read_bytes())


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_round_trip(scenario):
    data = fixture(scenario)
    model = SCENARIOS[scenario].model_validate_json(json.dumps(data))
    assert json.loads(model.model_dump_json(exclude_none=True)) == data


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_unknown_major(scenario):
    data = fixture(scenario)
    data["schema_version"] = "2.0.0"
    with pytest.raises(ValidationError, match="schema_version"):
        SCENARIOS[scenario].model_validate_json(json.dumps(data))


def test_empty_scan_and_inspection_are_distinct():
    assert "target_id" not in fixture("C1")
    assert replay("C1")["outcome"] == "no_findings_in_scope"
    assert replay("C2")["outcome"] == "incomplete"
    assert replay("C2")["observations"] == 1
    assert replay("C2")["coverage_gaps"] == ["os_services"]


@pytest.mark.parametrize("field", ["mode", "target_id", "evidence", "count", "reason", "facts"])
def test_invalid_scope_and_coverage(field):
    data = fixture("C2")
    observation = data["observations"][0]
    if field == "mode":
        data["mode"] = "supervised_remediation"
    elif field == "target_id":
        del data["target_id"]
    elif field == "evidence":
        observation["evidence_refs"][0]["target_id"] = "foreign"
    elif field == "count":
        data["coverage"][0]["inspected_count"] = 0
    elif field == "facts":
        observation["facts"]["raw"] = "unexpected"
    else:
        del data["coverage"][1]["reason"]
    with pytest.raises(ValidationError):
        SCENARIOS["C2"].model_validate_json(json.dumps(data))


def test_missing_required_result_blocks_approved_candidate():
    assert replay("C3")["blockers"] == ["rescan"]
    assert replay("C3")["outcome"] == "unresolved"


@pytest.mark.parametrize("status", ["failed", "skipped", "not_performed", "inconclusive"])
def test_nonpass_does_not_count(status):
    data = fixture("C3")
    data["checks"][0].update(status=status, reason="synthetic failure")
    assert SCENARIOS["C3"].model_validate_json(json.dumps(data)).blockers() == ["integrity", "rescan"]


def test_duplicate_and_stale_results():
    data = fixture("C3")
    data["checks"].append(data["checks"][0])
    assert "integrity" in SCENARIOS["C3"].model_validate_json(json.dumps(data)).blockers()
    data["checks"][0]["evidence_refs"][0]["artifact_digest"] = "stale"
    with pytest.raises(ValidationError, match="candidate-bound"):
        SCENARIOS["C3"].model_validate_json(json.dumps(data))


def test_authoritative_cancellation():
    result = replay("C4")
    assert result["duplicates"] == 1 and result["recovered"] == [3]
    assert result["outcome"] == "cancelled"


@pytest.mark.parametrize("field,value", [("run_id", "foreign"), ("state", "queued"), ("seq", 9)])
def test_reject_conflicting_replays(field, value):
    data = fixture("C4")
    data["received"][2][field] = value
    with pytest.raises(ValidationError):
        SCENARIOS["C4"].model_validate_json(json.dumps(data))
