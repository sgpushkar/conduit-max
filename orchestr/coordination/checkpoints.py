"""Worker-only checkpoint lifecycle. Never accept a thread or resume payload from HTTP."""
import asyncio
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Protocol

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import Field

from .builder import build, initial
from .contracts import Record
from .delivery import ProposalContent, bundle_digest
from .evidence import ArtifactRef, Scope, SealedPatch, open_patch
from .nodes import Port
from .state import Frame


def serializer():
    return JsonPlusSerializer(pickle_fallback=False, allowed_json_modules=(), allowed_msgpack_modules=())


def memory():
    return InMemorySaver(serde=serializer())


class Database(Record):
    """Operator-pinned direct endpoint. Runtime and migration roles must differ."""
    host: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}$")
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    runtime: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    migrator: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    ca_file: str = Field(min_length=1)


@asynccontextmanager
async def _postgres(db: Database, password: str, *, setup: bool):
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg import AsyncConnection
    from psycopg.rows import dict_row

    if db.runtime == db.migrator or not password:
        raise PermissionError("separate roles and credentials required")
    async with await AsyncConnection.connect(
        host=db.host, port=db.port, dbname=db.database, password=password,
        user=db.migrator if setup else db.runtime, sslmode="verify-full",
        sslrootcert=db.ca_file, connect_timeout=10, autocommit=True,
        prepare_threshold=0, row_factory=dict_row,
    ) as conn:
        yield AsyncPostgresSaver(conn, serde=serializer())


def postgres(db: Database, password: str):
    return _postgres(db, password, setup=False)


async def provision(db: Database, password: str):
    async with _postgres(db, password, setup=True) as saver:
        await saver.setup()


class Pinned(Record):
    ref: ArtifactRef
    sealed: SealedPatch
    proposals: tuple[ProposalContent, ...]
    tree: str = Field(min_length=1)


class Worker(Port, Protocol):
    async def base_tree(self, scope: Scope, base: str) -> str: ...
    async def resolve(self, scope: Scope, digest: str) -> Pinned: ...
    def decrypt(self, ciphertext: str) -> str: ...
    async def rebuild(self, scope: Scope, base: str, patch: bytes | None) -> tuple[str, str]:
        """Return observed HEAD and tree from a fresh isolated workspace."""
        ...


class Recovery:
    def __init__(self, scope: Scope, policy_revision: int, start: Frame, worker: Worker,
                 saver, *, clock=time.time, pause_after=None):
        if type(policy_revision) is not int or policy_revision < 0:
            raise ValueError("invalid policy revision")
        thread = scope.opaque_id("graph", start.version)
        if worker.run_id != scope.run_id or start.binding != scope.opaque_id(thread, str(policy_revision)):
            raise PermissionError("wrong run or policy")
        self.scope, self.worker, self.clock = scope, worker, clock
        self.config = {"configurable": {"thread_id": thread}}
        self.start = initial(start)
        self.graph = build(worker, saver, clock=clock, pause_after=pause_after)

    async def _check(self, f):
        if self.clock() >= f.deadline or not await self.worker.guard(f):
            raise PermissionError("inactive claim or expired run")

    async def begin(self):
        await self._check(Frame.model_validate(self.start["frame"]))
        if (await self.graph.aget_state(self.config)).values:
            raise PermissionError("thread already initialized")
        return await self.graph.ainvoke(self.start, self.config, durability="sync")

    async def _restore(self, f):
        # After a failed edit the restore node itself checks the previous tree.
        digest = f.previous if f.route == "restore" else f.digest
        patch = tree = None
        if digest:
            pin = await self.worker.resolve(self.scope, digest)
            await self._check(f)
            patch = open_patch(self.scope, pin.sealed, pin.ref,
                               datetime.fromtimestamp(self.clock(), timezone.utc), self.worker.decrypt)
            if bundle_digest(patch, pin.proposals) != digest:
                raise PermissionError("artifact bundle mismatch")
            tree = pin.tree
        elif f.route in ("review", "test", "approval"):
            raise PermissionError("missing candidate")
        else:
            tree = await self.worker.base_tree(self.scope, f.base)
        await self._check(f)
        head, actual = await self.worker.rebuild(self.scope, f.base, patch)
        if head != f.base or not actual or actual != tree:
            raise PermissionError("workspace mismatch")

    async def resume(self):
        await self._check(Frame.model_validate(self.start["frame"]))
        snapshot = await self.graph.aget_state(self.config)
        if not snapshot.values or not snapshot.next:
            raise PermissionError("no pending work")
        f = Frame.model_validate(snapshot.values["frame"])
        if (snapshot.next != (f.route,) or f.attempt > f.budget or
                any(getattr(f, k) != self.start["frame"][k]
                    for k in ("binding", "base", "version", "deadline", "budget"))):
            raise PermissionError("stale checkpoint")
        await self._check(f)
        if f.route != "clone":
            await asyncio.wait_for(self._restore(f), f.deadline - self.clock())
        await self._check(f)
        return await self.graph.ainvoke(None, self.config, durability="sync")
