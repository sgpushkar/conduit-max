"""Measure recorded adapter fixtures without a provider, database or live target."""
import hashlib
import json
from pathlib import Path
import runpy
import sys
import tempfile


def evaluate():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    replay = runpy.run_path(str(root / "tests/repository_analysis/test_y08.py"))
    source = root / "fixtures/repository_analysis/labels.json"
    labels = json.loads(source.read_bytes())["scenarios"]
    counts = dict(tp=0, fp=0, tn=0, fn=0)
    gaps = []
    failures = []
    with tempfile.TemporaryDirectory() as folder:
        for index, case in enumerate(labels):
            result = replay["_evaluate_scenario"](Path(folder) / str(index), case)
            if (result["status"] != case["expected_outcome"]
                    or len(result["findings"]) != case["expected_finding_count"]):
                failures.append(case["scenario_id"])
            if case["category"] not in ("positive", "benign"):
                gaps.append(case["scenario_id"])
                continue
            positive = case["category"] == "positive"
            flagged = bool(result["findings"])
            counts[("t" if positive == flagged else "f") + ("p" if flagged else "n")] += 1

    def ratio(n, d):
        return {"numerator": n, "denominator": d, "value": n / d if d else None}

    tp, tn, fp, fn = (counts[key] for key in ("tp", "tn", "fp", "fn"))
    return {
        "scope": "Y08 synthetic adapter replay only",
        "labels_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "cases": len(labels), "excluded": gaps, "mismatches": failures, **counts,
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
        "false_positive_rate": ratio(fp, fp + tn),
        "release_decision": "hold",
    }


if __name__ == "__main__":
    summary = evaluate()
    print(json.dumps(summary, indent=2))
    sys.exit(1 if summary["mismatches"] else 0)
