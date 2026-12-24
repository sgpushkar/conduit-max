import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional
from pydantic import BaseModel, Field, computed_field, field_validator, model_validator
from app.security.validation import validate_repo_url, validate_ref


class RunState(str, Enum):
    queued = "queued"
    cloning = "cloning"
    scanning = "scanning"
    patching = "patching"
    reviewing = "reviewing"
    testing = "testing"
    completed = "completed"
    failed = "failed"
    rejected = "rejected"
    cancelled = "cancelled"
    awaiting_approval = "awaiting_approval"


TERMINAL = {RunState.completed, RunState.failed, RunState.rejected, RunState.cancelled}
_T = {RunState.completed, RunState.failed, RunState.rejected, RunState.cancelled}
_X = {RunState.failed, RunState.cancelled}
ALLOWED = {
    RunState.queued: {RunState.cloning, RunState.scanning} | _X,
    RunState.cloning: {RunState.scanning} | _X,
    RunState.scanning: {RunState.patching, RunState.completed} | _X,
    RunState.patching: {RunState.patching, RunState.reviewing, RunState.awaiting_approval, RunState.completed} | _X,
    RunState.reviewing: {RunState.patching, RunState.testing, RunState.rejected, RunState.completed,
                         RunState.awaiting_approval} | _X,
    RunState.testing: {RunState.patching, RunState.awaiting_approval, RunState.completed} | _X,
    RunState.awaiting_approval: {RunState.completed, RunState.rejected} | _X,
    **{t: set() for t in _T},
}


TEST_FILES = ("/test/", "/tests/", ".test.", ".spec.", "/test_", "_test.")
# Semgrep only accepts a CSRF package here, and the Coder may not add packages. Asking anyway produced fake middleware.
NEEDS_PACKAGE = "express-check-csurf-middleware-usage"


class Finding(BaseModel):
    id: str
    rule: str
    severity: Literal["critical", "high", "medium", "low", "info"]
    file: str
    line: int = 0
    message: str
    evidence: str = ""

    @computed_field
    @property
    def manual(self) -> str:
        """Why no patch from CONDUIT can clear this finding, or "" if one can."""
        if any(marker in "/" + self.file.lower() for marker in TEST_FILES):
            return "it is in a test file, and CONDUIT does not edit existing tests"
        if self.rule.endswith(NEEDS_PACKAGE):
            return "it may need a CSRF package, and CONDUIT does not add packages"
        return ""


class ScanResult(BaseModel):
    status: Literal["ok", "unavailable", "failed"]
    tool: str = "semgrep"
    findings: list[Finding] = []
    unparsed: list[str] = []  # files Semgrep could not fully read
    skipped: list[str] = Field(default=[], exclude=True)  # source files Semgrep left out; may be long, so not stored
    note: str = ""


class FileChange(BaseModel):
    file: str
    before: str = ""
    after: str = ""


class Patch(BaseModel):
    status: Literal["ok", "unavailable", "failed"]
    diff: str = ""
    explanation: str = ""
    note: str = ""
    model: str = ""
    changes: list[FileChange] = []


class PatchAttempt(BaseModel):
    attempt: int
    diff: str = ""
    explanation: str = ""
    files: list[str] = []
    changes: list[FileChange] = []
    review_verdict: Optional[str] = None
    review_summary: str = ""
    tests_passed: Optional[bool] = None


class Review(BaseModel):
    status: Literal["ok", "unavailable", "failed"]
    verdict: Optional[Literal["approved", "changes_requested", "rejected"]] = None
    approved: Optional[bool] = None

    @model_validator(mode="after")
    def _sync(self):
        if self.verdict is None and self.approved is not None:
            self.verdict = "approved" if self.approved else "rejected"
        self.approved = None if self.verdict is None else self.verdict == "approved"
        return self
    issues: list[str] = []
    summary: str = ""
    model: str = ""


class CheckResult(BaseModel):
    name: str
    command: str = ""
    status: Literal["passed", "failed", "skipped", "unavailable"]
    exit_code: Optional[int] = None
    output: str = ""
    known_failures: int = 0  # tests that already failed before the patch


class TestReport(BaseModel):
    __test__ = False
    checks: list[CheckResult] = []
    remaining_findings: list[Finding] = []
    partial: bool = False  # fewer findings, nothing new, but not clean


class AttackOutcome(BaseModel):
    normal: Literal["works", "broken"]
    attack: Literal["breached", "blocked", "unknown"]
    observed: str = ""


class Attack(BaseModel):
    title: str
    kind: str
    file: str
    line: int = 0
    payload: str = ""
    code: str
    before: Optional[AttackOutcome] = None  # on the original code
    after: Optional[AttackOutcome] = None  # on the current patch


class AttackReport(BaseModel):
    status: Literal["ok", "unavailable"]
    note: str = ""
    attacks: list[Attack] = []  # only those that broke the original code


class StageEvent(BaseModel):
    state: RunState
    at: datetime
    note: str = ""


class RunCreate(BaseModel):
    target_id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    repo_url: str
    ref: Optional[str] = None
    auto_pr: bool = False  # pre-authorized automation; off by default
    generate_regression_test: bool = False

    @field_validator("repo_url")
    @classmethod
    def _url(cls, v):
        return validate_repo_url(v)

    @field_validator("ref")
    @classmethod
    def _ref(cls, v):
        return validate_ref(v) if v else v


class Run(BaseModel):
    target_id: str | None = None
    target_pin: str | None = None
    inventory: dict = Field(default_factory=lambda: {"status": "pending"})
    infrastructure: dict | None = None
    artifact_digest: str | None = None
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    repo_url: str
    ref: Optional[str] = None
    state: RunState = RunState.queued
    history: list[StageEvent] = []
    scan: Optional[ScanResult] = None
    patch: Optional[Patch] = None
    review: Optional[Review] = None
    tests: Optional[TestReport] = None
    attacks: Optional[AttackReport] = None
    verified: bool = False
    partial: bool = False  # some findings fixed and tested; never verified
    error: str = ""
    pr_url: Optional[str] = None
    user_id: str = "local"
    demo: bool = False
    base_sha: str = ""
    attempts: int = 0
    max_attempts: int = 6
    patch_history: list[PatchAttempt] = []
    files: list[str] = []
    local_path: Optional[str] = None
    branch: Optional[str] = None
    commit_sha: Optional[str] = None
    generate_regression_test: bool = False
    policy: dict = {"auto_pr": False, "actions": []}
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
