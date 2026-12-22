"""Deterministic Y06 aggregation of already-produced, synthetic adapter results."""
import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from pydantic import PositiveInt, ValidationError

from . import dependencies, secrets_adapter, semgrep_adapter
from .coverage import Adapter, Check, combine
from .inventory import Result as Context, _valid_inventory
from .snapshot import Error, Id, Inventory, Model, Request

Severity = Literal["critical", "high", "medium", "low", "info"]
Confidence = Literal["high", "medium", "low"]


class Package(Model):
    ecosystem: str
    name: dependencies.Name
    root: str
    version: dependencies.Version


class Identity(Model):
    category: Literal["code", "dependency", "secret", "configuration"]
    rule: str
    file: str
    line: PositiveInt | None = None
    package: Package | None = None


class Support(Model):
    tool: Literal["semgrep", "advisories", "gitleaks", "configuration"]
    reference: str
    severity: Severity | None = None
    confidence: Confidence | None = None
    revision: str | None = None
    lockfile: str | None = None
    evidence: Literal["[masked]"] = "[masked]"


class Finding(Identity):
    id: Id
    layer: Literal["code"] = "code"
    source_agent: Literal["scanner"] = "scanner"
    status: Literal["observed"] = "observed"
    message: str
    severity: Severity | None
    confidence: Confidence | None
    evidence_refs: tuple[Support, ...]
    conflicts: tuple[str, ...]


class Result(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: Id
    request_id: Id
    base_sha: Id
    status: Literal["completed", "incomplete", "failed", "cancelled"]
    findings: tuple[Finding, ...]
    coverage: tuple[Check, ...]
    warnings: tuple[Error, ...]
    errors: tuple[Error, ...]
    total_count: int
    returned_count: int
    omitted_count: int
    truncated: bool
    no_findings_in_scope: bool


def _canonical(model: Model) -> str:
    return model.model_dump_json(exclude_none=True)


def _finding(run_id: str, identity: Identity, sources: set[Support]) -> Finding:
    # Fixed field order, explicit run scope. Ratings and source order never affect identity.
    canonical = json.dumps([run_id, identity.model_dump()], sort_keys=True, separators=(",", ":"))
    identifier = "F" + hashlib.sha256(canonical.encode()).hexdigest()
    severities = {s.severity for s in sources if s.severity}
    confidences = {s.confidence for s in sources if s.confidence}
    conflicts = tuple(k for k, values in (("severity", severities), ("confidence", confidences))
                      if len(values) > 1)
    return Finding(**identity.model_dump(), id=identifier,
                   severity=next(iter(severities)) if len(severities) == 1 else None,
                   confidence=next(iter(confidences)) if len(confidences) == 1 else None,
                   message={"code": "Recorded scanner finding.", "dependency": "Recorded advisory match.",
                            "configuration": "Masked configuration evidence.",
                            "secret": "Masked secret evidence."}[identity.category],
                   evidence_refs=tuple(sorted(sources, key=_canonical)), conflicts=conflicts)


def _records(result: Adapter, paths: set[str], context: Context,
             gaps: set[str]) -> Iterable[tuple[Identity, Support]]:
    if isinstance(result, dependencies.Result):
        for item in result.dependencies:
            if (item.interpretation not in {"match", "no_match"} or result.freshness != "current"
                    or result.provider not in {"available", "partial"} or not result.revision
                    or not item.references or not item.resolved or item.certainty != "resolved"
                    or item.project not in context.packages or item.project.manifest not in paths
                    or not item.lockfile or item.lockfile not in paths
                    or not dependencies._valid_project(item.project, paths)):
                gaps.add("qualified_evidence")
                continue
            if item.interpretation == "no_match":
                if (result.status != "completed" or set(item.recorded_relationships)
                        != {(ref, "no_match") for ref in item.references}):
                    gaps.add("unverified_absence")
                continue
            package = Package(ecosystem=item.project.ecosystem, name=item.package,
                              root=item.project.root, version=item.resolved)
            for ref in item.references:
                if (ref, "match") not in item.recorded_relationships:
                    gaps.add("invalid_reference")
                    continue
                yield (Identity(category="dependency", file=item.project.manifest, rule=ref, package=package),
                       Support(tool="advisories", reference=item.source, revision=result.revision,
                               lockfile=item.lockfile))
        return

    code = isinstance(result, semgrep_adapter.Result)
    for item in result.findings if code else result.evidence:
        if (item.file not in paths or not re.fullmatch(r"(?:demo[.][a-z0-9.-]+|synthetic-[a-z0-9-]+)", item.rule)
                or (code and not re.fullmatch(r"F[1-9][0-9]*", item.id))):
            gaps.add("invalid_reference")
            continue
        # Only explicit shared synthetic rules denote equivalent claims across tools.
        category = "code"
        if item.rule in {"synthetic-demo", "synthetic-example"}:
            category = "secret"
        elif item.rule == "synthetic-marker":
            category = "configuration"
        elif not code:
            gaps.add("unsupported_rule")
            continue
        tool = "semgrep" if code else item.source
        yield (Identity(category=category, rule=item.rule, file=item.file, line=item.line),
               Support(tool=tool, reference=item.id if code else item.rule,
                       severity=item.severity, confidence=None if code else item.confidence))


def aggregate(request: Request, inventory: Inventory, context: Context,
              outputs: Iterable[object], *, max_findings: int, now: datetime) -> Result:
    """Require the trusted resolver's paired Y01/Y02 scope and an explicit local cap."""
    if type(max_findings) is not int or max_findings < 1:
        raise ValueError("Expected a positive result limit")
    scope = request.scope
    gaps: set[str] = set()
    errors: set[str] = set()

    def issue(code: str) -> Error:
        return Error(agent_id="scanner", request_id=scope.request_id, code=code,
                     message_redacted=code.replace("_", " ").capitalize() + ".")

    def finish(status: str, checks: set[Check], rows: tuple[Finding, ...] = ()) -> Result:
        returned = rows[:max_findings]
        omitted = len(rows) - len(returned)
        if omitted:
            gaps.add("finding_limit")
            checks.add(Check(tool="aggregate", status="incomplete", reason="finding_limit",
                             expected_count=len(rows), inspected_count=len(returned)))
        if status == "completed" and (errors or gaps):
            status = "incomplete"
        return Result(run_id=scope.run_id, request_id=scope.request_id, base_sha=scope.base_sha,
                      status=status, findings=returned, coverage=tuple(sorted(checks, key=_canonical)),
                      warnings=tuple(issue(c) for c in sorted(gaps)),
                      errors=tuple(issue(c) for c in sorted(errors)),
                      total_count=len(rows), returned_count=len(returned), omitted_count=omitted,
                      truncated=bool(omitted), no_findings_in_scope=status == "completed" and not rows)

    def stop(reason: str) -> Result:
        errors.add(reason)
        cancelled = reason == "cancelled"
        return finish("cancelled" if cancelled else "failed",
                      {Check(tool="aggregate", status="skipped" if cancelled else "failed", reason=reason)})

    repo = context.repo_context
    paths = {item.path for item in inventory.files}
    if request.cancellation_requested or "cancelled" in (inventory.status, context.status):
        return stop("cancelled")
    if now.utcoffset() is None or now >= request.deadline_at:
        return stop("deadline")
    if (not repo or scope.run_id != inventory.run_id or scope.run_id != context.run_id
            or scope.repo_id != repo.repo_id or scope.base_sha != repo.base_sha
            or "failed" in (inventory.status, context.status) or inventory.errors or context.errors
            or not _valid_inventory(inventory, paths)):
        return stop("invalid_scope")
    if (inventory.gaps or inventory.truncated or inventory.status != "completed"
            or not inventory.coverage or context.coverage[:-1] != inventory.coverage):
        gaps.add("inventory_incomplete")
    safe = {p for p in paths if re.fullmatch(r"[a-zA-Z0-9./-]+", p)}
    roots = {p.root for p in context.packages if dependencies._valid_project(p, safe)}
    if len(safe) != len(paths) or any(p.root not in roots for p in context.packages):
        gaps.add("unsupported_scope")
    valid: list[Adapter] = []
    for output in outputs:
        if type(output) not in (semgrep_adapter.Result, dependencies.Result, secrets_adapter.Result):
            gaps.add("unsupported_adapter")
            continue
        if (output.run_id, output.request_id, output.base_sha) != (scope.run_id, scope.request_id, scope.base_sha):
            return stop("scope_mismatch")
        try:
            valid.append(type(output).model_validate(output.model_dump()))
        except ValidationError:
            gaps.add("invalid_adapter")
    if any(result.status == "cancelled" for result in valid):
        return stop("cancelled")
    checks = combine(context, valid, roots, len(paths), gaps, errors)
    grouped = defaultdict(set)
    for result in valid:
        for identity, support in _records(result, safe, context, gaps):
            grouped[identity].add(support)
    rows = tuple(_finding(scope.run_id, key, grouped[key]) for key in sorted(grouped, key=_canonical))
    if any(row.conflicts for row in rows):
        gaps.add("rating_conflict")
    return finish("completed", checks, rows)
