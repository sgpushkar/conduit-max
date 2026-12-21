"""Independent, offline, injectable Y07 graph and rescan adapter ports.

Exposes typed repository inventory, recorded scan-result processing, and
rescan comparison interfaces aligned with Contract 1.0.0 local projections.
Preserves legacy file/line projections for orchestr/app/models/schemas.py
without importing production code or executing external tools.
"""
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Protocol

from pydantic import AwareDatetime, PositiveInt

from . import normalize, rescan
from .coverage import Check
from .inventory import Package, RepoContext, Result as ContextResult, summarize
from .snapshot import Budget, Coverage, Error, Id, Inventory, Model, Request, Scope, Snapshot, inventory as run_snapshot_inventory


class CancellationState(Model):
    requested: bool = False
    revision: int = 0
    requested_at: AwareDatetime | None = None
    reason: str | None = None


class ExecutionMeta(Model):
    attempt: PositiveInt = 1
    started_at: AwareDatetime
    ended_at: AwareDatetime
    duration_ms: int = 0
    agent_version: str = "y07-adapter-1.0.0"
    artifact_digest: str | None = None


class EvidenceRefProjection(Model):
    """Contract 1.0.0 EvidenceRef projection with masked excerpts only."""

    id: Id
    source_agent: Literal["repo_analyzer", "scanner", "tester"] = "scanner"
    source_type: str
    ref_id: str
    captured_at: AwareDatetime
    excerpt_redacted: Literal["[masked]"] = "[masked]"
    limitations: tuple[str, ...] = ()
    target_id: Id | None = None
    base_sha: Id | None = None
    artifact_digest: str | None = None


class LegacyFindingProjection(Model):
    """Compatible with orchestr/app/models/schemas.py::Finding."""

    id: Id
    rule: Id
    severity: Literal["critical", "high", "medium", "low", "info"]
    file: str
    line: int = 0
    message: str
    evidence: Literal["[masked]"] = "[masked]"


class LegacyScanResultProjection(Model):
    """Compatible with orchestr/app/models/schemas.py::ScanResult.

    Never downcasts incomplete or cancelled results to 'ok'.
    """

    status: Literal["ok", "unavailable", "failed"]
    tool: str = "semgrep"
    findings: tuple[LegacyFindingProjection, ...] = ()
    note: str = ""


class InventoryEnvelope(Model):
    """Contract 1.0.0 AgentOutput projection for repo_analyzer."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: Id
    request_id: Id
    agent_id: Literal["repo_analyzer"] = "repo_analyzer"
    status: Literal["completed", "incomplete", "unavailable", "failed", "skipped", "cancelled"]
    target_id: Id | None = None
    repo_context: RepoContext | None = None
    packages: tuple[Package, ...] = ()
    inventory: Inventory | None = None
    context_result: ContextResult | None = None
    coverage: tuple[Coverage, ...] = ()
    warnings: tuple[Error, ...] = ()
    errors: tuple[Error, ...] = ()
    execution: ExecutionMeta


class ScanEnvelope(Model):
    """Contract 1.0.0 AgentOutput projection for scanner."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: Id
    request_id: Id
    repo_id: Id
    base_sha: Id
    agent_id: Literal["scanner"] = "scanner"
    status: Literal["completed", "incomplete", "unavailable", "failed", "skipped", "cancelled"]
    findings: tuple[normalize.Finding, ...] = ()
    legacy_findings: tuple[LegacyFindingProjection, ...] = ()
    evidence_refs: tuple[EvidenceRefProjection, ...] = ()
    coverage: tuple[Check, ...] = ()
    warnings: tuple[Error, ...] = ()
    errors: tuple[Error, ...] = ()
    total_count: int = 0
    returned_count: int = 0
    omitted_count: int = 0
    truncated: bool = False
    no_findings_in_scope: bool = False
    ruleset_id: str | None = None
    advisory_revision: str | None = None
    aggregate_result: normalize.Result | None = None
    execution: ExecutionMeta


class InventoryPort(Protocol):
    def __call__(
        self,
        request: Request,
        snapshot: Snapshot,
        ref: str,
        declarations: str = "{}",
        *,
        now: Callable[[], datetime] | None = None,
        cancelled: Callable[[], bool] | None = None,
        attempt: int = 1,
        target_id: str | None = None,
    ) -> InventoryEnvelope: ...


class ScanPort(Protocol):
    def __call__(
        self,
        request: Request,
        inventory_result: Inventory,
        context: ContextResult,
        outputs: Iterable[object],
        *,
        max_findings: int,
        now: datetime,
        attempt: int = 1,
        artifact_digest: str | None = None,
        ruleset_id: str | None = None,
        advisory_revision: str | None = None,
    ) -> ScanEnvelope: ...


class RescanPort(Protocol):
    def __call__(
        self,
        baseline: rescan.ScanSnapshot | None,
        candidate: rescan.ScanSnapshot | None,
        policy: rescan.RescanPolicy,
        *,
        now: datetime,
    ) -> rescan.RescanResult: ...


def to_legacy_finding(finding: normalize.Finding) -> LegacyFindingProjection:
    """Project a Y06 normalized finding into legacy schemas.Finding fields."""
    return LegacyFindingProjection(
        id=finding.id,
        rule=finding.rule,
        severity=finding.severity or "info",
        file=finding.file,
        line=finding.line if finding.line is not None else 0,
        message=finding.message,
        evidence="[masked]",
    )


def to_legacy_scan_result(envelope: ScanEnvelope) -> LegacyScanResultProjection:
    """Project ScanEnvelope into legacy schemas.ScanResult without masking failures."""
    if envelope.status == "completed":
        legacy_status: Literal["ok", "unavailable", "failed"] = "ok"
    elif envelope.status == "unavailable":
        legacy_status = "unavailable"
    else:
        legacy_status = "failed"
    note_parts = [e.code for e in envelope.errors] or [w.code for w in envelope.warnings]
    note = f"{envelope.status}: {', '.join(note_parts)}" if note_parts else envelope.status
    return LegacyScanResultProjection(
        status=legacy_status,
        tool="semgrep",
        findings=envelope.legacy_findings,
        note=note,
    )


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def run_inventory(
    request: Request,
    snapshot: Snapshot,
    ref: str,
    declarations: str = "{}",
    *,
    now: Callable[[], datetime] | None = None,
    cancelled: Callable[[], bool] | None = None,
    attempt: int = 1,
    target_id: str | None = None,
) -> InventoryEnvelope:
    """Execute offline Y01 snapshot inventory and Y02 repository context summary."""
    clock = now or _utcnow
    started = clock()
    inv = run_snapshot_inventory(request, snapshot, now=clock, cancelled=cancelled or (lambda: False))
    ctx = summarize(request, inv, ref, declarations, now=clock())
    ended = clock()
    return InventoryEnvelope(
        run_id=request.scope.run_id,
        request_id=request.scope.request_id,
        status=ctx.status,
        target_id=target_id,
        repo_context=ctx.repo_context,
        packages=ctx.packages,
        inventory=inv,
        context_result=ctx,
        coverage=ctx.coverage,
        warnings=ctx.warnings,
        errors=ctx.errors,
        execution=ExecutionMeta(
            attempt=attempt,
            started_at=started,
            ended_at=ended,
            duration_ms=max(0, int((ended - started).total_seconds() * 1000)),
        ),
    )


def process_scan_results(
    request: Request,
    inventory_result: Inventory,
    context: ContextResult,
    outputs: Iterable[object],
    *,
    max_findings: int,
    now: datetime,
    attempt: int = 1,
    artifact_digest: str | None = None,
    ruleset_id: str | None = None,
    advisory_revision: str | None = None,
) -> ScanEnvelope:
    """Process recorded offline Y03-Y05 outputs through Y06 aggregation."""
    agg = normalize.aggregate(request, inventory_result, context, outputs, max_findings=max_findings, now=now)
    legacy = tuple(to_legacy_finding(f) for f in agg.findings)
    refs: list[EvidenceRefProjection] = []
    for f in agg.findings:
        for idx, sup in enumerate(f.evidence_refs, start=1):
            refs.append(
                EvidenceRefProjection(
                    id=f"{f.id}-ref-{idx}",
                    source_agent="scanner",
                    source_type=sup.tool,
                    ref_id=sup.reference,
                    captured_at=now,
                    excerpt_redacted="[masked]",
                    limitations=tuple(f.conflicts),
                    base_sha=request.scope.base_sha,
                    artifact_digest=artifact_digest,
                )
            )
    inferred_ruleset = ruleset_id or next((c.ruleset_id for c in agg.coverage if c.ruleset_id), None)
    inferred_adv = advisory_revision or next(
        (sup.revision for f in agg.findings for sup in f.evidence_refs if sup.tool == "advisories" and sup.revision),
        None,
    )
    return ScanEnvelope(
        run_id=agg.run_id,
        request_id=agg.request_id,
        repo_id=request.scope.repo_id,
        base_sha=agg.base_sha,
        status=agg.status,
        findings=agg.findings,
        legacy_findings=legacy,
        evidence_refs=tuple(refs),
        coverage=agg.coverage,
        warnings=agg.warnings,
        errors=agg.errors,
        total_count=agg.total_count,
        returned_count=agg.returned_count,
        omitted_count=agg.omitted_count,
        truncated=agg.truncated,
        no_findings_in_scope=agg.no_findings_in_scope,
        ruleset_id=inferred_ruleset,
        advisory_revision=inferred_adv,
        aggregate_result=agg,
        execution=ExecutionMeta(
            attempt=attempt,
            started_at=now,
            ended_at=now,
            duration_ms=0,
            artifact_digest=artifact_digest,
        ),
    )


@dataclass(frozen=True)
class RepositoryAnalysisPorts:
    """Independently injectable adapter bundle for Pushkar's orchestration."""

    inventory_fn: InventoryPort | None = run_inventory
    scan_fn: ScanPort | None = process_scan_results
    rescan_fn: RescanPort | None = rescan.compare_scans

    def invoke_inventory(
        self,
        request: Request,
        snapshot: Snapshot,
        ref: str,
        declarations: str = "{}",
        *,
        now: Callable[[], datetime] | None = None,
        cancelled: Callable[[], bool] | None = None,
        attempt: int = 1,
        target_id: str | None = None,
    ) -> InventoryEnvelope:
        clock = now or _utcnow
        ts = clock()
        if self.inventory_fn is None:
            return InventoryEnvelope(
                run_id=request.scope.run_id,
                request_id=request.scope.request_id,
                status="unavailable",
                target_id=target_id,
                coverage=(Coverage(tool="repo_context", status="failed", expected_count=0, inspected_count=0, reason="missing_adapter"),),
                errors=(Error(code="missing_adapter", request_id=request.scope.request_id, message_redacted="Missing required inventory adapter."),),
                execution=ExecutionMeta(attempt=attempt, started_at=ts, ended_at=ts),
            )
        return self.inventory_fn(
            request, snapshot, ref, declarations,
            now=clock, cancelled=cancelled, attempt=attempt, target_id=target_id,
        )

    def invoke_scan(
        self,
        request: Request,
        inventory_result: Inventory,
        context: ContextResult,
        outputs: Iterable[object],
        *,
        max_findings: int,
        now: datetime,
        attempt: int = 1,
        artifact_digest: str | None = None,
        ruleset_id: str | None = None,
        advisory_revision: str | None = None,
    ) -> ScanEnvelope:
        if self.scan_fn is None:
            return ScanEnvelope(
                run_id=request.scope.run_id,
                request_id=request.scope.request_id,
                repo_id=request.scope.repo_id,
                base_sha=request.scope.base_sha,
                status="unavailable",
                coverage=(Check(tool="aggregate", status="unavailable", reason="missing_adapter"),),
                errors=(Error(agent_id="scanner", code="missing_adapter", request_id=request.scope.request_id, message_redacted="Missing required scan adapter."),),
                execution=ExecutionMeta(attempt=attempt, started_at=now, ended_at=now, artifact_digest=artifact_digest),
            )
        return self.scan_fn(
            request, inventory_result, context, outputs,
            max_findings=max_findings, now=now, attempt=attempt,
            artifact_digest=artifact_digest, ruleset_id=ruleset_id,
            advisory_revision=advisory_revision,
        )

    def invoke_rescan(
        self,
        baseline: rescan.ScanSnapshot | None,
        candidate: rescan.ScanSnapshot | None,
        policy: rescan.RescanPolicy,
        *,
        now: datetime,
    ) -> rescan.RescanResult:
        if self.rescan_fn is None:
            return rescan.missing_adapter_result(baseline, candidate, policy)
        return self.rescan_fn(baseline, candidate, policy, now=now)
