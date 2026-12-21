"""Optional Y07 integration. Only opaque references cross graph boundaries."""
from hashlib import sha256
from typing import Protocol

from .contracts import Coverage, Id, Record
from .delivery import Proof
from .evidence import Digest
from .review_gate import Gate
from .state import Frame


class Baseline(Record):
    binding: Digest
    base: str
    finding_ids: tuple[Id, ...]
    coverage: tuple[Coverage, ...]

    def sast(self, f: Frame) -> Coverage:
        rows = [c for c in self.coverage if c.domain == "sast"]
        if (self.binding != f.binding or self.base != f.base or len(rows) != 1
                or len(set(self.finding_ids)) != len(self.finding_ids)):
            raise ValueError("ambiguous baseline")
        row = rows[0]
        if (row.status != "completed" or not row.ruleset_id or not row.expected_count
                or row.expected_count != row.inspected_count):
            raise ValueError("incomplete baseline")
        return row


class Repository(Protocol):
    async def inventory(self, frame: Frame) -> Digest: ...
    async def scan(self, frame: Frame) -> Baseline: ...
    async def baseline(self, frame: Frame) -> Baseline: ...
    async def prepare(self, frame: Frame) -> tuple[Gate, ...]: ...
    async def frozen(self, frame: Frame) -> tuple[Gate, ...]: ...


class RepositoryPort:
    """Delegate workspace, credentials, claims, patching and tests to the existing port."""
    def __init__(self, pipeline, repository: Repository):
        self.pipeline = pipeline
        self.repository = repository

    def __getattr__(self, name):
        return getattr(self.pipeline, name)

    async def analyze(self, f: Frame):
        if await self.repository.inventory(f) != f.binding:
            raise ValueError("foreign inventory")

    async def scan_repository(self, f: Frame):
        result = await self.repository.scan(f)
        result.sast(f)
        return ("findings" if result.finding_ids else "empty"), sha256(result.model_dump_json().encode()).hexdigest()

    async def _baseline(self, f):
        baseline = await self.repository.baseline(f)
        if sha256(baseline.model_dump_json().encode()).hexdigest() != f.baseline_pin:
            raise ValueError("baseline changed")
        return baseline

    async def findings(self, f: Frame):
        baseline = await self._baseline(f)
        baseline.sast(f)
        return frozenset(baseline.finding_ids)

    async def _gates(self, f, prepare):
        baseline = await self._baseline(f)
        coverage = baseline.sast(f)
        if not await self.guard(f):
            raise PermissionError("inactive claim")
        gates = await (self.repository.prepare(f) if prepare else self.repository.frozen(f))
        ids = {g.plan.finding_id for g in gates}
        if (not ids or len(gates) != len(ids) or ids != set(baseline.finding_ids)
                or not all(g.permits(f, self.run_id, coverage) for g in gates)):
            return None, coverage
        return {g.plan.finding_id: g for g in gates}, coverage

    @staticmethod
    def pin(gates, coverage):
        rows = [coverage.model_dump_json(), *(gates[k].model_dump_json() for k in sorted(gates))]
        return sha256("\n".join(rows).encode()).hexdigest()

    async def independent_review(self, f: Frame):
        gates, coverage = await self._gates(f, True)
        if not gates:
            return "rejected", None
        if any(g.model.verdict == "changes_requested" for g in gates.values()):
            return "changes_requested", None
        return "approved", self.pin(gates, coverage)

    async def test(self, f: Frame) -> tuple[Proof, ...]:
        gates, coverage = await self._gates(f, False)
        if (not gates or f.review_pin != self.pin(gates, coverage)
                or any(g.model.verdict != "approved" for g in gates.values())
                or not await self.guard(f)):
            return ()
        proofs = await self.pipeline.test(f)
        if (len(proofs) != len(gates) or {p.plan.finding_id for p in proofs} != set(gates)
                or not all(gates[p.plan.finding_id].matches(p, coverage) for p in proofs)):
            return ()
        return proofs
