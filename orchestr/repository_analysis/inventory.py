"""Project trusted Y01 results and synthetic declarations without filesystem I/O."""
import json
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, field_validator

from .routes import Route, literal_path
from .snapshot import Coverage, Error, Id, Inventory, Model, Request, _parts, _Stop


class Declaration(Model):
    """All claims are scoped to one approved file, never to an arbitrary root."""

    path: str
    language: str | None = None
    framework: str | None = None
    manager: str | None = None
    entry_point: bool = False
    proxy_config: bool = False
    routes: tuple[Route, ...] = ()
    ports: tuple[Annotated[int, Field(ge=1, le=65535)], ...] = ()


class Metadata(Model):
    files: tuple[Declaration, ...] = ()


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON keys before they disappear. Freeze arrays for strict models."""
    data: dict[str, object] = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("Duplicate key")
        data[key] = tuple(value) if isinstance(value, list) else value
    return data


class RepoContext(Model):
    """Nested contract 1.0.0 projection. Identity comes from the trusted caller."""

    repo_id: Id
    ref: Id
    base_sha: Id
    languages: tuple[str, ...]
    frameworks: tuple[str, ...]
    manifests: tuple[str, ...]
    entry_points: tuple[str, ...]
    routes: tuple[str, ...]
    declared_ports: tuple[int, ...]
    configs: tuple[str, ...]
    test_roots: tuple[str, ...]

    @field_validator("ref")
    @classmethod
    def repository_ref(cls, ref: str) -> str:
        """Reject host paths without restricting refs to a single component."""
        if ("\\" in ref or ":" in ref or ".." in ref or any(ord(c) < 32 for c in ref)
                or any(not part or part == "." for part in ref.split("/"))):
            raise ValueError("Invalid repository ref")
        return ref


class Package(Model):
    root: str
    manifest: str
    ecosystem: str
    manager: str | None = None


class Result(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: Id
    status: Literal["completed", "incomplete", "failed", "cancelled"]
    repo_context: RepoContext | None = None
    packages: tuple[Package, ...] = ()
    coverage: tuple[Coverage, ...]
    warnings: tuple[Error, ...] = ()
    errors: tuple[Error, ...] = ()


_MANIFESTS = {
    "pyproject.toml": ("Python", {"pip", "poetry", "uv"}),
    "requirements.txt": ("Python", {"pip"}),
    "package.json": ("Node.js", {"npm", "yarn", "pnpm"}),
    "go.mod": ("Go", {"go"}),
    "Cargo.toml": ("Rust", {"cargo"}),
    "pom.xml": ("Maven", {"maven"}),
}
_LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript",
    ".rs": "Rust", ".go": "Go", ".java": "Java",
}
_FRAMEWORKS = {
    "FastAPI": {"Python"}, "Flask": {"Python"}, "Django": {"Python"},
    "Express": {"JavaScript", "TypeScript"}, "React": {"JavaScript", "TypeScript"},
    "Spring Boot": {"Java"}, "Gin": {"Go"}, "Axum": {"Rust"},
}
_CONFIGS = {"Dockerfile", "compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml"}
_GAP_REASONS = {
    "depth", ".git", "vendor", "node_modules", "link", "unsupported", "oversized",
    "total_bytes", "binary", "non_utf8", "missing", "unreadable",
}


def _project(request: Request, ref: str, paths: set[str], metadata: Metadata,
             issues: set[str]) -> tuple[RepoContext, tuple[Package, ...]]:
    languages: set[str] = set()
    frameworks: set[str] = set()
    entries: set[str] = set()
    configs: set[str] = set()
    tests: set[str] = set()
    routes: set[str] = set()
    ports: set[int] = set()
    packages: list[Package] = []
    claims = {item.path: item for item in metadata.files}
    if len(claims) != len(metadata.files):
        raise ValueError("Duplicate declaration")
    for item in metadata.files:
        _parts(item.path)
        for route in item.routes:
            literal = literal_path(route)
            if item.path in paths:
                if literal is None:
                    issues.add("dynamic_route")
                else:
                    routes.add(literal)
        if item.path not in paths:
            issues.add("unavailable_reference")

    for path in sorted(paths):
        file = PurePosixPath(path)
        claim = claims.get(path) or Declaration(path=path)
        manifest = _MANIFESTS.get(file.name)
        if manifest:
            ecosystem, managers = manifest
            manager = claim.manager if claim.manager in managers else None
            packages.append(Package(root=file.parent.as_posix(), manifest=path,
                                    ecosystem=ecosystem, manager=manager))
        if claim.manager is not None and (not manifest or claim.manager not in manifest[1]):
            issues.add("unsupported_manager")
        inferred = _LANGUAGES.get(file.suffix)
        language = inferred
        if claim.language is not None:
            if claim.language not in _LANGUAGES.values():
                issues.add("unsupported_language")
            elif language and claim.language != language:
                issues.add("ambiguous_language")
                language = None
            else:
                language = claim.language
        if language:
            languages.add(language)
        if claim.framework is not None:
            supported = _FRAMEWORKS.get(claim.framework)
            if not supported:
                issues.add("unknown_framework")
            elif (inferred or language) and language not in supported:
                issues.add("ambiguous_framework")
            else:
                frameworks.add(claim.framework)
        if claim.entry_point:
            entries.add(path)
        if file.name in _CONFIGS or claim.proxy_config:
            configs.add(path)
        for index, part in enumerate(file.parts[:-1]):
            if part in {"tests", "test", "__tests__"}:
                tests.add("/".join(file.parts[:index + 1]))
        ports.update(claim.ports)
    if paths and not (languages or packages or configs or frameworks):
        issues.add("unknown_project")
    context = RepoContext(
        repo_id=request.scope.repo_id, ref=ref, base_sha=request.scope.base_sha,
        languages=tuple(sorted(languages)), frameworks=tuple(sorted(frameworks)),
        manifests=tuple(p.manifest for p in packages), entry_points=tuple(sorted(entries)),
        routes=tuple(sorted(routes)), declared_ports=tuple(sorted(ports)),
        configs=tuple(sorted(configs)), test_roots=tuple(sorted(tests)),
    )
    return context, tuple(packages)


def _valid_inventory(inventory: Inventory, paths: set[str]) -> bool:
    """Only pass through coverage fields emitted by a nonterminal Y01 result."""
    excluded = {gap.path for gap in inventory.gaps}
    if (len(paths) != len(inventory.files) or len(excluded) != len(inventory.gaps)
            or paths & excluded or any(entry.size < 0 for entry in inventory.files)
            or inventory.bytes_read < 0 or len(inventory.coverage) > 1):
        return False
    for record in inventory.coverage:
        if (record.domain != "code" or record.tool != "snapshot"
                or record.inspected_count < 0 or record.expected_count < record.inspected_count
                or record.reason not in {None, "excluded_entries", "total_bytes", "file_count"}
                or (record.status == "completed") != (record.reason is None)):
            return False
    try:
        for path in paths:
            if any(part.casefold() in {".git", "vendor", "node_modules"} for part in _parts(path)):
                return False
    except _Stop:
        return False
    return True


def summarize(request: Request, inventory: Inventory, ref: str, declarations: str = "{}",
              *, now: datetime | None = None) -> Result:
    """Use only a resolver-paired Request and Inventory. Never reopen their files."""
    scope = request.scope

    def issue(code: str) -> Error:
        return Error(code=code, request_id=scope.request_id,
                     message_redacted=code.replace("_", " ").capitalize() + ".")

    def stop(code: str, cancelled: bool = False, *, preserve: bool = False) -> Result:
        prior = inventory.coverage if preserve else ()
        failed = Coverage(tool="repo_context", status="failed", reason=code,
                          expected_count=len(inventory.files) if preserve else 0, inspected_count=0)
        return Result(run_id=scope.run_id, status="cancelled" if cancelled else "failed",
                      coverage=(*prior, failed),
                      errors=(issue(code),))

    if scope.run_id != inventory.run_id:
        return stop("run_mismatch")
    if request.cancellation_requested or inventory.status == "cancelled":
        return stop("cancelled", True)
    current = now or datetime.now(timezone.utc)
    if current.utcoffset() is None:
        return stop("invalid_clock")
    if current >= request.deadline_at:
        return stop("deadline")
    if (inventory.status == "failed" or inventory.errors
            or any(c.status == "failed" for c in inventory.coverage)):
        return stop("inventory_failed")

    issues: set[str] = set()
    paths = {entry.path for entry in inventory.files}
    if not _valid_inventory(inventory, paths):
        return stop("invalid_inventory")
    if (inventory.status != "completed" or inventory.gaps or inventory.truncated
            or not inventory.coverage or any(
                c.status != "completed" or c.expected_count != c.inspected_count
                or c.inspected_count != len(paths) for c in inventory.coverage)):
        issues.add("inventory_incomplete")
    if inventory.truncated:
        issues.add("inventory_truncated")
    for gap in inventory.gaps:
        reason = gap.reason if gap.reason in _GAP_REASONS else "excluded"
        issues.add("inventory_" + reason.lstrip("."))
    try:
        if not isinstance(declarations, str):
            raise ValueError("Expected JSON text")
        metadata = Metadata.model_validate(json.loads(declarations, object_pairs_hook=_unique_object))
        context, packages = _project(request, ref, paths, metadata, issues)
    except (ValueError, RecursionError, _Stop):
        return stop("invalid_metadata", preserve=True)
    if now is None and datetime.now(timezone.utc) >= request.deadline_at:
        return stop("deadline")
    status = "incomplete" if issues else "completed"
    coverage = Coverage(tool="repo_context", status=status, expected_count=len(paths),
                        inspected_count=len(paths), reason="metadata_gaps" if issues else None)
    return Result(run_id=scope.run_id, status=status, repo_context=context, packages=packages,
                  coverage=(*inventory.coverage, coverage),
                  warnings=tuple(issue(code) for code in sorted(issues)))
