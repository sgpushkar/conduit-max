from copy import deepcopy

import pytest

from coordination.builder import build, initial
from coordination.checkpoints import memory
from coordination.delivery import Delivery
from coordination.projections import Quarantined, project, read_history
from coordination.rehearsal import Evidence, Outcome, PARITY, REQUIRED, blockers, metrics
from test_p04 import SCOPE, legacy, validate_run
from test_p05 import Harness
from test_p07 import CONFIG, START, scripted
from test_p08 import job, worker, harness


REV = "a" * 40
MANIFEST = tuple(Evidence(name=k, revision=REV, artifact="b" * 64, result="passed",
                          environment="integrated") for k in sorted(REQUIRED))
LABEL = Outcome(finding="sample", expected_finding=True, detected=True, expected_fixed=True,
                verified=True, regression=False, attempts=1, elapsed_ms=4)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", PARITY)
async def test_graph_matches_legacy_trace(case):
    port = scripted()
    if case in ("empty", "unavailable"):
        port.scan.return_value = "empty" if case == "empty" else "failed"
    if case == "reject":
        port.review.return_value = "rejected"
    out = await build(port, memory(), clock=lambda: 1).ainvoke(initial(START), CONFIG)
    steps = tuple(s.split("/")[0] for s in out["trace"])
    assert (*steps, out["frame"]["state"]) == PARITY[case]


@pytest.mark.asyncio
async def test_worker_change_before_review(harness):
    saver = memory()
    first = job(worker(harness), saver, "patch")
    prior = (await first.begin())["frame"]
    new = worker(harness)
    after = (await job(new, saver).resume())["frame"]
    assert after["state"] == "awaiting_approval"
    assert all(prior[k] == after[k] for k in ("base", "digest", "attempt"))
    new.patch.assert_not_awaited()


@pytest.mark.asyncio
async def test_reconcile_ambiguous_push_after_worker_loss():
    h = Harness()
    receipts, writes = {}, []

    async def provider(step, reviewed, request):
        key = (reviewed.scope.run_id, reviewed.attempt, reviewed.scope.base_sha,
               reviewed.digest, request.branch, step)
        if key not in receipts:
            writes.append(step)
            receipts[key] = step + "-receipt"
            if step == "push":
                raise TimeoutError
        return receipts[key]

    h.port.ensure_effect.side_effect = provider
    with pytest.raises(TimeoutError):
        await h.submit()
    h.gate = Delivery(h.gate.admission, h.port, h.gate.decrypt)
    assert await h.submit() == {"push": "push-receipt", "pr": "pr-receipt"}
    assert writes == ["push", "pr"]
    assert h.effects == ["push", "push", "pr"]


def test_rollback_reader_preserves_original_and_quarantines_skew(legacy, validate_run):
    original = deepcopy(legacy)
    snapshot, = read_history([(SCOPE, legacy)], validate_run)
    stored = project(snapshot, "storage")
    future = dict(stored, schema_version="2.0.0")
    old, bad, new = read_history([(SCOPE, legacy), (SCOPE, future), (SCOPE, stored)], validate_run)
    assert isinstance(bad, Quarantined)
    assert old == new == snapshot and legacy == original
    assert "verified" not in stored
    assert "unreadable_history" in blockers(REV, MANIFEST, (LABEL,), ("push",), 1)


@pytest.mark.parametrize("key", sorted(REQUIRED))
def test_each_gate_has_to_be_present(key):
    manifest = tuple(row for row in MANIFEST if row.name != key)
    assert blockers(REV, manifest, (LABEL,), ("push",), 0) == [key]


@pytest.mark.parametrize("changes", [{"result": "failed"}, {"result": "skipped"}, {"result": "untested"},
                                     {"environment": "fixture"}, {"revision": "c" * 40}])
def test_invalid_evidence(changes):
    bad = MANIFEST[0].model_copy(update=changes)
    assert blockers(REV, (bad, *MANIFEST[1:]), (LABEL,), ("push",), 0) == [bad.name]


def test_no_false_verification_even_with_high_average():
    labels = tuple(LABEL.model_copy(update={"finding": str(i)}) for i in range(100))
    false = LABEL.model_copy(update={"expected_fixed": False})
    assert blockers(REV, MANIFEST, (*labels, false), ("push",), 0) == ["false_verification"]


def test_release_drill_rejects_duplicate_effects_and_regressions():
    assert not blockers(REV, MANIFEST, (LABEL,), ("push", "pr"), 0)
    regression = LABEL.model_copy(update={"regression": True})
    assert blockers(REV, MANIFEST, (regression,), ("push", "push"), 0) == [
        "delivery_reconciliation", "regression"]


def test_mixed_labels_and_missing_denominators():
    assert metrics(())["precision"] is metrics(())["recall"] is metrics(())["verified_share"] is None
    rows = tuple(LABEL.model_copy(update={"finding": str(n), "expected_finding": n < 2,
                                           "detected": n % 2 == 0, "verified": n == 0})
                 for n in range(4))
    assert metrics(rows) == dict(tp=1, tn=1, fp=1, fn=1, precision=0.5, recall=0.5,
                                 verified_share=0.5, regressions=0, attempts=4, elapsed_ms=16)
