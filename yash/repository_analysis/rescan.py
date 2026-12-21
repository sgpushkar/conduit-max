"""Offline Y07 rescan comparison port.

Compares validated baseline and candidate Y06 scan snapshots without issuing
final patch verification verdicts. Preserves masked evidence, package identity,
and coverage limitations. Never clears baseline findings without comparable
candidate coverage.
"""
from collections import defaultdict
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime

from . import normalize
from .coverage import Check
from .snapshot import Error, Id, Model


class SnapshotReference(Model):
    snapshot_id: Id
    ref: Id
    ruleset_id: str | None = None
    ruleset_revision: str | None = None
    advisory_revision: str | None = None
    artifact_digest: str | None = None


class ScanSnapshot(Model):
    """Validated offline Y06 result bound to repository and snapshot metadata."""

    repo_id: Id
    snapshot_id: Id
    ref: Id
    aggregate: normalize.Result
    ruleset_id: str | None = None
    ruleset_revision: str | None = None
    advisory_revision: str | None = None
    advisory_freshness: Literal["current", "stale", "unknown", "invalid", "future"] | None = None
    artifact_digest: str | None = None
    unsupported_roots: tuple[str, ...] = ()
    missing_evidence_finding_ids: tuple[str, ...] = ()


class RescanPolicy(Model):
    run_id: Id
    request_id: Id
    repo_id: Id
    expected_baseline_sha: Id
    expected_candidate_sha: Id
    relationship_authorized: bool = True
    authorized_relationships: tuple[tuple[str, str], ...] = ()
    required_providers: tuple[str, ...] = ("semgrep",)
    optional_providers: tuple[str, ...] = ()
    expected_ruleset_id: str | None = None
    expected_ruleset_revision: str | None = None
    expected_advisory_revision: str | None = None
    deadline_at: AwareDatetime
    expires_at: AwareDatetime | None = None
    cancellation_requested: bool = False
    cancelled: bool = False


class ComparedFinding(Model):
    classification: Literal["remaining", "newly_observed", "no_longer_observed"]
    match_kind: Literal["exact", "moved_line", "none"] = "none"
    finding: normalize.Finding
    baseline_finding_id: Id | None = None
    candidate_finding_id: Id | None = None
    baseline_line: int | None = None
    candidate_line: int | None = None


class UncomparableFinding(Model):
    origin: Literal["baseline", "candidate"]
    reason: str
    finding: normalize.Finding


class CoverageDifference(Model):
    tool: str
    root: str | None = None
    baseline_status: str | None = None
    candidate_status: str | None = None
    reason: str


class RescanResult(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: Id
    request_id: Id
    repo_id: Id
    baseline_ref: SnapshotReference | None = None
    candidate_ref: SnapshotReference | None = None
    baseline_finding_count: int
    candidate_finding_count: int
    remaining_findings: tuple[ComparedFinding, ...] = ()
    newly_observed_findings: tuple[ComparedFinding, ...] = ()
    no_longer_observed_findings: tuple[ComparedFinding, ...] = ()
    uncomparable_findings: tuple[UncomparableFinding, ...] = ()
    coverage_differences: tuple[CoverageDifference, ...] = ()
    comparison_limitations: tuple[str, ...] = ()
    warnings: tuple[Error, ...] = ()
    errors: tuple[Error, ...] = ()
    comparison_status: Literal["completed", "inconclusive", "failed", "cancelled"]


def _ref(snap: ScanSnapshot | None) -> SnapshotReference | None:
    if snap is None:
        return None
    return SnapshotReference(
        snapshot_id=snap.snapshot_id,
        ref=snap.ref,
        ruleset_id=snap.ruleset_id,
        ruleset_revision=snap.ruleset_revision,
        advisory_revision=snap.advisory_revision,
        artifact_digest=snap.artifact_digest,
    )


def _pkg_key(pkg: normalize.Package | None) -> tuple[str, str, str, str] | None:
    if pkg is None:
        return None
    return (pkg.ecosystem, pkg.name, pkg.root, pkg.version)


def _exact_key(f: normalize.Finding) -> tuple:
    return (f.category, f.rule, f.file, f.line, _pkg_key(f.package))


def _file_key(f: normalize.Finding) -> tuple:
    return (f.category, f.rule, f.file, _pkg_key(f.package))


def _sort_key(f: normalize.Finding) -> str:
    return f.model_dump_json(exclude_none=True)


def _has_missing_evidence(snap: ScanSnapshot, f: normalize.Finding) -> bool:
    return not f.evidence_refs or f.id in snap.missing_evidence_finding_ids


def _in_unsupported_root(snap: ScanSnapshot, f: normalize.Finding) -> bool:
    if not snap.unsupported_roots:
        return False
    if f.package and f.package.root in snap.unsupported_roots:
        return True
    return any(f.file == r or f.file.startswith(r.rstrip("/") + "/") for r in snap.unsupported_roots)


def _coverage_map(checks: tuple[Check, ...]) -> dict[tuple[str, str | None], Check]:
    return {(c.tool, c.root): c for c in checks}


def _category_tool(category: str) -> str:
    return {
        "code": "semgrep",
        "dependency": "advisories",
        "secret": "gitleaks",
        "configuration": "configuration",
    }[category]


def missing_adapter_result(
    baseline: ScanSnapshot | None,
    candidate: ScanSnapshot | None,
    policy: RescanPolicy,
) -> RescanResult:
    b_rows = baseline.aggregate.findings if baseline else ()
    c_rows = candidate.aggregate.findings if candidate else ()
    uncomp = tuple(
        UncomparableFinding(origin="baseline", reason="missing_adapter", finding=f)
        for f in b_rows
    ) + tuple(
        UncomparableFinding(origin="candidate", reason="missing_adapter", finding=f)
        for f in c_rows
    )
    return RescanResult(
        run_id=policy.run_id,
        request_id=policy.request_id,
        repo_id=policy.repo_id,
        baseline_ref=_ref(baseline),
        candidate_ref=_ref(candidate),
        baseline_finding_count=len(b_rows),
        candidate_finding_count=len(c_rows),
        uncomparable_findings=uncomp,
        comparison_limitations=("missing_adapter",),
        errors=(Error(agent_id="tester", code="missing_adapter", request_id=policy.request_id, message_redacted="Missing required rescan adapter."),),
        comparison_status="inconclusive",
    )


def compare_scans(
    baseline: ScanSnapshot | None,
    candidate: ScanSnapshot | None,
    policy: RescanPolicy,
    *,
    now: datetime,
) -> RescanResult:
    """Compare baseline and candidate offline Y06 scan snapshots."""
    limitations: set[str] = set()
    errors: set[str] = set()
    warnings: set[str] = set()
    cov_diffs: list[CoverageDifference] = []

    def err(code: str) -> Error:
        return Error(agent_id="tester", code=code, request_id=policy.request_id,
                     message_redacted=code.replace("_", " ").capitalize() + ".")

    def abort(status: Literal["inconclusive", "failed", "cancelled"], reason: str) -> RescanResult:
        errors.add(reason)
        limitations.add(reason)
        b_rows = baseline.aggregate.findings if baseline else ()
        c_rows = candidate.aggregate.findings if candidate else ()
        uncomp = tuple(
            UncomparableFinding(origin="baseline", reason=reason, finding=f) for f in b_rows
        ) + tuple(
            UncomparableFinding(origin="candidate", reason=reason, finding=f) for f in c_rows
        )
        return RescanResult(
            run_id=policy.run_id,
            request_id=policy.request_id,
            repo_id=policy.repo_id,
            baseline_ref=_ref(baseline),
            candidate_ref=_ref(candidate),
            baseline_finding_count=len(b_rows),
            candidate_finding_count=len(c_rows),
            uncomparable_findings=uncomp,
            comparison_limitations=tuple(sorted(limitations)),
            warnings=tuple(err(w) for w in sorted(warnings)),
            errors=tuple(err(e) for e in sorted(errors)),
            comparison_status=status,
        )

    if (policy.cancellation_requested or policy.cancelled
            or (baseline and baseline.aggregate.status == "cancelled")
            or (candidate and candidate.aggregate.status == "cancelled")):
        return abort("cancelled", "cancelled")

    if now.utcoffset() is None or now >= policy.deadline_at:
        return abort("inconclusive", "deadline")

    if policy.expires_at is not None and now >= policy.expires_at:
        return abort("inconclusive", "authorization_expired")

    if baseline is None:
        return abort("inconclusive", "missing_baseline")

    if candidate is None:
        return abort("inconclusive", "missing_candidate")

    if (baseline.repo_id != policy.repo_id or candidate.repo_id != policy.repo_id
            or baseline.repo_id != candidate.repo_id):
        return abort("failed", "repository_mismatch")

    if (baseline.snapshot_id != policy.expected_baseline_sha
            or baseline.aggregate.base_sha != baseline.snapshot_id
            or candidate.snapshot_id != policy.expected_candidate_sha
            or candidate.aggregate.base_sha != candidate.snapshot_id
            or not policy.relationship_authorized
            or (policy.authorized_relationships
                and (baseline.snapshot_id, candidate.snapshot_id) not in policy.authorized_relationships)):
        return abort("failed", "snapshot_relationship_invalid")

    # Validate status, truncation, ruleset, advisory freshness/revision, unsupported roots
    can_clear_absent = True
    clear_block_reason: str | None = None

    def block_clear(reason: str) -> None:
        nonlocal can_clear_absent, clear_block_reason
        can_clear_absent = False
        if clear_block_reason is None:
            clear_block_reason = reason
        limitations.add(reason)

    if baseline.aggregate.status == "failed":
        block_clear("baseline_failed")
    elif baseline.aggregate.status == "incomplete":
        block_clear("baseline_incomplete")
    if baseline.aggregate.truncated:
        block_clear("baseline_truncated")

    if candidate.aggregate.status == "failed":
        block_clear("candidate_failed")
    elif candidate.aggregate.status == "incomplete":
        block_clear("candidate_incomplete")
    if candidate.aggregate.truncated:
        block_clear("candidate_truncated")

    if (baseline.ruleset_id != candidate.ruleset_id
            or baseline.ruleset_revision != candidate.ruleset_revision
            or (policy.expected_ruleset_id and candidate.ruleset_id != policy.expected_ruleset_id)
            or (policy.expected_ruleset_revision and candidate.ruleset_revision != policy.expected_ruleset_revision)):
        block_clear("ruleset_changed")

    if (baseline.advisory_revision != candidate.advisory_revision
            or (policy.expected_advisory_revision and candidate.advisory_revision != policy.expected_advisory_revision)):
        block_clear("advisory_revision_changed")

    if (baseline.advisory_freshness in {"stale", "unknown", "invalid", "future"}
            or candidate.advisory_freshness in {"stale", "unknown", "invalid", "future"}):
        block_clear("stale_advisory_evidence")

    if baseline.unsupported_roots or candidate.unsupported_roots:
        limitations.add("unsupported_scope")
        can_clear_absent = False
        if clear_block_reason is None:
            clear_block_reason = "unsupported_scope"

    # Coverage comparison across required and optional providers
    b_cov = _coverage_map(baseline.aggregate.coverage)
    c_cov = _coverage_map(candidate.aggregate.coverage)
    all_keys = sorted(set(b_cov) | set(c_cov), key=lambda k: (k[0], k[1] or ""))
    blocked_tools: set[str] = set()

    for key in all_keys:
        tool, root = key
        bc = b_cov.get(key)
        cc = c_cov.get(key)
        b_stat = bc.status if bc else None
        c_stat = cc.status if cc else None
        # Y06 root checks only exist for roots with represented rows; if the overall tool check
        # is completed on both sides, an absent root check means 0 represented rows, not a gap.
        if (root is not None and (bc is None or cc is None)
                and b_cov.get((tool, None)) and b_cov[(tool, None)].status == "completed"
                and c_cov.get((tool, None)) and c_cov[(tool, None)].status == "completed"):
            continue
        if b_stat != c_stat or b_stat != "completed" or c_stat != "completed":
            reason = (cc.reason if cc and cc.reason else None) or (bc.reason if bc and bc.reason else None) or "coverage_mismatch"
            cov_diffs.append(CoverageDifference(
                tool=tool, root=root, baseline_status=b_stat, candidate_status=c_stat, reason=reason,
            ))
            if tool in policy.required_providers:
                block_clear("incompatible_coverage")
                blocked_tools.add(tool)
            elif tool in policy.optional_providers:
                warnings.add("optional_provider_gap")
                limitations.add("optional_provider_gap")
                blocked_tools.add(tool)

    for req_tool in policy.required_providers:
        matches = [c for (t, _), c in c_cov.items() if t == req_tool]
        b_matches = [c for (t, _), c in b_cov.items() if t == req_tool]
        if not matches or not b_matches or any(c.status != "completed" for c in matches + b_matches):
            block_clear("required_provider_unavailable")
            blocked_tools.add(req_tool)

    for opt_tool in policy.optional_providers:
        matches = [c for (t, _), c in c_cov.items() if t == opt_tool]
        b_matches = [c for (t, _), c in b_cov.items() if t == opt_tool]
        if not matches or not b_matches or any(c.status != "completed" for c in matches + b_matches):
            warnings.add("optional_provider_gap")
            limitations.add("optional_provider_gap")
            blocked_tools.add(opt_tool)

    # Check missing evidence references on any finding
    b_sorted = sorted(baseline.aggregate.findings, key=_sort_key)
    c_sorted = sorted(candidate.aggregate.findings, key=_sort_key)
    if any(_has_missing_evidence(baseline, f) for f in b_sorted) or any(_has_missing_evidence(candidate, f) for f in c_sorted):
        limitations.add("missing_evidence")

    # Tier 1: Exact identity match (1-to-1)
    remaining: list[ComparedFinding] = []
    newly_observed: list[ComparedFinding] = []
    no_longer_observed: list[ComparedFinding] = []
    uncomparable: list[UncomparableFinding] = []

    b_by_exact: dict[tuple, list[normalize.Finding]] = defaultdict(list)
    c_by_exact: dict[tuple, list[normalize.Finding]] = defaultdict(list)
    for f in b_sorted:
        b_by_exact[_exact_key(f)].append(f)
    for f in c_sorted:
        c_by_exact[_exact_key(f)].append(f)

    b_unmatched: list[normalize.Finding] = []
    c_unmatched: list[normalize.Finding] = []

    for key in sorted(set(b_by_exact) | set(c_by_exact), key=str):
        blist = b_by_exact.get(key, [])
        clist = c_by_exact.get(key, [])
        paired = min(len(blist), len(clist))
        for i in range(paired):
            bf, cf = blist[i], clist[i]
            if _has_missing_evidence(baseline, bf) or _has_missing_evidence(candidate, cf):
                uncomparable.append(UncomparableFinding(origin="baseline", reason="missing_evidence", finding=bf))
            else:
                remaining.append(ComparedFinding(
                    classification="remaining",
                    match_kind="exact",
                    finding=cf,
                    baseline_finding_id=bf.id,
                    candidate_finding_id=cf.id,
                    baseline_line=bf.line,
                    candidate_line=cf.line,
                ))
        b_unmatched.extend(blist[paired:])
        c_unmatched.extend(clist[paired:])

    # Tier 2: Moved-line match within same (category, rule, file, package)
    b_by_file: dict[tuple, list[normalize.Finding]] = defaultdict(list)
    c_by_file: dict[tuple, list[normalize.Finding]] = defaultdict(list)
    for f in b_unmatched:
        b_by_file[_file_key(f)].append(f)
    for f in c_unmatched:
        c_by_file[_file_key(f)].append(f)

    b_still_unmatched: list[normalize.Finding] = []
    c_still_unmatched: list[normalize.Finding] = []

    for key in sorted(set(b_by_file) | set(c_by_file), key=str):
        blist = b_by_file.get(key, [])
        clist = c_by_file.get(key, [])
        if len(blist) == 1 and len(clist) == 1:
            bf, cf = blist[0], clist[0]
            if _has_missing_evidence(baseline, bf) or _has_missing_evidence(candidate, cf):
                uncomparable.append(UncomparableFinding(origin="baseline", reason="missing_evidence", finding=bf))
            else:
                remaining.append(ComparedFinding(
                    classification="remaining",
                    match_kind="moved_line",
                    finding=cf,
                    baseline_finding_id=bf.id,
                    candidate_finding_id=cf.id,
                    baseline_line=bf.line,
                    candidate_line=cf.line,
                ))
        elif blist and clist:
            # Ambiguous multi-match within same file/rule/package
            limitations.add("ambiguous_match")
            for bf in blist:
                uncomparable.append(UncomparableFinding(origin="baseline", reason="ambiguous_match", finding=bf))
            for cf in clist:
                uncomparable.append(UncomparableFinding(origin="candidate", reason="ambiguous_match", finding=cf))
        else:
            b_still_unmatched.extend(blist)
            c_still_unmatched.extend(clist)

    # Classify remaining unmatched baseline findings
    for bf in b_still_unmatched:
        tool = _category_tool(bf.category)
        if _has_missing_evidence(baseline, bf):
            uncomparable.append(UncomparableFinding(origin="baseline", reason="missing_evidence", finding=bf))
        elif _in_unsupported_root(baseline, bf) or _in_unsupported_root(candidate, bf):
            uncomparable.append(UncomparableFinding(origin="baseline", reason="unsupported_scope", finding=bf))
        elif tool in blocked_tools:
            uncomparable.append(UncomparableFinding(origin="baseline", reason="incompatible_coverage", finding=bf))
        elif not can_clear_absent:
            uncomparable.append(UncomparableFinding(origin="baseline", reason=clear_block_reason or "inconclusive_rescan", finding=bf))
        else:
            no_longer_observed.append(ComparedFinding(
                classification="no_longer_observed",
                match_kind="none",
                finding=bf,
                baseline_finding_id=bf.id,
                baseline_line=bf.line,
            ))

    # Classify remaining unmatched candidate findings
    for cf in c_still_unmatched:
        if _has_missing_evidence(candidate, cf):
            uncomparable.append(UncomparableFinding(origin="candidate", reason="missing_evidence", finding=cf))
        else:
            newly_observed.append(ComparedFinding(
                classification="newly_observed",
                match_kind="none",
                finding=cf,
                candidate_finding_id=cf.id,
                candidate_line=cf.line,
            ))

    comp_status: Literal["completed", "inconclusive", "failed", "cancelled"] = (
        "inconclusive" if (limitations or uncomparable) else "completed"
    )

    return RescanResult(
        run_id=policy.run_id,
        request_id=policy.request_id,
        repo_id=policy.repo_id,
        baseline_ref=_ref(baseline),
        candidate_ref=_ref(candidate),
        baseline_finding_count=len(b_sorted),
        candidate_finding_count=len(c_sorted),
        remaining_findings=tuple(remaining),
        newly_observed_findings=tuple(newly_observed),
        no_longer_observed_findings=tuple(no_longer_observed),
        uncomparable_findings=tuple(uncomparable),
        coverage_differences=tuple(cov_diffs),
        comparison_limitations=tuple(sorted(limitations)),
        warnings=tuple(err(w) for w in sorted(warnings)),
        errors=tuple(err(e) for e in sorted(errors)),
        comparison_status=comp_status,
    )
