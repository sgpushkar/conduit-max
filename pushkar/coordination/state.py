"""Primitive checkpoint channels. Provider data stays behind the run-scoped port."""
from typing import Annotated, Literal, TypedDict

from pydantic import Field

from .contracts import Record
from .evidence import Digest
from .projections import State


class Frame(Record):
    version: Literal["1.0.0"] = "1.0.0"
    binding: Digest
    base: str = Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")
    deadline: float = Field(gt=0, allow_inf_nan=False)
    budget: int = Field(ge=1, le=12)
    attempt: int = Field(default=0, ge=0, le=12)
    state: State = "queued"
    digest: Digest | None = None
    review_pin: Digest | None = None
    repository_required: bool = False
    baseline_pin: Digest | None = None
    target_pin: Digest | None = None
    pending: Literal["os_info", "services_list"] | None = None
    has_findings: bool = False
    steps: int = Field(default=0, ge=0, le=12)
    loops: int = Field(default=0, ge=0, le=3)
    requests: list[Digest] = Field(default_factory=list, max_length=12)
    reply_pins: list[Digest] = Field(default_factory=list, max_length=12)
    gap: Literal["step_limit", "loop_limit", "duplicate", "denied", "timeout",
                 "disconnected", "no_progress"] | None = None
    previous: Digest | None = None
    seen: list[Digest] = Field(default_factory=list, max_length=12)
    route: Literal["clone", "analyze", "scan", "inspect", "correlate", "patch", "restore", "review", "test", "approval",
                   "end"] = "clone"


def unique(left: list[str], right: list[str]) -> list[str]:
    return list(dict.fromkeys(left + right))


class Flow(TypedDict):
    frame: dict
    trace: Annotated[list[str], unique]
