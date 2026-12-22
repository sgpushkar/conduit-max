"""Ports wrap the existing Pipeline and trusted evidence and delivery services."""
import asyncio
from hashlib import sha256
from typing import Literal, Protocol

from .delivery import Proof
from .evidence import Digest
from .contracts import Record
from .retries import History
from .repository_port import RepositoryPort
from .routing import inspect, correlate
from .target_port import TargetPort
from .state import Frame, Flow
from .verdict import Decision, evaluate


class Patch(Record):
    digest: Digest


class Port(Protocol):
    run_id: str

    async def guard(self, frame: Frame) -> bool:
        """Check binding, claim and policy. False means confirmed cancellation."""
        ...

    async def clone(self, frame: Frame) -> str: ...
    async def scan(self, frame: Frame) -> Literal["empty", "findings", "failed"]: ...
    async def patch(self, frame: Frame) -> Patch | None: ...
    async def restore(self, frame: Frame) -> bool: ...
    async def review(self, frame: Frame) -> Literal["approved", "changes_requested", "rejected"]: ...
    async def test(self, frame: Frame) -> tuple[Proof, ...]: ...
    async def findings(self, frame: Frame) -> frozenset[str]: ...
    async def receipt(self, frame: Frame) -> Literal["completed", "rejected"] | None: ...


def update(f: Frame, **changes) -> Frame:
    return Frame.model_validate({**f.model_dump(), **changes})


def stop(f, state="failed"):
    return update(f, state=state, route="end")


def retry(f: Frame, decision: Decision | None):
    history = History(f.budget - f.attempt + 1)
    result = history.assessed(decision) if decision else history.generation_failed("invalid_patch")
    if result.route == "rejected":
        return stop(f, "rejected")
    if result.route == "awaiting_approval":
        return update(f, state="awaiting_approval", route="approval")
    if result.route not in ("restore", "patch"):
        return stop(f)
    attempt = result.attempts[-1]
    key = sha256(repr((attempt.digest, attempt.outcome, attempt.feedback, attempt.remaining)).encode()).hexdigest()
    if key in f.seen:
        return stop(f)
    return update(f, seen=f.seen + [key], route=result.route,
                  previous=f.digest if result.route == "patch" else f.previous)


def assess(f: Frame, run_id: str, expected: frozenset[str], proofs: tuple[Proof, ...]):
    if not expected or len(proofs) != len(expected) or {p.plan.finding_id for p in proofs} != expected:
        return stop(f)
    decisions = []
    for proof in proofs:
        plan = proof.plan
        if (proof.attempt != f.attempt or plan.run_id != run_id or plan.base_sha != f.base
                or plan.artifact_digest != f.digest or plan.candidate_tree != proofs[0].plan.candidate_tree):
            return stop(f)
        decisions.append(evaluate(plan, proof.candidate, proof.results))
    failed = [d for d in decisions if d.outcome != "verified"]
    if any(not (d.failed_suites or d.remaining_findings) for d in failed):
        return stop(f)
    if failed:
        suites = tuple(k for d in failed for k in d.failed_suites)
        remaining = () if suites else tuple(k for d in failed for k in d.remaining_findings)
        return retry(f, Decision(artifact_digest=f.digest, executions=(), outcome="unresolved",
                                 blockers=tuple(k for d in failed for k in d.blockers),
                                 failed_suites=suites, remaining_findings=remaining))
    return retry(f, decisions[0])


async def step(port: Port, f: Frame) -> Frame:
    selected = port.selected if isinstance(port, TargetPort) else None
    pin = selected.pin if selected else None
    if f.route != "clone" and pin != f.target_pin:
        return stop(f)
    if f.repository_required and not isinstance(port, RepositoryPort):
        return stop(f)
    if f.route == "clone":
        if await port.clone(f) == f.base:
            enabled = isinstance(port, RepositoryPort)
            return update(f, state="cloning", repository_required=enabled, target_pin=pin,
                          route="analyze" if enabled else "scan")
    elif f.route == "analyze" and isinstance(port, RepositoryPort):
        await port.analyze(f)
        return update(f, state="analyzing_repo", route="scan")
    elif f.route == "scan":
        if isinstance(port, RepositoryPort):
            result, pin = await port.scan_repository(f)
            f = update(f, baseline_pin=pin)
        else:
            result = await port.scan(f)
        if selected and result in ("empty", "findings"):
            return update(f, state="scanning_app", route="inspect", pending=selected.operations[0],
                          has_findings=result == "findings")
        if result == "empty":
            return stop(f, "completed")
        if result == "findings":
            return update(f, state="scanning_app", route="patch")
    elif f.route == "inspect" and selected:
        return await inspect(port, f)
    elif f.route == "correlate" and selected:
        return await correlate(port, f)
    elif f.route == "patch" and f.attempt < f.budget:
        f = update(f, state="patching", attempt=f.attempt + 1, digest=None, review_pin=None)
        patch = await port.patch(f)
        if patch is None:
            return retry(f, None)
        return update(f, digest=Patch.model_validate(patch).digest, route="review")
    elif f.route == "restore":
        if await port.restore(f) is True:
            return update(f, digest=f.previous, route="patch")
    elif f.route == "review":
        if isinstance(port, RepositoryPort):
            verdict, pin = await port.independent_review(f)
        else:
            verdict, pin = await port.review(f), None
        f = update(f, state="reviewing", review_pin=pin)
        if verdict == "approved":
            return update(f, route="test")
        if verdict in ("changes_requested", "rejected"):
            return retry(f, Decision(artifact_digest=f.digest, executions=(),
                                     outcome=verdict, blockers=("review",)))
    elif f.route == "test":
        expected = await port.findings(f)
        if not await port.guard(f):
            return stop(f, "cancelled")
        return assess(update(f, state="testing"), port.run_id, expected, await port.test(f))
    elif f.route == "approval":
        if f.state != "awaiting_approval" or not f.digest:
            return stop(f)
        receipt = await port.receipt(f)
        if receipt in ("completed", "rejected"):
            return stop(f, receipt)
        return f
    return stop(f)


def node(name, port, clock):
    async def execute(flow: Flow):
        f = Frame.model_validate(flow["frame"])
        if f.route != name:
            raise ValueError("unexpected node")
        async def guarded():
            if not await port.guard(f):
                return stop(f, "cancelled")
            result = await step(port, f)
            if not await port.guard(f):
                return stop(f, "cancelled")
            return result
        try:
            result = await asyncio.wait_for(guarded(), timeout=f.deadline - clock())
            if clock() >= f.deadline:
                result = stop(f)
        except Exception:
            # Never persist provider exception text in checkpoint error channels.
            result = stop(f)
        index = result.steps if name in ("inspect", "correlate") else result.attempt
        return {"frame": result.model_dump(), "trace": [f"{name}/{index}"]}
    return execute
