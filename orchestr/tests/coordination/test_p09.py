from unittest.mock import AsyncMock

import pytest

from coordination.builder import build, initial
from coordination.checkpoints import memory
from coordination.contracts import Coverage
from coordination.repository_port import Baseline, RepositoryPort
from coordination.review_gate import Gate, REQUIRED
from test_p07 import START, CONFIG, evidence, scripted


def fixture():
    pipeline = scripted()
    repo = AsyncMock()
    p = evidence(START.model_copy(update={"digest": pipeline.patch.return_value.digest, "attempt": 1}))
    optional = Coverage(domain="dependencies", tool="optional", status="skipped", reason="unavailable")
    baseline = Baseline(binding=START.binding, base=START.base, finding_ids=("f1",),
                        coverage=(p.results.rescan, optional))
    repo.inventory.return_value = START.binding
    repo.scan.return_value = repo.baseline.return_value = baseline
    check = p.candidate.checks[0]
    checks = tuple(check.model_copy(update={"id": key, "evidence_refs": (
        check.evidence_refs[0].model_copy(update={"id": key}),)}) for key in REQUIRED)
    gate = Gate(plan=p.plan, model=p.candidate.review, attempt=1, checks=checks)
    repo.prepare.return_value = repo.frozen.return_value = (gate,)
    return RepositoryPort(pipeline, repo), repo, gate, p


async def run(port):
    graph = build(port, memory(), clock=lambda: 1)
    return await graph.ainvoke(initial(START), CONFIG)


@pytest.mark.asyncio
async def test_analysis_then_scan_and_optional_gaps():
    port, repo, gate, p = fixture()
    optional = gate.checks[0].model_copy(update={"required": False, "id": "lint", "status": "skipped",
                                               "reason": "no configuration", "evidence_refs": ()})
    repo.prepare.return_value = repo.frozen.return_value = (gate.model_copy(
        update={"checks": (*gate.checks, optional)}),)
    out = await run(port)
    assert out["trace"] == ["clone/0", "analyze/0", "scan/0", "patch/1", "review/1", "test/1"]
    assert out["frame"]["state"] == "awaiting_approval"
    assert [c[0] for c in repo.method_calls][:2] == ["inventory", "scan"]
    port.pipeline.review.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [*REQUIRED, "missing", "duplicate", "wrong_attempt", "foreign",
                                  "wrong_rules", "missing_finding", "untrusted", "rejected"])
async def test_approval_cannot_override_gate(case):
    port, repo, gate, p = fixture()
    checks = list(gate.checks)
    if case in REQUIRED:
        idx = REQUIRED.index(case)
        checks[idx] = checks[idx].model_copy(update={"status": "failed", "reason": "blocked"})
    if case == "duplicate":
        checks.append(checks[0])
    if case == "missing":
        checks.pop()
    if case == "untrusted":
        ref = checks[0].evidence_refs[0].model_copy(update={"source_agent": "coder"})
        checks[0] = checks[0].model_copy(update={"evidence_refs": (ref,)})
    if case == "wrong_attempt":
        gate = gate.model_copy(update={"attempt": 2})
    if case == "rejected":
        gate = gate.model_copy(update={"model": gate.model.model_copy(update={"verdict": "rejected"})})
    if case in ("wrong_rules", "foreign"):
        field = "ruleset_id" if case == "wrong_rules" else "run_id"
        gate = gate.model_copy(update={"plan": gate.plan.model_copy(update={field: "other"})})
    if case == "missing_finding":
        repo.baseline.return_value = repo.scan.return_value = repo.scan.return_value.model_copy(
            update={"finding_ids": ("f1", "f2")})
    repo.prepare.return_value = (gate.model_copy(update={"checks": tuple(checks)}),)
    assert (await run(port))["frame"]["state"] == "rejected"
    port.pipeline.test.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["rescan", "tool", "plan", "frozen", "regression", "inventory", "coverage", "baseline"])
async def test_incomplete_evidence_never_clears_candidate(case):
    port, repo, gate, p = fixture()
    if case == "inventory":
        repo.inventory.return_value = "wrong"
    if case == "baseline":
        repo.baseline.return_value = repo.scan.return_value.model_copy(update={"finding_ids": ("other",)})
    if case == "coverage":
        repo.scan.return_value = repo.scan.return_value.model_copy(update={"coverage": ()})
    if case in ("rescan", "tool"):
        scan = None if case == "rescan" else p.results.rescan.model_copy(update={"tool": "other"})
        p = p.model_copy(update={"results": p.results.model_copy(update={"rescan": scan})})
    if case == "plan":
        p = p.model_copy(update={"plan": p.plan.model_copy(update={"candidate_tree": "changed"})})
    if case == "regression":
        p = p.model_copy(update={"results": p.results.model_copy(update={"executions": p.results.executions[:-1]})})
    if case == "frozen":
        repo.frozen.return_value = (gate.model_copy(update={"checks": gate.checks[::-1]}),)
    port.pipeline.test.side_effect = lambda f: (p,)
    assert (await run(port))["frame"]["state"] == "failed"
    if case == "frozen":
        port.pipeline.test.assert_not_awaited()
