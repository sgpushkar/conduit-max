"""Strict display-only snapshots. Never deserialize them as approval or graph state."""
import json
from collections.abc import Callable, Iterable
from typing import Literal

from pydantic import Field, model_validator

from .contracts import Agent, Candidate, CheckStatus, Message, Record, UTC
from .evidence import ArtifactRef, Digest, Scope


State = Literal["queued", "cloning", "analyzing_repo", "scanning_app", "inspecting_infra",
                "analyzing_infra", "patching", "reviewing", "testing", "awaiting_approval",
                "completed", "failed", "rejected", "cancelled"]


class EvidenceView(Record):
    id: Digest
    source_agent: Agent
    captured_at: UTC | None = None
    excerpt_redacted: Literal["[WITHHELD]"] = "[WITHHELD]"


class FindingView(Record):
    id: Digest
    severity: Literal["critical", "high", "medium", "low", "info"] | None = None
    line: int | None = Field(None, ge=0)
    evidence_ids: tuple[Digest, ...]


class CheckView(Record):
    id: Digest
    status: CheckStatus
    reason: Literal["legacy_unavailable", "legacy_result", "details_withheld"] | None = None
    evidence_ids: tuple[Digest, ...]


class Snapshot(Message):
    """An internal, minimized read model. No owner credentials, raw text or verdict."""

    scope_id: Digest
    revision: int = Field(ge=0)
    origin: Literal["legacy", "candidate"]
    state: State
    findings: tuple[FindingView, ...]
    checks: tuple[CheckView, ...]
    evidence: tuple[EvidenceView, ...]
    artifact: ArtifactRef | None = None

    @model_validator(mode="after")
    def validate_links(self):
        for group in (self.evidence, self.checks, self.findings):
            if len({item.id for item in group}) != len(group):
                raise ValueError("duplicate projection ID")
        used = {key for item in (*self.findings, *self.checks) for key in item.evidence_ids}
        if used != {item.id for item in self.evidence}:
            raise ValueError("unresolved evidence")
        if self.origin == "legacy" and self.artifact is not None:
            raise ValueError("legacy artifact requires revalidation")
        return self


def _identity(scope: Scope) -> dict:
    return {"schema_version": "1.0.0", "run_id": scope.run_id,
            "scope_id": scope.opaque_id("snapshot", scope.run_id)}


def project_candidate(scope: Scope, candidate: Candidate, revision: int,
                      artifact: ArtifactRef | None = None) -> Snapshot:
    """Accept only a candidate retrieved for an authenticated owner and run."""
    if candidate.run_id != scope.run_id:
        raise ValueError("foreign candidate")
    seen = {}
    checks = []
    for check in candidate.checks:
        refs = []
        for ref in check.evidence_refs:
            key = scope.opaque_id("evidence", ref.id)
            if seen.setdefault(key, ref) != ref:
                raise ValueError("conflicting evidence")
            refs.append(key)
        checks.append(CheckView(id=scope.opaque_id("check", check.id), status=check.status,
                                reason=None if check.status == "passed" else "details_withheld",
                                evidence_ids=tuple(refs)))
    evidence = tuple(EvidenceView(id=key, source_agent=ref.source_agent, captured_at=ref.captured_at)
                     for key, ref in seen.items())
    finding = FindingView(id=scope.opaque_id("finding", candidate.finding_id),
                          evidence_ids=tuple(seen))
    return Snapshot(**_identity(scope), revision=revision, origin="candidate", state="testing",
                    findings=(finding,), checks=tuple(checks), evidence=evidence, artifact=artifact)


def _legacy(scope: Scope, raw: dict, validate_run: Callable) -> Snapshot:
    # Validate explicit identifiers before Run's defaults can generate missing values.
    if raw["id"] != scope.run_id or raw["user_id"] != scope.owner_id or "state" not in raw:
        raise ValueError("legacy row mismatch")
    run = validate_run(raw)
    findings, evidence, checks = [], [], []
    for finding in run.scan.findings if run.scan else ():
        refs = ()
        if finding.evidence:
            key = scope.opaque_id("legacy_evidence", finding.id)
            evidence.append(EvidenceView(id=key, source_agent="scanner"))
            refs = (key,)
        findings.append(FindingView(id=scope.opaque_id("finding", finding.id),
                                    severity=finding.severity, line=finding.line, evidence_ids=refs))
    for index, result in enumerate(run.tests.checks if run.tests else ()):
        missing = result.status == "unavailable"
        checks.append(CheckView(id=scope.opaque_id("legacy_check", str(index)),
                                status="not_performed" if missing else result.status,
                                reason="legacy_unavailable" if missing else "legacy_result",
                                evidence_ids=()))
    state = run.state.value
    return Snapshot(**_identity(scope), revision=0, origin="legacy",
                    state="scanning_app" if state == "scanning" else state,
                    findings=tuple(findings), checks=tuple(checks), evidence=tuple(evidence))


class Quarantined(Record):
    """Safe diagnostic. Keep the original row in restricted storage for investigation."""

    scope_id: Digest
    reason: Literal["invalid_snapshot"] = "invalid_snapshot"


def read_history(rows: Iterable[tuple[Scope, dict]], validate_run: Callable):
    """Yield each authorized row independently. A versioned row never falls back to legacy."""
    for scope, raw in rows:
        try:
            if "schema_version" in raw:
                snapshot = Snapshot.model_validate_json(json.dumps(raw, allow_nan=False))
                if snapshot.run_id != scope.run_id or snapshot.scope_id != _identity(scope)["scope_id"]:
                    raise ValueError("row mismatch")
            else:
                snapshot = _legacy(scope, raw, validate_run)
        except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
            yield Quarantined(scope_id=_identity(scope)["scope_id"])
        else:
            yield snapshot


def project(snapshot: Snapshot, destination: Literal["storage", "sse", "log", "prompt"]) -> dict:
    """Serialize through closed field lists. Never pass arbitrary nested payloads through."""
    if destination == "storage":
        return snapshot.model_dump(mode="json", exclude_none=True)
    if destination == "sse":
        return snapshot.model_dump(mode="json", exclude={"scope_id", "artifact"}, exclude_none=True)
    if destination == "log":
        return {"scope_id": snapshot.scope_id, "revision": snapshot.revision, "state": snapshot.state}
    if destination == "prompt":
        return snapshot.model_dump(mode="json", include={"findings", "checks"}, exclude_none=True)
    raise ValueError("unknown destination")
