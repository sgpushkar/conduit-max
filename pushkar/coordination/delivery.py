"""Independent P05 approval policy. All workspace and provider effects are injected."""
import asyncio
import base64
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import Field, model_validator

from .admission import Admission, RunScope
from .contracts import Candidate, EvidenceRef, Id, Record, UTC
from .evidence import ArtifactRef, Digest, Scope, SealedPatch, open_patch
from .verdict import Requirements, Results, evaluate


class Conflict(Exception):
    """Both approval routes map stale or conflicting requests to HTTP 409."""


class ProposalContent(Record):
    """Immutable proposal content only. Status and derived bundle digest are excluded."""

    id: Id
    kind: Literal["repo_patch", "host_instruction"]
    finding_ids: tuple[Id, ...] = Field(min_length=1)
    evidence_refs: tuple[EvidenceRef, ...] = Field(min_length=1)
    component: str
    change_redacted: str
    pre_checks: tuple[str, ...]
    impact: str
    risk: str
    rollback: tuple[str, ...]
    manual_verification: tuple[str, ...]


def bundle_digest(patch: bytes, proposals: tuple[ProposalContent, ...]) -> str:
    """Versioned encoding preserves patch bytes, newline style and proposal order."""
    payload = {
        "version": 1,
        "patch_base64": base64.b64encode(patch).decode("ascii"),
        "proposals": [p.model_dump(mode="json", exclude_none=True) for p in proposals],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class Approval(Record):
    confirm: bool
    action: Literal["local", "discard", "branch", "pr"]
    commit_sha: Id
    diff_hash: Digest
    attempt: int = Field(gt=0)
    branch: Id | None = None

    @model_validator(mode="after")
    def check_destination(self):
        if not self.confirm:
            raise ValueError("explicit confirmation required")
        if self.action in ("branch", "pr"):
            branch = self.branch or ""
            if (not re.fullmatch(r"conduit/[A-Za-z0-9_/-][A-Za-z0-9_./-]{0,90}", branch)
                    or ".." in branch or any(
                        not part or part.startswith(".") or part.endswith((".", ".lock"))
                        for part in branch.split("/")
                    )):
                raise ValueError("invalid delivery branch")
        elif self.branch is not None:
            raise ValueError("local actions have no remote destination")
        return self


class Reviewed(Record):
    """Server-side record assembled from the current attempt, never request fields."""

    scope: RunScope
    attempt: int = Field(gt=0)
    artifact: ArtifactRef
    digest: Digest
    tree: Id
    expires_at: UTC
    finding_ids: tuple[Id, ...] = Field(min_length=1)
    proposals: tuple[ProposalContent, ...]


class Access(Record):
    actor_id: Id
    current: Reviewed
    pending: bool
    push_allowed: bool
    credential_owner: Id | None = None
    default_branch: Id | None = None
    remote_base: Id | None = None


class Proof(Record):
    attempt: int = Field(gt=0)
    plan: Requirements
    candidate: Candidate
    results: Results


def _verify(reviewed: Reviewed, proofs: tuple[Proof, ...], size: int) -> None:
    expected = set(reviewed.finding_ids)
    if (len(proofs) != len(expected) or len(expected) != len(reviewed.finding_ids)
            or {p.plan.finding_id for p in proofs} != expected):
        raise Conflict("missing or duplicate proof")
    for proof in proofs:
        plan = proof.plan
        if (proof.attempt != reviewed.attempt or plan.run_id != reviewed.scope.run_id
                or plan.base_sha != reviewed.scope.base_sha or plan.artifact_digest != reviewed.digest
                or plan.candidate_tree != reviewed.tree or proof.results.patch_bytes != size
                or evaluate(plan, proof.candidate, proof.results).outcome != "verified"):
            raise Conflict("verification incomplete")


class DeliveryPort(Protocol):
    async def access(self, scope: RunScope, remote: bool) -> Access:
        """Resolve current consent, attempt and actor-bound permissions."""
        ...

    async def reconstruct(self, scope: RunScope, patch: bytes) -> str:
        """Rebuild from pinned base in isolation and return the resulting Git tree ID."""
        ...

    async def ensure_effect(self, step: str, reviewed: Reviewed, approval: Approval) -> str:
        """Return a stable receipt. Reconcile ambiguous earlier effects before retry."""
        ...


@dataclass
class Journal:
    """One shared, process-local claim per run. Persist this at production integration."""

    intent: tuple[Reviewed, Approval] | None = None
    receipts: dict[str, str] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class Delivery:
    def __init__(self, admission: Admission, port: DeliveryPort, decrypt: Callable[[str], str]):
        self.admission = admission
        self.port = port
        self.decrypt = decrypt
        self.journals: dict[str, Journal] = {}

    async def _authorize(self, reviewed: Reviewed, request: Approval) -> None:
        scope = reviewed.scope
        remote = request.action in ("branch", "pr")
        await self.admission.recheck(scope)
        if remote and scope.owner_id.startswith(("demo:", "guest:")):
            raise PermissionError("remote delivery denied")
        access = await self.port.access(scope, remote)
        await self.admission.recheck(scope)
        if access.actor_id != scope.owner_id:
            raise PermissionError("foreign owner")
        if not access.pending or access.current != reviewed:
            raise Conflict("attempt changed")
        if self.admission.clock() >= min(reviewed.expires_at, reviewed.artifact.expires_at):
            raise Conflict("review expired")
        if remote:
            if (not access.push_allowed or access.credential_owner != scope.owner_id
                    or not access.default_branch
                    or request.branch in (scope.ref, access.default_branch)):
                raise PermissionError("remote delivery denied")
            if access.remote_base != scope.base_sha:
                raise Conflict("remote base changed")

    async def approve(self, route: str, request: Approval, reviewed: Reviewed,
                      sealed: SealedPatch, proofs: tuple[Proof, ...]) -> dict[str, str]:
        if route not in ("approve", "approval"):
            raise ValueError("unknown approval route")
        scope = reviewed.scope
        if (request.attempt != reviewed.attempt or request.commit_sha != scope.base_sha
                or request.diff_hash != reviewed.digest):
            raise Conflict("stale approval")
        journal = self.journals.setdefault(scope.run_id, Journal())
        async with journal.lock:
            await self._authorize(reviewed, request)
            if journal.intent is not None and journal.intent != (reviewed, request):
                raise Conflict("another delivery already claimed")
            owner = Scope(owner_id=scope.owner_id, run_id=scope.run_id)
            try:
                patch = open_patch(owner, sealed, reviewed.artifact, self.admission.clock(), self.decrypt)
            except PermissionError:
                raise Conflict("protected artifact changed or unavailable") from None
            if bundle_digest(patch, reviewed.proposals) != reviewed.digest:
                raise Conflict("reviewed content changed")
            if request.action != "discard":
                _verify(reviewed, proofs, len(patch))
                tree = await self.port.reconstruct(scope, patch)
                if tree != reviewed.tree:
                    raise Conflict("candidate tree changed")

            steps = {"local": ("local",), "discard": ("discard",),
                     "branch": ("push",), "pr": ("push", "pr")}[request.action]
            for step in steps:
                if step in journal.receipts:
                    continue
                await self._authorize(reviewed, request)
                journal.intent = (reviewed, request)
                receipt = await self.port.ensure_effect(step, reviewed, request)
                if not receipt:
                    raise Conflict("effect needs reconciliation")
                journal.receipts[step] = receipt
            return dict(journal.receipts)
