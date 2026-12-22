"""Replay synthetic contract records without loading the API, Git or a worker."""
import argparse
import json
from pathlib import Path

from .contracts import Candidate, Inspection, Replay


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "coordination"
SCENARIOS = {"C1": Inspection, "C2": Inspection, "C3": Candidate, "C4": Replay}


def replay(scenario: str) -> dict:
    model = SCENARIOS[scenario]
    record = model.model_validate_json((FIXTURES / f"{scenario}.json").read_bytes())
    result = {"scenario": scenario, "run_id": record.run_id, "fixture_only": True}
    if isinstance(record, Inspection):
        gaps = [item.domain for item in record.coverage if item.status != "completed"]
        result.update(observations=len(record.observations), coverage_gaps=gaps,
                      outcome="incomplete" if gaps else "no_findings_in_scope")
    elif isinstance(record, Candidate):
        blocked = record.blockers()
        result.update(blockers=blocked, outcome="unresolved" if blocked else "requires_evaluation")
    else:
        received = {event.seq for event in record.received}
        result.update(recovered=[e.seq for e in record.history if e.seq not in received],
                      duplicates=len(record.received) - len(received),
                      outcome=record.history[-1].state)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, required=True)
    print(json.dumps(replay(parser.parse_args().scenario)))
