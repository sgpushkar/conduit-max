import asyncio
from unittest.mock import AsyncMock

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from coordination.builder import build, initial
from coordination.nodes import Patch
from coordination.state import Frame
from test_p05 import proof


BASE = "a" * 40
START = Frame(binding="b" * 64, base=BASE, budget=3, deadline=100.0)
CONFIG = {"configurable": {"thread_id": START.binding}}


def evidence(f):
    p = proof(f.digest)
    checks = []
    for check in p.candidate.checks:
        refs = tuple(r.model_copy(update={"base_sha": BASE}) for r in check.evidence_refs)
        checks.append(check.model_copy(update={"evidence_refs": refs}))
    return p.model_copy(update={"attempt": f.attempt, "plan": p.plan.model_copy(update={"base_sha": BASE}),
                                "candidate": p.candidate.model_copy(update={"checks": tuple(checks)})})


def scripted():
    port = AsyncMock()
    port.run_id = "run-a"
    port.guard.return_value = True
    port.clone.return_value = BASE
    port.scan.return_value = "findings"
    port.patch.return_value = Patch(digest="c" * 64)
    port.review.return_value = "approved"
    port.findings.return_value = frozenset({"f1"})
    port.test.side_effect = lambda f: (evidence(f),)
    port.restore.return_value = True
    port.receipt.return_value = None
    return port


@pytest.mark.asyncio
@pytest.mark.parametrize("case,state,legacy", [
    ("empty", "completed", "clone scan"),
    ("wrong_base", "failed", "clone"),
    ("failed", "failed", "clone scan"),
    ("rejected", "rejected", "clone scan patch review"),
    ("changes", "awaiting_approval", "clone scan patch review restore patch review test"),
    ("invalid", "awaiting_approval", "clone scan patch restore patch review test"),
    ("restore_failed", "failed", "clone scan patch restore"),
    ("no_progress", "failed", "clone scan patch restore patch"),
    ("budget", "failed", "clone scan patch review"),
    ("missing_proof", "failed", "clone scan patch review test"),
    ("happy", "awaiting_approval", "clone scan patch review test"),
])
async def test_corrected_pipeline_traces(case, state, legacy):
    port = scripted()
    if case in ("empty", "failed"):
        port.scan.return_value = case
    if case == "wrong_base":
        port.clone.return_value = "wrong"
    if case == "rejected":
        port.review.return_value = case
    if case in ("changes", "budget"):
        port.review.side_effect = ["changes_requested", "approved"]
    if case in ("invalid", "restore_failed", "no_progress"):
        port.patch.side_effect = [None, None if case == "no_progress" else port.patch.return_value]
        port.restore.return_value = case != "restore_failed"
    if case == "missing_proof":
        port.test.side_effect = lambda f: ()
    frame = START.model_copy(update={"budget": 1}) if case == "budget" else START
    graph = build(port, InMemorySaver(), clock=lambda: 1)
    out = await graph.ainvoke(initial(frame), CONFIG)
    assert out["frame"]["state"] == state
    assert [step.split("/")[0] for step in out["trace"]] == legacy.split()
    assert (await graph.aget_state(CONFIG)).next == (("approval",) if state == "awaiting_approval" else ())
    port.receipt.assert_not_awaited()


@pytest.mark.asyncio
async def test_resume_is_not_approval():
    port = scripted()
    graph = build(port, InMemorySaver(), clock=lambda: 1)
    await graph.ainvoke(initial(START), CONFIG)
    await graph.ainvoke(None, CONFIG)
    assert (await graph.aget_state(CONFIG)).next == ("approval",)
    port.receipt.return_value = "rejected"
    out = await graph.ainvoke(None, CONFIG)
    assert out["frame"]["state"] == "rejected"
    port.test.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["before", "after", "timeout", "expired"])
async def test_guards(case):
    port = scripted()
    if case in ("before", "after"):
        port.guard.side_effect = [False] if case == "before" else [True, False]
    if case == "timeout":
        async def slow(f):
            await asyncio.sleep(2)
        port.clone.side_effect = slow
    graph = build(port, InMemorySaver(), clock=lambda: 100 if case == "expired" else 99.98)
    out = await graph.ainvoke(initial(START), CONFIG)
    assert out["frame"]["state"] == ("failed" if case in ("timeout", "expired") else "cancelled")
    port.scan.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["suite", "residual", "integrity"])
async def test_decisions_use_real_evidence_gate(case):
    port = scripted()

    def run(f):
        p = evidence(f)
        if f.attempt > 1:
            return (p,)
        idx = {"suite": 2, "residual": 1, "integrity": 0}[case]
        checks = list(p.candidate.checks)
        checks[idx] = checks[idx].model_copy(update={"status": "failed"})
        executions = list(p.results.executions)
        if case != "residual":
            executions[idx] = executions[idx].model_copy(update={"exit_code": 1})
        results = p.results.model_copy(update={"executions": tuple(executions),
                                              "remaining_findings": ("f1",) if idx == 1 else ()})
        return (p.model_copy(update={"candidate": p.candidate.model_copy(update={"checks": tuple(checks)}),
                                     "results": results}),)

    port.test.side_effect = run
    graph = build(port, InMemorySaver(), clock=lambda: 1)
    out = await graph.ainvoke(initial(START), CONFIG)
    assert out["frame"]["state"] == ("failed" if case == "integrity" else "awaiting_approval")
    assert port.restore.await_count == int(case == "suite")
    assert port.patch.await_count == (1 if case == "integrity" else 2)
