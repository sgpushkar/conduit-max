"""Validate sanitized offline recordings. No scanner, filesystem or process access.

The caller supplies trusted scope, inventory, pinned rules and an injected
parse_semgrep-compatible parser. Only masked, individually validated rows
reach that parser. These models are local projections, not shared schemas.
"""
import json
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import Literal

from pydantic import Field, PositiveInt, ValidationError, field_validator

from .inventory import _unique_object, _valid_inventory
from .snapshot import Coverage, Error, Id, Inventory, Model, Request, Scope


class Policy(Model):
    """Trusted fixture expectations, independent of the recorded response."""

    ruleset_id: Id
    rules: tuple[Id, ...]
    version: Id
    max_findings: PositiveInt

    @field_validator("rules")
    @classmethod
    def distinct(cls, rules: tuple[str, ...]) -> tuple[str, ...]:
        if not rules or len(set(rules)) != len(rules):
            raise ValueError("Expected distinct rules")
        return rules


class Recording(Model):
    scope: Scope
    available: bool
    outcome: Literal["exited", "timeout", "cancelled", "unavailable", "failed"]
    exit_code: int | None
    truncated: bool
    payload: str | None = Field(default=None, repr=False, exclude=True)
    ruleset_id: str | None = None
    checked_rules: list[str] | None = None
    version: str | None = None
    diagnostics: list[object] | None = Field(default=None, repr=False, exclude=True)


class Location(Model):
    line: PositiveInt


class Details(Model):
    severity: Literal["ERROR", "WARNING", "INFO"]
    message: str
    lines: str | None = None


class Row(Model):
    check_id: Id
    path: str
    start: Location
    extra: Details


class Finding(Model):
    """Legacy location projection. Never copy free text from parser output."""

    id: Id
    rule: Id
    file: str
    line: PositiveInt
    severity: Literal["high", "medium", "low", "info", "critical"]
    message: Literal["Recorded scanner finding."] = "Recorded scanner finding."
    evidence: Literal["[masked]"] = "[masked]"


class ScanCoverage(Model):
    domain: str = "code"
    tool: str = "semgrep"
    status: Literal["completed", "incomplete", "unavailable", "failed", "skipped"]
    expected_count: int | None = None
    inspected_count: int | None = None
    reason: str | None = None
    ruleset_id: str | None = None
    version: str | None = None


class Result(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: Id
    request_id: Id
    agent_id: Literal["scanner"] = "scanner"
    base_sha: Id
    status: Literal["completed", "incomplete", "unavailable", "failed", "cancelled"]
    findings: tuple[Finding, ...] = ()
    coverage: tuple[Coverage | ScanCoverage, ...]
    errors: tuple[Error, ...] = ()
    warnings: tuple[Error, ...] = ()
    retrieved_count: int | None = None
    omitted_count: int | None = None


Parser = Callable[[str], Sequence[object]]
_SEVERITY = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}


def _finding(row: Row, position: int, parser: Parser) -> Finding:
    """Preserve original ordinals even if a preceding row was unusable."""
    expected = Finding(id=f"F{position}", rule=row.check_id, file=row.path,
                       line=row.start.line, severity=_SEVERITY[row.extra.severity])
    masked = row.model_dump()
    masked["extra"]["message"] = expected.message
    masked["extra"]["lines"] = expected.evidence
    parsed, = parser(json.dumps({"results": [masked]}))
    # The legacy parser numbers a single-row call F1. Verify its projection.
    if any(getattr(parsed, key, None) != getattr(expected, key)
           for key in ("file", "line", "rule", "severity")):
        raise ValueError("Parser location mismatch")
    if getattr(parsed, "id", None) != "F1":
        raise ValueError("Parser ID mismatch")
    return expected


def _scanned(data: dict, paths: set[str], gaps: set[str]) -> set[str] | None:
    report = data.get("paths")
    if not isinstance(report, dict) or not isinstance(report.get("scanned"), tuple):
        gaps.add("missing_coverage")
        return None
    scanned = report["scanned"]
    if not all(isinstance(path, str) for path in scanned):
        gaps.add("invalid_coverage")
        return None
    unique = set(scanned)
    if len(unique) != len(scanned) or not unique <= paths:
        gaps.add("invalid_coverage")
    if unique != paths:
        gaps.add("partial_coverage")
    if report.get("skipped", ()) != ():
        gaps.add("unsupported_scope")
    if report.keys() - {"scanned", "skipped"}:
        gaps.add("unknown_coverage")
    return unique & paths


def _diagnostics(data: dict, gaps: set[str]) -> None:
    if data.keys() - {"results", "errors", "warnings", "paths", "skipped_rules"}:
        gaps.add("unknown_output")
    if not isinstance(data.get("errors"), tuple):
        gaps.add("invalid_errors")
    elif data["errors"]:
        gaps.add("scanner_errors")
    if data.get("warnings", ()) != ():
        gaps.add("scanner_warnings")
    if data.get("skipped_rules", ()) != ():
        gaps.add("skipped_rules")


def validate_record(request: Request, inventory: Inventory, policy: Policy,
                    record: object, *, parser: Parser, now: datetime | None = None) -> Result:
    """Replay a local recording against the trusted Y01 scope and rule manifest."""
    scope = request.scope
    prior: tuple[Coverage, ...] = ()
    paths: set[str] = set()
    gaps: set[str] = set()
    findings: list[Finding] = []
    expected_count: int | None = None
    inspected: int | None = None
    retrieved: int | None = None
    ruleset: str | None = None
    version: str | None = None

    def issue(code: str) -> Error:
        return Error(code=code, agent_id="scanner", request_id=scope.request_id,
                     message_redacted=code.replace("_", " ").capitalize() + ".")

    def finish(status: str, reason: str | None = None) -> Result:
        coverage = ScanCoverage(
            status="skipped" if status == "cancelled" else status,
            expected_count=expected_count, inspected_count=inspected, reason=reason,
            ruleset_id=ruleset, version=version)
        return Result(
            run_id=scope.run_id, request_id=scope.request_id, base_sha=scope.base_sha,
            status=status, coverage=(*prior, coverage), findings=tuple(findings),
            retrieved_count=retrieved,
            omitted_count=None if retrieved is None else retrieved - len(findings),
            errors=(issue(reason),) if reason and status != "incomplete" else (),
            warnings=tuple(issue(code) for code in sorted(gaps)))

    if inventory.run_id != scope.run_id:
        return finish("failed", "run_mismatch")
    if request.cancellation_requested or inventory.status == "cancelled":
        return finish("cancelled", "cancelled")
    current = now or datetime.now(timezone.utc)
    if current.utcoffset() is None or current >= request.deadline_at:
        return finish("failed", "deadline")
    paths = {entry.path for entry in inventory.files}
    if (inventory.status == "failed" or inventory.errors or not _valid_inventory(inventory, paths)
            or any(c.status == "failed" for c in inventory.coverage)):
        return finish("failed", "invalid_inventory")
    prior = inventory.coverage
    expected_count = len(paths)
    if (inventory.status != "completed" or inventory.truncated or inventory.gaps or not prior
            or any(c.status != "completed" or c.expected_count != len(paths)
                   or c.inspected_count != len(paths) for c in prior)):
        gaps.add("inventory_incomplete")
    try:
        run = Recording.model_validate(record)
    except ValidationError:
        return finish("failed", "invalid_record")
    if run.scope != scope:
        return finish("failed", "scope_mismatch")
    if run.outcome == "cancelled":
        return finish("cancelled", "cancelled")
    if not run.available or run.outcome == "unavailable":
        if (run.available or run.outcome != "unavailable" or run.exit_code is not None
                or run.payload is not None or run.checked_rules or run.truncated):
            return finish("failed", "conflicting_execution")
        return finish("unavailable", "tool_unavailable")
    if run.outcome == "exited" and run.exit_code is None:
        return finish("failed", "missing_exit")
    failure = None
    if run.outcome in {"failed", "timeout"}:
        failure = run.outcome
    elif run.exit_code != 0:
        failure = "nonzero_exit"
    if run.truncated:
        gaps.add("truncated")
    if run.diagnostics is None:
        gaps.add("missing_diagnostics")
    elif run.diagnostics:
        gaps.add("execution_diagnostics")
    if run.ruleset_id != policy.ruleset_id:
        gaps.add("ruleset_changed" if run.ruleset_id else "missing_ruleset")
    else:
        ruleset = policy.ruleset_id
    if run.version != policy.version:
        gaps.add("unverified_version")
    else:
        version = policy.version
    rules = set(policy.rules)
    if not run.checked_rules or set(run.checked_rules) != rules or len(run.checked_rules) != len(rules):
        gaps.add("unverified_checks")
    try:
        data = json.loads(run.payload or "", object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        return finish("failed", failure or "invalid_json")
    if not isinstance(data, dict):
        return finish("failed", failure or "invalid_payload")
    _diagnostics(data, gaps)
    scanned = _scanned(data, paths, gaps)
    inspected = None if scanned is None else len(scanned)
    results = data.get("results")
    if not isinstance(results, tuple):
        return finish("failed", failure or "invalid_results")
    retrieved = len(results)
    for index, item in enumerate(results, 1):
        if now is None and datetime.now(timezone.utc) >= request.deadline_at:
            findings.clear()
            return finish("failed", "deadline")
        if len(findings) >= policy.max_findings:
            gaps.add("finding_limit")
            break
        try:
            row = Row.model_validate(item)
            if row.path not in paths or row.check_id not in rules or not row.extra.message.strip():
                raise ValueError("Invalid finding")
        except ValueError:
            gaps.add("invalid_finding")
            continue
        try:
            finding = _finding(row, index, parser)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, RuntimeError):
            gaps.add("invalid_finding")
            continue
        if not row.extra.lines or not row.extra.lines.strip():
            gaps.add("missing_evidence")
        if scanned is not None and row.path not in scanned:
            gaps.add("unverified_location")
        findings.append(finding)
    if now is None and datetime.now(timezone.utc) >= request.deadline_at:
        findings.clear()
        return finish("failed", "deadline")
    if failure:
        return finish("failed", failure)
    if gaps:
        return finish("incomplete", "validation_gaps")
    return finish("completed")
