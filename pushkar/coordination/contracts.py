"""Strict 1.0.0 projections for C1–C4. No dispatch or delivery authority."""
from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def _utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("UTC timestamp required")
    return value


UTC = Annotated[datetime, AfterValidator(_utc)]
Id = Annotated[str, Field(min_length=1, pattern=r"^\S+$")]
Agent = Literal["repo_analyzer", "scanner", "inspector", "infra_analyzer",
                "coder", "reviewer", "tester"]
CheckStatus = Literal["passed", "failed", "skipped", "not_performed", "inconclusive"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Message(Record):
    schema_version: Literal["1.0.0"]
    run_id: Id


class Coverage(Record):
    domain: Id
    tool: Id
    status: Literal["completed", "incomplete", "unavailable", "failed", "skipped"]
    version: Id | None = None
    expected_count: int | None = Field(None, ge=0)
    inspected_count: int | None = Field(None, ge=0)
    reason: str | None = None
    ruleset_id: Id | None = None

    @model_validator(mode="after")
    def validate_coverage(self):
        if self.status != "completed" and not (self.reason or "").strip():
            raise ValueError("coverage gaps require a reason")
        if self.status == "completed" and self.expected_count is not None:
            if self.inspected_count != self.expected_count:
                raise ValueError("incomplete coverage cannot be marked completed")
        return self


class EvidenceRef(Record):
    id: Id
    source_agent: Agent
    source_type: Id
    ref_id: Id
    captured_at: UTC
    excerpt_redacted: str
    limitations: tuple[str, ...]
    target_id: Id | None = None
    base_sha: Id | None = None
    artifact_digest: Id | None = None


class Observation(Record):
    id: Id
    target_id: Id
    domain: Literal["os_services"]
    summary: str
    facts: dict[Literal["os_family"], Literal["linux"]]
    evidence_refs: tuple[EvidenceRef, ...] = Field(min_length=1)
    limitations: tuple[str, ...]


class Review(Record):
    artifact_digest: Id
    finding_ids: tuple[Id, ...] = Field(min_length=1)
    verdict: Literal["approved", "changes_requested", "rejected"]
    issues: tuple[str, ...]
    summary_redacted: str


class Check(Record):
    id: Id
    finding_ids: tuple[Id, ...]
    proposal_ids: tuple[Id, ...]
    artifact_digest: Id
    required: bool
    applicable: bool
    status: CheckStatus
    reason: str | None = None
    evidence_refs: tuple[EvidenceRef, ...]

    @model_validator(mode="after")
    def validate_result(self):
        if self.status != "passed" and not (self.reason or "").strip():
            raise ValueError("non-pass requires a reason")
        if self.status == "passed" and (
            not self.applicable or not self.evidence_refs
            or any(ref.artifact_digest != self.artifact_digest for ref in self.evidence_refs)
        ):
            raise ValueError("pass requires applicable, candidate-bound evidence")
        return self


class Event(Message):
    seq: int = Field(ge=1)
    at: UTC
    type: Literal["transition", "cancellation"]
    state: Literal["queued", "cloning", "scanning_app", "cancelled"]
    summary_redacted: str


class Inspection(Message):
    """Synthetic projection of an empty repository scan with optional inspection."""

    repo_id: Id
    target_id: Id | None = None
    mode: Literal["read_only"] | None = None
    findings: tuple[()]  # C1 and C2 both require zero code findings.
    coverage: tuple[Coverage, ...] = Field(min_length=1)
    observations: tuple[Observation, ...]

    @model_validator(mode="after")
    def validate_scope(self):
        if (self.target_id is None) != (self.mode is None):
            raise ValueError("target selection and read_only mode must coincide")
        for observation in self.observations:
            if observation.target_id != self.target_id:
                raise ValueError("foreign target observation")
            if any(ref.target_id != self.target_id for ref in observation.evidence_refs):
                raise ValueError("foreign target evidence")
        return self


class Candidate(Message):
    finding_id: Id
    artifact_digest: Id
    required_check_ids: tuple[Id, ...] = Field(min_length=1)
    review: Review
    checks: tuple[Check, ...]

    @model_validator(mode="after")
    def validate_bindings(self):
        if len(set(self.required_check_ids)) != len(self.required_check_ids):
            raise ValueError("duplicate required check ID")
        for result in (self.review, *self.checks):
            if result.artifact_digest != self.artifact_digest or self.finding_id not in result.finding_ids:
                raise ValueError("foreign review or check")
        return self

    def blockers(self) -> list[str]:
        """Report missing or unusable evidence. Never issue a delivery decision."""
        missing = []
        for key in self.required_check_ids:
            matches = [check for check in self.checks if check.id == key]
            if len(matches) != 1 or not matches[0].required or matches[0].status != "passed":
                missing.append(key)
        if self.review.verdict != "approved":
            missing.append("review")
        return missing


class Replay(Message):
    received: tuple[Event, ...]
    history: tuple[Event, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_history(self):
        if any(event.run_id != self.run_id for event in (*self.received, *self.history)):
            raise ValueError("foreign run event")
        for seq, event in enumerate(self.history, 1):
            if event.seq != seq:
                raise ValueError("authoritative history must be contiguous")
            if event.state == "cancelled" and seq != len(self.history):
                raise ValueError("work after cancellation")
        for event in self.received:
            if event.seq > len(self.history) or self.history[event.seq - 1] != event:
                raise ValueError("event conflicts with authoritative history")
        return self
