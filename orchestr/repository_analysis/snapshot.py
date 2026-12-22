"""Read only a trusted resolver's fixed, local, immutable checkout.

Local projections, not new wire contracts. The resolver owns policy, the
root and its ancestors, manifest size limits and checkout immutability.
"""
import codecs
import re
import stat
from collections.abc import Callable
from datetime import datetime, timezone
from os import stat_result
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PositiveInt, field_validator


class Model(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)


Id = Annotated[str, Field(min_length=1, pattern=r"^\S+$")]


class Budget(Model):
    max_files: PositiveInt
    max_file_bytes: PositiveInt
    max_total_bytes: PositiveInt
    max_depth: Annotated[int, Field(ge=0)]


class Scope(Model):
    run_id: Id
    request_id: Id
    actor_id: Id
    repo_id: Id
    base_sha: Id


class Request(Model):
    """Fields projected from validated AgentInput by the runtime adapter."""

    schema_version: Literal["1.0.0"]
    scope: Scope
    deadline_at: AwareDatetime
    cancellation_requested: bool


class Snapshot(Model):
    scope: Scope
    root: Path = Field(exclude=True, repr=False)
    approved_paths: tuple[str, ...]
    allowed: bool
    expires_at: AwareDatetime
    budget: Budget

    @field_validator("approved_paths")
    @classmethod
    def ordered(cls, paths: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(paths)) != len(paths):
            raise ValueError("Duplicate manifest entry")
        return tuple(sorted(paths))


class Entry(Model):
    path: str
    size: int


class Gap(Model):
    path: str
    reason: str


class Coverage(Model):
    domain: str = "code"
    tool: str = "snapshot"
    status: Literal["completed", "incomplete", "failed"]
    expected_count: int
    inspected_count: int
    reason: str | None = None


class Error(Model):
    code: str
    message_redacted: str = "Snapshot inventory stopped."
    retryable: bool = False
    agent_id: str = "repo_analyzer"
    request_id: str
    evidence_refs: tuple[()] = ()


class Inventory(Model):
    """Internal result. Serialize coverage with exclude_none=True."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    run_id: str
    status: Literal["completed", "incomplete", "failed", "cancelled"]
    files: tuple[Entry, ...] = ()
    gaps: tuple[Gap, ...] = ()
    truncated: bool = False
    bytes_read: int = 0
    coverage: tuple[Coverage, ...]
    errors: tuple[Error, ...] = ()


class _Stop(Exception):
    pass


def _parts(path: str) -> list[str]:
    parts = path.split("/")
    for part in parts:
        if (not part or part.endswith((" ", ".")) or re.search(r'[\\:\x00-\x1f\ud800-\udfff]', part)
                or re.fullmatch(r"(?i:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])",
                                part.partition(".")[0].rstrip())):
            raise _Stop("invalid_path")
    return parts


def _link(info: stat_result) -> bool:
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _metadata(root: Path, parts: list[str]) -> int | str:
    """Check each component before descending, including Windows junctions."""
    path = root
    for index, part in enumerate(parts):
        path = path / part
        info = path.lstat()
        if _link(info) or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1):
            return "link"
        if index < len(parts) - 1:
            if not stat.S_ISDIR(info.st_mode):
                return "unsupported"
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            return info.st_size
    return "unsupported"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def inventory(request: Request, snapshot: Snapshot, *,
              now: Callable[[], datetime] = _utcnow,
              cancelled: Callable[[], bool] = lambda: False) -> Inventory:
    """Count every attempted manifest entry and every byte, including binary data."""
    paths = snapshot.approved_paths
    budget = snapshot.budget
    files: list[Entry] = []
    gaps: list[Gap] = []
    used = 0
    limit = None

    def check() -> None:
        if request.scope != snapshot.scope:
            raise _Stop("snapshot_mismatch")
        if not snapshot.allowed:
            raise _Stop("policy_denied")
        current = now()
        if current >= snapshot.expires_at:
            raise _Stop("authorization_expired")
        if current >= request.deadline_at:
            raise _Stop("deadline")
        if request.cancellation_requested or cancelled():
            raise _Stop("cancelled")

    def inspect(path: str, parts: list[str]) -> str | None:
        nonlocal used
        if len(parts) - 1 > budget.max_depth:
            return "depth"
        for component in parts:
            name = component.casefold()
            if name in {".git", "vendor", "node_modules"}:
                return name
        size = _metadata(snapshot.root, parts)
        if isinstance(size, str):
            return size
        if size > budget.max_file_bytes:
            return "oversized"
        if size > budget.max_total_bytes - used:
            return "total_bytes"
        decoder = codecs.getincrementaldecoder("utf-8")()
        remaining = size
        check()
        with (snapshot.root / path).open("rb", buffering=0) as stream:
            while remaining:
                check()
                chunk = stream.read(min(65536, remaining))
                if not chunk:
                    raise _Stop("snapshot_mismatch")
                remaining -= len(chunk)
                used += len(chunk)
                if b"\0" in chunk:
                    return "binary"
                try:
                    decoder.decode(chunk, final=remaining == 0)
                except UnicodeDecodeError:
                    return "non_utf8"
        files.append(Entry(path=path, size=size))
        return None

    run_id = request.scope.run_id
    try:
        check()
        root = snapshot.root
        if not root.is_absolute() or ".." in root.parts or root.drive.startswith("\\\\"):
            raise _Stop("invalid_root")
        try:
            info = root.lstat()
        except OSError:
            raise _Stop("root_unavailable") from None
        if _link(info) or not stat.S_ISDIR(info.st_mode):
            raise _Stop("invalid_root")
        for index, path in enumerate(paths):
            check()
            if index >= budget.max_files:
                limit = "file_count"
                break
            if used >= budget.max_total_bytes:
                limit = "total_bytes"
                break
            parts = _parts(path)
            try:
                reason = inspect(path, parts)
            except FileNotFoundError:
                reason = "missing"
            except OSError:
                reason = "unreadable"
            if reason:
                gaps.append(Gap(path=path, reason=reason))
                if reason == "total_bytes":
                    limit = reason
                    break
        check()
    except _Stop as stop:
        code = str(stop)
        return Inventory(
            run_id=run_id, status="cancelled" if code == "cancelled" else "failed",
            coverage=(Coverage(status="failed", expected_count=len(paths),
                               inspected_count=0, reason=code),),
            errors=(Error(code=code, request_id=request.scope.request_id),),
        )

    status = "incomplete" if gaps or limit else "completed"
    coverage = Coverage(status=status, expected_count=len(paths), inspected_count=len(files),
                        reason=limit or ("excluded_entries" if gaps else None))
    return Inventory(run_id=run_id, status=status, files=tuple(files), gaps=tuple(gaps),
                     bytes_read=used, truncated=limit is not None, coverage=(coverage,))
