from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from coordination.builder import build, initial
from coordination.checkpoints import memory
from coordination.contracts import Inspection
from coordination.demo import FIXTURES
from coordination.evidence import Scope
from coordination.target_port import TargetPort, Selection, Reply
from test_p07 import START, CONFIG
from test_p09 import fixture


def contract(name):
    return Inspection.model_validate_json((FIXTURES / f"{name}.json").read_bytes())


C2 = contract("C2")
SCOPE = Scope(owner_id="42", run_id=C2.run_id)
SELECTED = Selection(scope=SCOPE, target_id=C2.target_id, mode=C2.mode, binding=START.binding,
                     operations=("os_info", "services_list"), revision=1)


class Recording:
    def __init__(self):
        self.rows = {}
        self.calls = []
        self.allowed = True
        self.next_op = "services_list"
        self.fault = None
        self.now = 1

    async def authorized(self, selection, op):
        return self.allowed

    async def once(self, request):
        assert request.id not in self.calls
        self.calls.append(request.id)
        if self.fault == "disconnect" and len(self.calls) == 2:
            raise OSError
        if self.fault == "revoked":
            self.allowed = False
        if self.fault == "expired":
            self.now += 16
        if self.fault == "timeout":
            import asyncio
            raise asyncio.TimeoutError
        if self.fault == "empty":
            return Reply(request=request, observations=())
        obs = C2.observations[0]
        i = str(len(self.calls))
        ref = obs.evidence_refs[0].model_copy(update={
            "id": "same" if self.fault == "collision" else "ev" + i,
            "ref_id": "wrong" if self.fault == "foreign" else request.id,
            "captured_at": datetime.fromtimestamp(1, timezone.utc)})
        obs = obs.model_copy(update={"id": "obs" + i, "evidence_refs": (ref,)})
        if self.fault == "replay":
            request = request.model_copy(update={"id": "0" * 64})
        return Reply(request=request, observations=(obs,))

    async def accept(self, reply):
        if self.fault == "race":
            return False
        self.rows[reply.request.id] = reply
        return True

    async def accepted(self, selection, ids):
        return tuple(self.rows[key] for key in ids)

    async def followup(self, replies):
        return self.next_op if len(replies) == 1 else None


def harness(selection=SELECTED, findings=False):
    repo_port, repo, *_ = fixture()
    if not findings:
        repo.scan.return_value = repo.baseline.return_value = repo.scan.return_value.model_copy(
            update={"finding_ids": ()})
    broker = Recording()
    port = TargetPort(repo_port.pipeline, repo, scope=SCOPE, selected=selection, broker=broker,
                      clock=lambda: broker.now)
    return port, broker


async def execute(port):
    return await build(port, memory(), clock=lambda: 1).ainvoke(initial(START), CONFIG)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["C1", "C2"])
async def test_zero_findings(scenario):
    record = contract(scenario)
    port, broker = harness(SELECTED if record.target_id else None)
    broker.fault = "disconnect"
    out = await execute(port)
    f = out["frame"]
    assert f["state"] == "completed"
    assert len(broker.rows) == len(record.observations)
    assert f["requests"] == list(broker.rows)
    assert f["gap"] == ("disconnected" if record.target_id else None)
    assert len(broker.calls) == (2 if record.target_id else 0)
    assert "Linux" not in repr(out)
    port.pipeline.patch.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("fault,gap", [
    ("revoked", "denied"), ("race", "denied"), ("expired", "timeout"),
    ("timeout", "timeout"), ("foreign", "denied"), ("replay", "denied"),
    ("empty", "no_progress"), ("collision", "denied")
])
async def test_late_and_unusable_results(fault, gap):
    port, broker = harness()
    broker.fault = fault
    f = (await execute(port))["frame"]
    assert f["gap"] == gap
    assert len(broker.calls) == (2 if fault == "collision" else 1)
    assert len(broker.rows) == int(fault == "collision")
    if gap == "denied":
        assert f["state"] == "failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("case,gap,steps", [
    ("duplicate", "duplicate", 2), ("unknown", "denied", 2),
    ("steps", "step_limit", 1), ("loops", "loop_limit", 1),
    ("no_consent", "denied", 1), ("wrong_binding", "denied", 1)
])
async def test_feedback_bounds(case, gap, steps):
    options = {"steps": {"steps": 1}, "loops": {"loops": 0},
               "wrong_binding": {"binding": "0" * 64}}
    port, broker = harness(SELECTED.model_copy(update=options.get(case, {})))
    if case == "no_consent":
        broker.allowed = False
    if case in ("duplicate", "unknown"):
        broker.next_op = "os_info" if case == "duplicate" else "unknown"
    f = (await execute(port))["frame"]
    assert (f["gap"], f["steps"]) == (gap, steps)
    assert len(broker.calls) == int(case not in ("wrong_binding", "no_consent"))


@pytest.mark.asyncio
async def test_mixed_run_keeps_repository_gates():
    port, broker = harness(findings=True)
    out = await execute(port)
    assert out["frame"]["state"] == "awaiting_approval"
    assert out["trace"][3:7] == ["inspect/1", "correlate/1", "inspect/2", "correlate/2"]
    assert list(broker.rows) == out["frame"]["requests"]
    port.repository.prepare.assert_awaited_once()


@pytest.mark.asyncio
async def test_restart_rejects_replaced_observations():
    port, broker = harness()
    saver = memory()
    first = build(port, saver, clock=lambda: 1, pause_after=["inspect"])
    await first.ainvoke(initial(START), CONFIG)
    key = broker.calls[0]
    broker.rows[key] = broker.rows[key].model_copy(update={"observations": ()})
    broker.followup = AsyncMock()
    out = await build(port, saver, clock=lambda: 1).ainvoke(None, CONFIG)
    assert out["frame"]["state"] == "failed"
    broker.followup.assert_not_awaited()
    assert broker.calls == [key]


@pytest.mark.asyncio
async def test_restart_and_revocation_before_followup():
    port, broker = harness()
    saver = memory()
    first = build(port, saver, clock=lambda: 1, pause_after=["inspect"])
    await first.ainvoke(initial(START), CONFIG)
    broker.allowed = False
    broker.followup = AsyncMock()
    second = build(port, saver, clock=lambda: 1)
    out = await second.ainvoke(None, CONFIG)
    assert out["frame"]["gap"] == "denied"
    broker.followup.assert_not_awaited()
    assert len(broker.calls) == 1


@pytest.mark.parametrize("updates", [{"steps": 13}, {"loops": 4}, {"mode": "write"},
                                    {"operations": ("unknown",)}, {"arguments": "text"}])
def test_reject_invalid_selection(updates):
    with pytest.raises(ValidationError):
        Selection.model_validate({**SELECTED.model_dump(), **updates})


def test_foreign_owner():
    with pytest.raises(PermissionError):
        harness(SELECTED.model_copy(update={"scope": Scope(run_id=C2.run_id, owner_id="other")}))
