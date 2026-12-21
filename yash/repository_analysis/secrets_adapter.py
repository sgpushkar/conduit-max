"""Y05 offline replay. Return only allowlisted synthetic identifiers and locations."""
from datetime import datetime
from typing import Literal

from pydantic import Field, PositiveInt, ValidationError

from .config_checks import FIXTURE_PATHS, Declaration, check
from .inventory import Result as Context, _valid_inventory
from .semgrep_adapter import ScanCoverage
from .snapshot import Coverage, Error, Id, Inventory, Model, Request

# Synthetic fixture policy, not production severity or confidence assignments.
_RULES = {"synthetic-demo": ("high", "medium"), "synthetic-example": ("low", "high")}


class Recording(Model):
    status: Literal["completed", "incomplete", "failed", "unavailable"]
    scanned: list[str] | None = None
    truncated: bool | None = None
    results: list[object] | None = Field(default=None, exclude=True, repr=False)
    diagnostics: list[object] | None = Field(default=None, exclude=True, repr=False)


class Location(Model):
    RuleID: str
    File: str
    StartLine: PositiveInt


class Evidence(Model):
    source: Literal["gitleaks", "configuration"]
    rule: str
    file: str
    line: PositiveInt
    severity: Literal["high", "low"]
    confidence: Literal["high", "medium"]
    evidence: Literal["[masked]"] = "[masked]"


class Result(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: Id
    request_id: Id
    base_sha: Id
    status: Literal["completed", "incomplete", "failed", "cancelled"]
    evidence: tuple[Evidence, ...] = ()
    declarations: tuple[Declaration, ...] = ()
    coverage: tuple[Coverage | ScanCoverage, ...] = ()
    warnings: tuple[Error, ...] = ()
    errors: tuple[Error, ...] = ()


def _replay(raw: object, paths: set[str], safe: set[str], gaps: set[str],
            evidence: set[Evidence]) -> ScanCoverage:
    def coverage(status: str, reason: str | None, inspected: int | None = None) -> ScanCoverage:
        if reason:
            gaps.add(reason)
        return ScanCoverage(tool="gitleaks", expected_count=len(paths), inspected_count=inspected,
                            status=status, reason=reason)

    if raw is None:
        return coverage("unavailable", "provider_unavailable")
    try:
        record = Recording.model_validate(raw)
    except ValidationError:
        return coverage("failed", "invalid_record")
    if record.status == "unavailable":
        if record.results is not None or record.scanned:
            return coverage("failed", "invalid_record")
        return coverage("unavailable", "provider_unavailable")
    if record.results is None:
        return coverage("failed", "missing_results")
    scanned = set(record.scanned or ())
    if record.scanned is None or scanned != paths or len(scanned) != len(record.scanned):
        gaps.add("incomplete_scope")
    if record.truncated is not False:
        gaps.add("possible_truncation")
    if record.diagnostics != []:
        gaps.add("unverified_diagnostics")
    for item in record.results:
        if not isinstance(item, dict):
            gaps.add("invalid_location")
            continue
        try:
            # Never deserialize arbitrary match text, nested metadata or secrets into evidence.
            loc = Location.model_validate({key: item.get(key) for key in Location.model_fields})
        except ValidationError:
            gaps.add("invalid_location")
            continue
        if loc.RuleID not in _RULES or loc.File not in safe:
            gaps.add("unsupported_location_or_rule")
            continue
        if loc.File not in scanned:
            gaps.add("unverified_location")
        severity, confidence = _RULES[loc.RuleID]
        evidence.add(Evidence(source="gitleaks", rule=loc.RuleID, file=loc.File,
                              line=loc.StartLine, severity=severity, confidence=confidence))
    if record.status != "completed":
        gaps.add("provider_" + record.status)
    status = "failed" if record.status == "failed" else "incomplete" if gaps else "completed"
    reason = "provider_failed" if status == "failed" else min(gaps, default=None)
    return coverage(status, reason, len(scanned & paths) if record.scanned is not None else None)


def evaluate(request: Request, inventory: Inventory, context: Context,
             recording: object, configurations: object, *, now: datetime) -> Result:
    """Caller pairs the immutable Y01/Y02 inputs with one synthetic replay."""
    scope = request.scope
    repo = context.repo_context
    paths = {f.path for f in inventory.files}
    identity = dict(run_id=scope.run_id, request_id=scope.request_id, base_sha=scope.base_sha)

    def issue(code: str) -> Error:
        return Error(agent_id="scanner", request_id=scope.request_id, code=code,
                     message_redacted=code.replace("_", " ").capitalize() + ".")

    cancelled = request.cancellation_requested or "cancelled" in (inventory.status, context.status)
    if cancelled:
        reason = "cancelled"
    elif now.utcoffset() is None or now >= request.deadline_at:
        reason = "deadline"
    elif (not repo or inventory.errors or context.errors or "failed" in (inventory.status, context.status)
          or inventory.run_id != scope.run_id or context.run_id != scope.run_id
          or (repo.repo_id, repo.base_sha) != (scope.repo_id, scope.base_sha)
          or not _valid_inventory(inventory, paths) or not context.coverage
          or context.coverage[:-1] != inventory.coverage
          or context.coverage[-1].domain != "code" or context.coverage[-1].tool != "repo_context"
          or context.coverage[-1].reason not in {None, "metadata_gaps"}
          or any(c.status == "failed" or min(c.expected_count, c.inspected_count) < 0
                 for c in context.coverage)):
        reason = "invalid_scope"
    else:
        reason = None
    if reason:
        return Result(**identity, status="cancelled" if cancelled else "failed", errors=(issue(reason),),
                      coverage=(ScanCoverage(tool="y05", status="skipped" if cancelled else "failed",
                                             reason=reason),))

    # Only these fictional fixture paths can appear in serialized evidence.
    safe = paths & (set(FIXTURE_PATHS) | {"demo/main.py"})
    evidence: set[Evidence] = set()
    gaps: set[str] = set()
    provider = _replay(recording, paths, safe, gaps, evidence)
    expected = set(repo.configs) | (safe & {"demo/example.env", "demo/settings.json", "demo/settings.yaml"})
    configs: list[Declaration] = []
    limitations: set[str] = set()
    if not isinstance(configurations, dict):
        limitations.add("invalid_configurations")
        configurations = {}
    if configurations.keys() - expected or expected - safe or "demo/main.py" in expected:
        limitations.add("unapproved_reference")
    for path in sorted(expected & safe & FIXTURE_PATHS.keys()):
        if path not in configurations:
            limitations.add("missing_configuration")
            continue
        declaration = check(path, configurations[path])
        configs.append(declaration)
        if declaration.status != "recognized":
            limitations.add("configuration_" + declaration.status)
        for line in declaration.masked_lines:
            evidence.add(Evidence(source="configuration", rule="synthetic-marker",
                                  file=path, line=line, severity="low", confidence="high"))
    config = ScanCoverage(tool="configuration", status="incomplete" if limitations else "completed",
                          expected_count=len(expected), inspected_count=len(configs),
                          reason=min(limitations, default=None))
    gaps.update(limitations)
    if (not inventory.coverage or inventory.gaps or inventory.truncated or context.warnings
            or inventory.status != "completed" or context.status != "completed"
            or any(c.status != "completed" or c.expected_count != len(paths)
                   or c.inspected_count != len(paths) for c in context.coverage)):
        gaps.add("upstream_incomplete")
    failed = provider.status == "failed"
    return Result(**identity, status="incomplete" if gaps else "completed",
                  evidence=tuple(sorted(evidence, key=lambda e: (e.file, e.line, e.source, e.rule))),
                  declarations=tuple(configs), coverage=(*context.coverage, provider, config),
                  warnings=tuple(issue(c) for c in sorted(gaps) if not failed or c != provider.reason),
                  errors=(issue(provider.reason),) if failed else ())
