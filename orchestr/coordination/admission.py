"""Local policy for a single repository run. No credentials or session storage."""
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from threading import Lock
from typing import Literal

from pydantic import Field

from .contracts import Id, Record, UTC


class Denied(PermissionError):
    """A stable reason code, without private repository or session details."""


class RunScope(Record):
    """Bound by the controller after RunCreate validation and revision pinning."""

    run_id: Id
    owner_id: Id
    repo_url: Id
    ref: Id
    base_sha: Id
    deadline_at: UTC


class Authority(Record):
    """Fresh trusted lookup result, never supplied by the browser or a model."""

    scope: RunScope
    identity: Literal["guest", "demo", "github"]
    # Public, unique login identifier for anonymous users, never a cookie.
    subject_id: Id
    access: Literal["public", "actor", "fixture"]
    expires_at: UTC
    revoked: bool = False
    cancelled: bool = False

    @property
    def owner_id(self) -> str:
        if self.identity == "github":
            return self.subject_id
        return f"{self.identity}:{self.subject_id}"


class Limits(Record):
    per_owner: int = Field(gt=0)
    total: int = Field(gt=0)


class Admission:
    """Process-local concurrency model. A durable atomic claim is required in queue mode."""

    def __init__(
        self,
        lookup: Callable[[str], Awaitable[Authority | None]],
        limits: Limits,
        demo_url: str,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        self.lookup = lookup
        self.limits = limits
        self.demo_url = demo_url
        self.clock = clock
        self._active: dict[str, RunScope] = {}
        self._evicting: set[str] = set()
        self._lock = Lock()

    async def recheck(self, scope: RunScope) -> float:
        """Return the shorter remaining lifetime of the session and the run."""
        try:
            auth = await self.lookup(scope.run_id)
        except Exception:
            raise Denied("authority_unavailable") from None
        if not isinstance(auth, Authority) or auth.revoked or auth.cancelled:
            raise Denied("inactive")
        if auth.scope != scope or auth.owner_id != scope.owner_id:
            raise Denied("scope_mismatch")
        remaining = (min(auth.expires_at, scope.deadline_at) - self.clock()).total_seconds()
        if remaining <= 0:
            raise Denied("expired")
        if auth.identity == "demo":
            if auth.access != "fixture" or scope.repo_url != self.demo_url:
                raise Denied("fixture_only")
        elif auth.access == "fixture" or (auth.identity == "guest" and auth.access != "public"):
            raise Denied("repository_access")
        return remaining

    @asynccontextmanager
    async def lease(self, scope: RunScope) -> AsyncIterator[float]:
        remaining = await self.recheck(scope)
        with self._lock:
            if scope.run_id in self._active or scope.run_id in self._evicting:
                raise Denied("workspace_busy")
            owned = sum(item.owner_id == scope.owner_id for item in self._active.values())
            if owned >= self.limits.per_owner or len(self._active) >= self.limits.total:
                raise Denied("quota")
            self._active[scope.run_id] = scope
        try:
            yield remaining
        finally:
            with self._lock:
                del self._active[scope.run_id]

    @contextmanager
    def eviction(self, run_id: str) -> Iterator[None]:
        """Reserve a trusted cleanup candidate. Does not resolve paths or delete files."""
        with self._lock:
            if run_id in self._active or run_id in self._evicting:
                raise Denied("workspace_busy")
            self._evicting.add(run_id)
        try:
            yield
        finally:
            with self._lock:
                self._evicting.remove(run_id)
