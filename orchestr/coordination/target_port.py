"""Worker-only S08 port. No transport, model-supplied arguments or execution."""
import time
from hashlib import sha256
from typing import Literal, Protocol

from pydantic import Field

from .contracts import Id, Observation, Record
from .evidence import Digest, Scope
from .repository_port import RepositoryPort
from .state import Frame

Operation = Literal["os_info", "services_list"]


class Selection(Record):
    scope: Scope
    binding: Digest
    target_id: Id
    revision: int = Field(ge=1)
    mode: Literal["read_only"]
    operations: tuple[Operation, ...] = Field(min_length=1, max_length=2)
    steps: int = Field(default=12, ge=1, le=12)
    loops: int = Field(default=3, ge=0, le=3)

    @property
    def pin(self):
        return self.scope.opaque_id("inspection", self.model_dump_json())


class Request(Record):
    id: Digest
    selection: Selection
    operation: Operation
    issued: float
    expires: float


class Reply(Record):
    request: Request
    observations: tuple[Observation, ...] = Field(max_length=64)

    @property
    def pin(self):
        return sha256(self.model_dump_json().encode()).hexdigest()


class Broker(Protocol):
    async def authorized(self, selection: Selection, operation: Operation) -> bool: ...
    async def once(self, request: Request) -> Reply:
        """Atomically claim ID and check consent at execution. Never retry ambiguous work."""
        ...
    async def accepted(self, selection: Selection, ids: tuple[str, ...]) -> tuple[Reply, ...]: ...
    async def accept(self, reply: Reply) -> bool:
        """Compare current policy and insert validated result atomically."""
        ...
    async def followup(self, replies: tuple[Reply, ...]) -> str | None: ...


class TargetPort(RepositoryPort):
    def __init__(self, pipeline, repository, *, scope: Scope, selected: Selection | None,
                 broker: Broker, clock=time.time):
        super().__init__(pipeline, repository)
        if scope.run_id != pipeline.run_id or (selected and selected.scope != scope):
            raise PermissionError("foreign selection")
        self.selected, self.broker, self.clock = selected, broker, clock

    async def active(self, f: Frame, op: Operation):
        s = self.selected
        return (s is not None and s.binding == f.binding and s.pin == f.target_pin
                and op in s.operations and await self.guard(f) is True
                and await self.broker.authorized(s, op) is True and self.clock() < f.deadline)

    async def records(self, f):
        if not f.requests:
            return ()
        rows = await self.broker.accepted(self.selected, tuple(f.requests))
        if ([row.request.id for row in rows] != f.requests
                or [row.pin for row in rows] != f.reply_pins
                or any(row.request.selection != self.selected for row in rows)):
            raise ValueError("foreign request history")
        return rows
