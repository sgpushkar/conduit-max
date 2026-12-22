"""Bounded, read-only target branch between repository scan and remediation."""
import asyncio

from .state import Frame
from .target_port import Request, TargetPort


def advance(f, **changes):
    return Frame.model_validate({**f.model_dump(), **changes})


def finish(f, gap=None):
    return advance(f, gap=gap, pending=None, route="patch" if f.has_findings else "end",
                   state="analyzing_infra" if f.has_findings else "completed")


def denied(f):
    return advance(f, route="end", state="failed", pending=None, gap="denied")


async def inspect(port: TargetPort, f: Frame):
    s, op = port.selected, f.pending
    if not s or not op or f.steps >= s.steps:
        return finish(f, "step_limit")
    f = advance(f, steps=f.steps + 1, state="inspecting_infra", pending=None)
    key = s.scope.opaque_id(s.pin, op)
    if key in f.requests:
        return finish(f, "duplicate")
    if not await port.active(f, op):
        return denied(f)
    now = port.clock()
    request = Request(id=key, selection=s, operation=op, issued=now, expires=min(now + 15, f.deadline))
    try:
        reply = await asyncio.wait_for(port.broker.once(request), request.expires - now)
    except asyncio.TimeoutError:
        return finish(f, "timeout")
    except OSError:
        return finish(f, "disconnected")
    if reply.request != request or not await port.active(f, op):
        return denied(f)
    if port.clock() >= request.expires:
        return finish(f, "timeout")
    if not reply.observations:
        return finish(f, "no_progress")
    prior = await port.records(f)
    seen = {obs.id for row in prior for obs in row.observations}
    evidence = {ref.id for row in prior for obs in row.observations for ref in obs.evidence_refs}
    for obs in reply.observations:
        if obs.target_id != s.target_id or obs.id in seen:
            return denied(f)
        seen.add(obs.id)
        for ref in obs.evidence_refs:
            if (ref.id in evidence or ref.ref_id != key or ref.target_id != s.target_id
                    or ref.source_agent != "inspector" or ref.source_type != "command_output"
                    or not now <= ref.captured_at.timestamp() <= port.clock()):
                return denied(f)
            evidence.add(ref.id)
    if (not await port.active(f, op) or port.clock() >= request.expires
            or await port.broker.accept(reply) is not True):
        return denied(f)
    return advance(f, requests=[*f.requests, key], reply_pins=[*f.reply_pins, reply.pin],
                   route="correlate")


async def correlate(port: TargetPort, f: Frame):
    s = port.selected
    f = advance(f, state="analyzing_infra")
    if not f.requests:
        return denied(f)
    operation = next((op for op in s.operations if s.scope.opaque_id(s.pin, op) == f.requests[-1]), None)
    if operation is None or not await port.active(f, operation):
        return denied(f)
    rows = await port.records(f)
    if not rows or not await port.active(f, rows[-1].request.operation):
        return denied(f)
    op = await port.broker.followup(rows)
    if op is None:
        return finish(f)
    if f.steps >= s.steps:
        return finish(f, "step_limit")
    if f.loops >= s.loops:
        return finish(f, "loop_limit")
    f = advance(f, loops=f.loops + 1)
    if op not in s.operations:
        return denied(advance(f, steps=f.steps + 1))
    return advance(f, pending=op, route="inspect")
