"""Offline Y04 projection for fictional package and advisory records only."""
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, ValidationError

from .inventory import Package, Result as Context, _MANIFESTS, _valid_inventory
from .semgrep_adapter import ScanCoverage
from .snapshot import Coverage, Error, Id, Inventory, Model, Request

Name = Annotated[str, Field(pattern=r"^synthetic-[a-z0-9-]{1,40}$")]
Revision = Annotated[str, Field(pattern=r"^fixture-[0-9]{1,8}$")]
Version = Annotated[str, Field(pattern=r"^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$")]
Relationship = Literal["match", "no_match"]
Reference = Annotated[str, Field(pattern=r"^SYNTHETIC-ADV-[0-9]{3,6}$")]
Source = Annotated[str, Field(pattern=r"^slot-[0-9]{1,6}$")]
Key = tuple[str, str, str]
Index = dict[Key, set[tuple[Reference, Relationship]]]
_ECOSYSTEMS = frozenset(item[0] for item in _MANIFESTS.values())
_EXACT = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}")


class Policy(Model):
    at: AwareDatetime
    max_age: Annotated[timedelta, Field(ge=timedelta(0))]


class Dependency(Model):
    """A source identifies one synthetic resolution slot within a manifest."""

    source: Source
    package: Name
    ecosystem: str
    root: str | None = None
    manifest: str | None = None
    lockfile: str | None = None
    declared: str | None = None
    resolved: str | None = None


class Advisory(Model):
    reference: Reference
    ecosystem: Literal["Python", "Node.js", "Go", "Rust", "Maven"]
    package: Name
    version: Version
    relationship: Relationship
    revision: Revision
    timestamp: str


class Provider(Model):
    status: Literal["available", "partial", "unavailable", "failed", "unsupported"]
    revision: Revision | None = None
    timestamp: str | None = None
    truncated: bool | None = None
    records: list[object] | None = Field(default=None, repr=False, exclude=True)
    diagnostics: list[object] = Field(default_factory=list, repr=False, exclude=True)


class Evidence(Model):
    package: Name
    source: Source
    project: Package
    lockfile: str | None
    declared: str | None
    resolved: Version | None
    certainty: Literal["resolved", "declared", "range", "missing", "unknown",
                       "malformed", "unsupported", "conflict", "unverified"]
    interpretation: Literal["match", "no_match", "insufficient", "stale", "conflict"]
    references: tuple[Reference, ...] = ()
    recorded_relationships: tuple[tuple[Reference, Relationship], ...] = ()


class Result(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: Id
    request_id: Id
    base_sha: Id
    status: Literal["completed", "incomplete", "failed", "cancelled"]
    provider: Literal["available", "partial", "unavailable", "failed", "unsupported"] | None
    revision: Revision | None
    timestamp: str | None
    freshness: Literal["current", "stale", "unknown", "invalid", "future"]
    dependencies: tuple[Evidence, ...]
    coverage: tuple[Coverage | ScanCoverage, ...]
    warnings: tuple[Error, ...]
    errors: tuple[Error, ...]


def _valid_project(project: Package, paths: set[str]) -> bool:
    file = PurePosixPath(project.manifest)
    known = _MANIFESTS.get(file.name)
    return (project.manifest in paths and file.parent.as_posix() == project.root
            and re.fullmatch(r"\.|[a-z0-9-]+(?:/[a-z0-9-]+)*", project.root) is not None
            and known is not None and known[0] == project.ecosystem
            and (project.manager is None or project.manager in known[1]))


def _freshness(stamp: str | None, policy: Policy) -> tuple[str, str | None]:
    if stamp is None:
        return "unknown", None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamp):
        return "invalid", None
    try:
        # The validated UTC suffix is accepted directly only from Python 3.11.
        age = policy.at - datetime.fromisoformat(stamp[:-1] + "+00:00")
    except ValueError:
        return "invalid", None
    if age < timedelta(0):
        return "future", stamp
    return ("stale" if age > policy.max_age else "current"), stamp


def _index(feed: Provider, gaps: set[str]) -> Index:
    """Keep independent relationships. No ordering or range comparison of versions."""
    index: Index = defaultdict(set)
    if feed.status not in {"available", "partial"}:
        gaps.add("provider_" + feed.status)
        return index
    if feed.status == "partial":
        gaps.add("partial_provider")
    if feed.truncated is None:
        gaps.add("unknown_truncation")
    elif feed.truncated:
        gaps.add("truncated_provider")
    if feed.diagnostics:
        gaps.add("provider_diagnostics")
    if not feed.revision:
        gaps.add("missing_revision")
    if feed.records is None:
        gaps.add("missing_records")
    for raw in feed.records or ():
        try:
            row = Advisory.model_validate(raw)
        except ValidationError:
            gaps.add("malformed_advisory")
            continue
        if row.revision != feed.revision:
            gaps.add("revision_conflict")
        elif row.timestamp != feed.timestamp:
            gaps.add("timestamp_conflict")
        else:
            index[row.ecosystem, row.package, row.version].add((row.reference, row.relationship))
    return index


def _version(dep: Dependency, lock: str | None, conflict: bool) -> tuple[str, str | None, str | None]:
    """Only the fixture's numeric triples are exact. Never evaluate a range."""
    declared, resolved = dep.declared, dep.resolved
    exact = bool(declared and _EXACT.fullmatch(declared))
    ranged = bool(declared and declared.startswith(("^", "~")) and _EXACT.fullmatch(declared[1:]))
    if declared not in (None, "?") and not (exact or ranged):
        return ("unsupported" if declared in {"workspace:*", "latest"} else "malformed"), None, None
    if resolved is not None and not _EXACT.fullmatch(resolved):
        return ("unknown" if resolved == "?" else "malformed"), declared, None
    if conflict or (resolved and exact and declared != resolved):
        return "conflict", declared, resolved
    if resolved:
        return ("resolved" if lock else "unverified"), declared, resolved
    if exact:
        return "declared", declared, None
    if ranged:
        return "range", declared, None
    return ("unknown" if declared else "missing"), None, None


def _conflicting_versions(group: set[Dependency]) -> bool:
    """Malformed strings are gaps, not competing exact version assertions."""
    versions = {value for dep in group for value in (dep.declared, dep.resolved)
                if value and _EXACT.fullmatch(value)}
    return len(versions) > 1


def _evidence(dep: Dependency, project: Package, paths: set[str], conflict: bool,
              index: Index, freshness: str,
              complete: bool, gaps: set[str]) -> Evidence:
    # A fixture.lock is a synthetic reference, never a claim about a native lock format.
    expected = (PurePosixPath(project.root) / "fixture.lock").as_posix()
    lock = expected if dep.lockfile == expected and expected in paths else None
    if not lock:
        gaps.add("missing_lockfile")
    certainty, declared, resolved = _version(dep, lock, conflict)
    rows: set[tuple[Reference, Relationship]] = set()
    interpretation = "insufficient"
    if certainty != "resolved" or not resolved:
        gaps.add("version_" + certainty)
    else:
        rows = index.get((dep.ecosystem, dep.package, resolved), set())
        relationships = {relation for _, relation in rows}
        if not rows:
            gaps.add("missing_evidence")
        elif len(relationships) > 1:
            gaps.add("advisory_conflict")
            interpretation = "conflict"
        elif freshness == "stale":
            interpretation = "stale"
        elif freshness == "current":
            if "match" in relationships:
                interpretation = "match"
            elif complete:
                interpretation = "no_match"
            else:
                gaps.add("unverified_absence")
    return Evidence(package=dep.package, source=dep.source, project=project, lockfile=lock,
                    declared=declared, resolved=resolved, certainty=certainty,
                    interpretation=interpretation, references=tuple(sorted({ref for ref, _ in rows})),
                    recorded_relationships=tuple(sorted(rows)))


def _group(dependencies: list[object], context: Context, paths: set[str],
           gaps: set[str]) -> tuple[dict[Key, Package], dict[Key, set[Dependency]]]:
    """Bind each dependency to a validated local Y02 package and source slot."""
    repo = context.repo_context
    assert repo is not None  # Checked at the scope boundary.
    projects = {(p.root, p.manifest, p.ecosystem): p for p in context.packages
                if _valid_project(p, paths)}
    if len(projects) != len(context.packages):
        gaps.add("invalid_project")
    roots = {p.root for p in projects.values()}
    slots: dict[tuple[str, str, str], set[Dependency]] = defaultdict(set)
    for raw in dependencies:
        try:
            dep = Dependency.model_validate(raw)
        except ValidationError:
            gaps.add("malformed_dependency")
            continue
        if dep.ecosystem not in _ECOSYSTEMS:
            gaps.add("unsupported_ecosystem")
        elif dep.root not in roots:
            gaps.add("unsupported_root")
        elif not dep.manifest or dep.manifest not in paths or dep.manifest not in repo.manifests:
            gaps.add("missing_manifest")
        elif (dep.root, dep.manifest, dep.ecosystem) not in projects:
            gaps.add("project_mismatch")
        else:
            group = slots[dep.manifest, dep.package, dep.source]
            if dep in group:
                gaps.add("duplicate_dependency")
            group.add(dep)
    return projects, slots


def evaluate(request: Request, inventory: Inventory, context: Context,
             dependencies: object, provider: object, *, policy: Policy) -> Result:
    """Evaluate a resolver-paired Y01/Y02 fixture using only supplied records."""
    scope = request.scope
    gaps: set[str] = set()
    errors: set[str] = set()
    evidence: list[Evidence] = []
    prior: tuple[Coverage, ...] = ()
    repo = context.repo_context
    paths = {entry.path for entry in inventory.files}
    cancelled = request.cancellation_requested or "cancelled" in (inventory.status, context.status)
    if cancelled:
        errors.add("cancelled")
    elif policy.at >= request.deadline_at:
        errors.add("deadline")
    elif (not repo or scope.run_id != inventory.run_id or scope.run_id != context.run_id
          or (scope.repo_id, scope.base_sha) != (repo.repo_id, repo.base_sha)
          or inventory.errors or context.errors or "failed" in (inventory.status, context.status)
          or not _valid_inventory(inventory, paths)):
        errors.add("invalid_scope")
    elif (context.coverage[:-1] != inventory.coverage or not context.coverage
          or context.coverage[-1].tool != "repo_context" or context.coverage[-1].domain != "code"
          or context.coverage[-1].reason not in {None, "metadata_gaps"}
          or any(c.status == "failed" or min(c.inspected_count, c.expected_count) < 0
                 for c in context.coverage)):
        errors.add("invalid_coverage")
    else:
        prior = context.coverage
        if (not inventory.coverage or inventory.gaps or inventory.truncated or context.warnings
                or inventory.status != "completed" or context.status != "completed"
                or any(c.status != "completed" or c.inspected_count != len(paths)
                       or c.expected_count != len(paths) for c in prior)):
            gaps.add("upstream_incomplete")

    if not isinstance(dependencies, list):
        errors.add("invalid_dependencies")
    evaluated = not errors
    feed = Provider(status="unavailable")
    if provider is not None and evaluated:
        try:
            feed = Provider.model_validate(provider)
        except ValidationError:
            feed = Provider(status="failed")
            errors.add("malformed_provider")
    freshness, stamp = _freshness(feed.timestamp, policy)
    index = _index(feed, gaps) if evaluated else {}
    if feed.status == "failed":
        errors.add("provider_failed")
    if feed.status in {"available", "partial"} and freshness != "current":
        gaps.add("dataset_" + freshness)
    count = len(dependencies) if isinstance(dependencies, list) else None
    if prior and isinstance(dependencies, list) and repo:
        projects, slots = _group(dependencies, context, paths, gaps)
        complete = not gaps and not errors
        for key in sorted(slots):
            group = slots[key]
            conflict = _conflicting_versions(group)
            for dep in sorted(group, key=lambda item: item.model_dump_json()):
                project = projects[dep.root, dep.manifest, dep.ecosystem]
                evidence.append(_evidence(dep, project, paths, conflict,
                                          index, freshness, complete, gaps))

    def issue(code: str) -> Error:
        return Error(code=code, agent_id="scanner", request_id=scope.request_id,
                     message_redacted=code.replace("_", " ").capitalize() + ".")

    status = "completed"
    if cancelled:
        status = "cancelled"
    elif not prior or "invalid_dependencies" in errors:
        status = "failed"
    elif gaps or errors:
        status = "incomplete"
    coverage_status = "skipped" if cancelled else status
    checked = sum(bool(item.references) for item in evidence)
    reason = "cancelled" if cancelled else min(errors or gaps, default=None)
    if status == "incomplete" and feed.status in {"unavailable", "failed", "unsupported"}:
        coverage_status = "skipped" if feed.status == "unsupported" else feed.status
        reason = "provider_" + feed.status
    coverage = ScanCoverage(tool="advisories", status=coverage_status, expected_count=count,
                            inspected_count=checked if feed.status in {"available", "partial"} else None,
                            reason=reason)
    return Result(run_id=scope.run_id, request_id=scope.request_id, base_sha=scope.base_sha,
                  provider=feed.status if evaluated else None,
                  revision=feed.revision, timestamp=stamp, freshness=freshness,
                  status=status, dependencies=tuple(evidence), coverage=(*prior, coverage),
                  warnings=tuple(issue(c) for c in sorted(gaps)),
                  errors=tuple(issue(c) for c in sorted(errors)))
