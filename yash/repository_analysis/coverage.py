"""Local scoped coverage for the Y06 offline projection."""
import re
from collections import defaultdict
from collections.abc import Sequence

from . import dependencies, secrets_adapter, semgrep_adapter
from .inventory import Result as Context
from .semgrep_adapter import ScanCoverage
from .snapshot import Coverage

Adapter = semgrep_adapter.Result | dependencies.Result | secrets_adapter.Result


class Check(ScanCoverage):
    root: str | None = None


_TOOLS = {
    semgrep_adapter.Result: {"semgrep"},
    dependencies.Result: {"advisories"},
    secrets_adapter.Result: {"gitleaks", "configuration"},
}
# Never pass free-form upstream diagnostics through to the aggregate.
_CODES = frozenset("""
excluded_entries total_bytes file_count metadata_gaps validation_gaps scanner_errors
scanner_warnings skipped_rules unverified_checks missing_coverage partial_coverage
invalid_coverage missing_evidence unknown_coverage unsupported_scope invalid_errors
unknown_output truncated finding_limit invalid_finding unverified_location
tool_unavailable timeout nonzero_exit failed invalid_record invalid_json invalid_payload
invalid_results ruleset_changed missing_ruleset unverified_version missing_diagnostics
execution_diagnostics missing_exit conflicting_execution inventory_incomplete
inventory_truncated deadline cancelled invalid_inventory invalid_scope scope_mismatch
missing_lockfile missing_manifest unsupported_root unsupported_ecosystem project_mismatch
missing_revision dataset_stale dataset_unknown dataset_future dataset_invalid
revision_conflict timestamp_conflict advisory_conflict provider_failed provider_unsupported
provider_unavailable malformed_provider malformed_advisory partial_provider truncated_provider
provider_diagnostics unknown_truncation missing_records malformed_dependency duplicate_dependency
invalid_project unverified_absence upstream_incomplete version_conflict version_range
version_invalid version_unsupported version_malformed version_unknown version_missing
version_unverified version_declared configuration_unknown configuration_malformed
configuration_unsupported invalid_configurations missing_configuration unapproved_reference
possible_truncation provider_incomplete unverified_diagnostics invalid_location
unsupported_location_or_rule incomplete_scope missing_results dynamic_route
unavailable_reference unsupported_manager unsupported_language ambiguous_language
unknown_framework ambiguous_framework unknown_project
""".split())


def safe_code(code: str) -> str:
    return code if code in _CODES else "upstream_diagnostic"


def _check(record: Coverage | ScanCoverage, gaps: set[str]) -> Check:
    reason = safe_code(record.reason) if record.reason else None
    expected, inspected = record.expected_count, record.inspected_count
    if any(n is not None and n < 0 for n in (expected, inspected)):
        expected = inspected = None
    status = record.status
    ruleset = getattr(record, "ruleset_id", None)
    version = getattr(record, "version", None)
    if not re.fullmatch(r"rules-[a-z0-9-]+", ruleset or ""):
        ruleset = None
    if not re.fullmatch(r"fixture-[0-9]+", version or ""):
        version = None
    if status == "completed" and (reason or expected is None or expected != inspected
                                  or (record.tool == "semgrep" and not (version and ruleset))):
        status, reason = "incomplete", "unverified_coverage"
    if status != "completed":
        reason = reason or "missing_evidence"
        gaps.add(reason)
    return Check(tool=record.tool, status=status, expected_count=expected,
                 inspected_count=inspected, reason=reason, ruleset_id=ruleset, version=version)


def _roots(result: dependencies.Result, roots: set[str]) -> set[Check]:
    """Count only represented dependency rows, never infer an unreported root scan."""
    grouped = defaultdict(list)
    for item in result.dependencies:
        if item.project.root in roots:
            grouped[item.project.root].append(item)
    checks = set()
    for root, rows in grouped.items():
        inspected = sum(bool(row.references) for row in rows)
        status = "completed"
        reason = None
        if result.provider in {"failed", "unavailable"}:
            status, reason = result.provider, "provider_" + result.provider
        elif result.freshness == "stale":
            status, reason = "incomplete", "dataset_stale"
        elif (result.status != "completed" or inspected != len(rows)
              or any(r.interpretation not in {"match", "no_match"} for r in rows)):
            status, reason = "incomplete", "qualified_evidence"
        checks.add(Check(tool="advisories", root=root, status=status, reason=reason,
                         expected_count=len(rows), inspected_count=inspected))
    return checks


def combine(context: Context, outputs: Sequence[Adapter], roots: set[str],
            file_count: int, gaps: set[str], errors: set[str]) -> set[Check]:
    checks: set[Check] = set()
    seen = set()
    for result in (context, *outputs):
        tools = {"snapshot", "repo_context"} if result is context else _TOOLS[type(result)]
        seen.update(tools)
        gaps.update(safe_code(w.code) for w in result.warnings)
        errors.update(safe_code(e.code) for e in result.errors)
        if result.status != "completed":
            gaps.add("upstream_" + result.status)
        if isinstance(result, dependencies.Result):
            checks.update(_roots(result, roots))
            if result.provider != "available" or result.freshness != "current" or not result.revision:
                gaps.add("unverified_dataset")
        if isinstance(result, secrets_adapter.Result):
            if any(d.status != "recognized" for d in result.declarations):
                gaps.add("configuration_incomplete")
        if isinstance(result, semgrep_adapter.Result):
            if (result.omitted_count != 0 or result.retrieved_count != len(result.findings)):
                gaps.add("unverified_result_count")
        own = set()
        for record in result.coverage:
            if record.tool not in tools:
                if record not in context.coverage:
                    gaps.add("inconsistent_upstream")
                continue
            if record.domain != "code" or record.tool in own:
                gaps.add("invalid_coverage")
                continue
            own.add(record.tool)
            check = _check(record, gaps)
            count = file_count
            if record.tool == "advisories":
                count = len(result.dependencies)
            elif record.tool == "configuration":
                count = len(result.declarations)
            if check.status == "completed" and check.expected_count != count:
                gaps.add("scope_count_mismatch")
                check = check.model_copy(update={"status": "incomplete", "reason": "scope_count_mismatch"})
            if result.status == "failed" and check.status == "completed":
                check = check.model_copy(update={"status": "failed", "reason": "upstream_failed"})
            checks.add(check)
        for tool in tools - own:
            gaps.add("missing_coverage")
            checks.add(Check(tool=tool, status="incomplete", reason="missing_coverage"))
    for tool in set().union(*_TOOLS.values()) - seen:
        gaps.add("missing_adapter")
        checks.add(Check(tool=tool, status="unavailable", reason="missing_adapter"))
    return checks
