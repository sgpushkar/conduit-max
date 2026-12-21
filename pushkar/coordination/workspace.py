"""P02 fixture boundary for isolated project tests. No shell or Docker client."""
import asyncio
from pathlib import PureWindowsPath
from typing import Literal, Protocol

from pydantic import Field

from .admission import Admission, Denied, RunScope
from .contracts import Record


class Entry(Record):
    """One regular Git blob supplied by a trusted snapshot reader."""

    path: str
    mode: Literal["100644", "100755"]
    content: bytes = Field(repr=False, exclude=True)


class Snapshot(Record):
    scope: RunScope
    files: tuple[Entry, ...] = Field(min_length=1)


class Sandbox(Record):
    """Required properties of the trusted runner, independently checked at integration."""

    available: bool
    network: Literal["none"]
    disposable: bool
    writable_source: bool
    host_fallback: bool
    non_root: bool
    drop_all_caps: bool
    no_new_privileges: bool


class Budget(Record):
    max_files: int = Field(gt=0)
    max_bytes: int = Field(gt=0)
    timeout_seconds: int = Field(gt=0)
    max_output_bytes: int = Field(gt=0)
    memory_mb: int = Field(gt=0)
    cpu_count: int = Field(gt=0)
    max_pids: int = Field(gt=0)


class Runner(Protocol):
    async def inspect(self) -> Sandbox: ...

    async def run(self, snapshot: Snapshot, budget: Budget) -> int:
        """Run a fixed suite. Finish teardown on cancellation before returning."""
        ...


def validate_snapshot(snapshot: Snapshot, budget: Budget) -> None:
    """Validate a portable, unambiguous file tree without traversing the host."""
    if len(snapshot.files) > budget.max_files:
        raise Denied("file_limit")
    files: set[str] = set()
    directories: set[str] = set()
    size = 0
    for entry in snapshot.files:
        size += len(entry.content)
        if size > budget.max_bytes:
            raise Denied("byte_limit")
        parts = entry.path.split("/")
        if len(parts) > 64 or len(entry.path) > 4096:
            raise Denied("unsafe_path")
        for part in parts:
            if (
                not part or part.endswith((" ", "."))
                or part.casefold() in {".git", "git~1", ".env"}
                or PureWindowsPath(part).is_reserved()
                or any(ord(ch) < 32 or ch in '\\:*?"<>|' for ch in part)
            ):
                raise Denied("unsafe_path")
        key = entry.path.casefold()
        parents = {key[:i] for i, ch in enumerate(key) if ch == "/"}
        if key in files or key in directories or parents.intersection(files):
            raise Denied("path_collision")
        directories.update(parents)
        files.add(key)


async def run_isolated(
    admission: Admission, scope: RunScope, snapshot: Snapshot, runner: Runner, budget: Budget
) -> int:
    """A raw exit code is evidence of execution only, never a verification verdict."""
    remaining = (scope.deadline_at - admission.clock()).total_seconds()
    if remaining <= 0:
        raise Denied("expired")
    return await asyncio.wait_for(
        _execute(admission, scope, snapshot, runner, budget),
        min(remaining, budget.timeout_seconds),
    )


async def _execute(
    admission: Admission, scope: RunScope, snapshot: Snapshot, runner: Runner, budget: Budget
) -> int:
    async with admission.lease(scope) as lifetime:
        if snapshot.scope != scope:
            raise Denied("snapshot_mismatch")
        validate_snapshot(snapshot, budget)
        sandbox = await asyncio.wait_for(runner.inspect(), lifetime)
        if not isinstance(sandbox, Sandbox) or not sandbox.available:
            raise Denied("sandbox_unavailable")
        if (not sandbox.disposable or sandbox.writable_source or sandbox.host_fallback
                or not sandbox.non_root or not sandbox.drop_all_caps
                or not sandbox.no_new_privileges or sandbox.network != "none"):
            raise Denied("unsafe_sandbox")
        remaining = await admission.recheck(scope)
        code = await asyncio.wait_for(runner.run(snapshot, budget), remaining)
        await admission.recheck(scope)
        if type(code) is not int:
            raise Denied("invalid_exit_code")
        return code
