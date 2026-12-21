import json
from unittest.mock import AsyncMock

import pytest

from coordination.claims import Journal
from coordination.delivery import ProposalContent, bundle_digest
from coordination.nodes import Patch
from coordination.proposal_gate import HostAdvice
from coordination.report_port import Records, export
from coordination.state import Frame
from test_p05 import PATCH
from test_p07 import evidence
from test_p09 import REQUIRED, Gate
from test_p10 import SCOPE, harness, execute


def advice(rows):
    ref = rows[0].observations[0].evidence_refs[0]
    content = ProposalContent(id="proposal", kind="host_instruction", finding_ids=("host",),
                              evidence_refs=(ref,), component="service", change_redacted="Review access",
                              pre_checks=("Confirm backup",), impact="Maintenance", risk="Interruption",
                              rollback=("Restore backup",), manual_verification=("Check access",))
    return HostAdvice(content=content, administration_preserved=True, control_plane_preserved=True)


async def sample(mixed=False):
    port, broker = harness(findings=mixed)
    broker.next_op = None
    gates = proofs = ()

    async def patch(frame):
        nonlocal gates, proofs
        digest = bundle_digest(PATCH, (advice(list(broker.rows.values())).content,))
        p = evidence(frame.model_copy(update={"digest": digest}))
        check = p.candidate.checks[0]
        checks = tuple(check.model_copy(update={"id": k, "evidence_refs": (
            check.evidence_refs[0].model_copy(update={"id": k}),)}) for k in REQUIRED)
        gates = (Gate(plan=p.plan, attempt=1, model=p.candidate.review, checks=checks),)
        port.repository.prepare.return_value = port.repository.frozen.return_value = gates
        proofs = (p,)
        return Patch(digest=digest)

    port.pipeline.patch.side_effect = patch
    out = await execute(port)
    if mixed:
        assert out["frame"]["state"] == "awaiting_approval"
    else:
        port.pipeline.patch.assert_not_awaited()
        port.pipeline.receipt.assert_not_awaited()
    rows = tuple(broker.rows.values())
    journal = Journal()
    try:
        journal.enqueue(SCOPE)
        journal.claim(SCOPE, "hidden-worker", 10)
        history = tuple(journal.replay(SCOPE))
    finally:
        journal.close()
    return Records(scope=SCOPE, frame=Frame.model_validate(out["frame"]),
                   baseline=port.repository.baseline.return_value, history=history,
                   replies=rows, host_findings={"host": ("ev1",)}, advice=(advice(rows),),
                   gates=gates, proofs=proofs)


async def render(data, patch=b"", **kwargs):
    return await export(SCOPE, AsyncMock(return_value=(data, patch)), AsyncMock(return_value=True), **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("mixed", [True, False])
async def test_inert_report(mixed):
    data = await sample(mixed)
    patch = PATCH if mixed else b""
    raw = await render(data, patch)
    report = json.loads(raw)
    assert report["executive_summary"]["verification"] == ("partial" if mixed else "none")
    assert report["executive_summary"]["verified"] == int(mixed)
    assert report["remediation"]["proposals"][0]["status"] == "proposed"
    infra = report["infrastructure_security"]
    assert infra["findings"][0]["evidence_refs"] == infra["evidence_refs"]
    assert report["remediation"]["proposals"][0]["evidence_refs"] == infra["evidence_refs"]
    assert report["remediation"]["outcomes"][SCOPE.opaque_id("finding", "host")] == "proposed"
    assert [e["seq"] for e in report["execution_history"]] == [1, 2]
    assert all(s not in raw for s in ("hidden-worker", "Linux", "target-a", "run-a", "--- a/file", "delivered"))
    md = await render(data, patch, markdown=True)
    assert json.loads(md.split("\n\n", 1)[1])["executive_summary"] == report["executive_summary"]


@pytest.mark.asyncio
@pytest.mark.parametrize("key,value", [
    ("rollback", ()), ("manual_verification", (" ",)), ("pre_checks", ()),
    ("change_redacted", "password=canary"), ("kind", "repo_patch"), ("finding_ids", ("other",))
])
async def test_invalid_advice(key, value):
    data = await sample()
    a = data.advice[0]
    bad = a.model_copy(update={"content": a.content.model_copy(update={key: value})})
    with pytest.raises(ValueError):
        await render(data.model_copy(update={"advice": (bad,)}))


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["control_plane_preserved", "administration_preserved", "history",
                                  "duplicate", "evidence", "digest", "patch"])
async def test_denials(case):
    data = await sample(True)
    a = data.advice[0]
    changes = {"history": {"history": data.history[1:]}, "duplicate": {"advice": (a, a)},
               "evidence": {"replies": ()}, "digest": {"advice": ()}, "patch": {}}
    update = changes.get(case, {"advice": (a.model_copy(update={case: False}),)})
    with pytest.raises(ValueError):
        await render(data.model_copy(update=update), b"changed" if case == "patch" else PATCH)


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["gates", "proofs"])
async def test_missing_proof_never_verifies(key):
    data = await sample(True)
    result = json.loads(await render(data.model_copy(update={key: ()}), PATCH))
    assert result["executive_summary"]["verified"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["denied", "logout", "wrong_owner"])
async def test_scope(case):
    data = await sample()
    if case == "wrong_owner":
        data = data.model_copy(update={"scope": SCOPE.model_copy(update={"owner_id": "other"})})
    load = AsyncMock(return_value=(data, b""))
    with pytest.raises(PermissionError):
        await export(SCOPE, load, AsyncMock(side_effect=[case != "denied", case != "logout"]))
    assert load.await_count == int(case != "denied")
