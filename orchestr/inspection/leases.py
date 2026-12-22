"""S06 · Atomic single-claim operation lease store.

Binds queued inspection operations to ``request_id``, ``run_id``, ``actor_id``,
``target_id``, ``policy_revision``, ``credential_version``, canonical argument digest,
``nonce``, ``expires_at``, and ``deadline_at``. Raw one-time claim tokens are returned
once at claim time and stored as SHA-256 hashes only.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, StrictBool

from inspection.policy import (
    MAX_TIMEOUT_SECONDS,
    NonEmptyStr,
    PosInt,
    UtcDatetime,
)

LeaseStatus = Literal[
    "queued",
    "claimed",
    "completed",
    "expired",
    "revoked",
    "cancelled",
    "rejected",
]


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def canonical_args_digest(args: dict[str, Any]) -> str:
    payload = json.dumps(args, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class OperationLease(BaseModel):
    """Sanitized lease projection (never contains raw claim tokens or token hashes)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lease_id: NonEmptyStr
    request_id: NonEmptyStr
    run_id: NonEmptyStr
    actor_id: NonEmptyStr
    target_id: NonEmptyStr
    operation_id: NonEmptyStr
    args_digest: NonEmptyStr
    validated_args: dict[str, Any]
    effective_allowed_fields: tuple[NonEmptyStr, ...]
    nonce: NonEmptyStr
    policy_revision: PosInt
    credential_version: PosInt
    expires_at: UtcDatetime
    deadline_at: UtcDatetime
    status: LeaseStatus
    claimed_at: Optional[UtcDatetime] = None
    lease_expires_at: Optional[UtcDatetime] = None
    completed_at: Optional[UtcDatetime] = None
    terminal_reason: Optional[NonEmptyStr] = None


class ClaimOutcome(BaseModel):
    """Result of an atomic poll/claim attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    reason_code: NonEmptyStr
    lease: Optional[OperationLease] = None
    claim_token: Optional[NonEmptyStr] = None


class EnqueueLeaseOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    reason_code: NonEmptyStr
    lease: Optional[OperationLease] = None


class CompleteLeaseOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    reason_code: NonEmptyStr
    lease: Optional[OperationLease] = None


@dataclass
class _LeaseEntry:
    lease_id: str
    request_id: str
    run_id: str
    actor_id: str
    target_id: str
    operation_id: str
    args_digest: str
    validated_args: dict[str, Any]
    effective_allowed_fields: tuple[str, ...]
    nonce: str
    policy_revision: int
    credential_version: int
    expires_at: datetime
    deadline_at: datetime
    status: LeaseStatus = "queued"
    claimed_at: Optional[datetime] = None
    claim_token_hash: Optional[str] = None
    lease_expires_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    terminal_reason: Optional[str] = None

    def to_view(self) -> OperationLease:
        return OperationLease(
            lease_id=self.lease_id,
            request_id=self.request_id,
            run_id=self.run_id,
            actor_id=self.actor_id,
            target_id=self.target_id,
            operation_id=self.operation_id,
            args_digest=self.args_digest,
            validated_args=dict(self.validated_args),
            effective_allowed_fields=self.effective_allowed_fields,
            nonce=self.nonce,
            policy_revision=self.policy_revision,
            credential_version=self.credential_version,
            expires_at=self.expires_at,
            deadline_at=self.deadline_at,
            status=self.status,
            claimed_at=self.claimed_at,
            lease_expires_at=self.lease_expires_at,
            completed_at=self.completed_at,
            terminal_reason=self.terminal_reason,
        )


class LeaseStore:
    """Concurrency-safe single-claim operation lease store."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._entries: dict[str, _LeaseEntry] = {}
        self._order: list[str] = []
        self._request_to_lease: dict[str, str] = {}
        self._used_nonces: set[tuple[str, str]] = set()

    async def enqueue(
        self,
        *,
        request_id: str,
        run_id: str,
        actor_id: str,
        target_id: str,
        operation_id: str,
        validated_args: dict[str, Any],
        effective_allowed_fields: tuple[str, ...],
        nonce: str,
        policy_revision: int,
        credential_version: int,
        expires_at: datetime,
        deadline_at: datetime,
    ) -> EnqueueLeaseOutcome:
        async with self._lock:
            digest = canonical_args_digest(validated_args)
            existing_id = self._request_to_lease.get(request_id)
            if existing_id is not None:
                existing = self._entries[existing_id]
                code = "request_id_conflict" if existing.args_digest != digest else "replay_detected"
                return EnqueueLeaseOutcome(ok=False, reason_code=code)
            if (target_id, nonce) in self._used_nonces:
                return EnqueueLeaseOutcome(ok=False, reason_code="replay_detected")

            lease_id = f"lease-{secrets.token_hex(8)}"
            entry = _LeaseEntry(
                lease_id=lease_id,
                request_id=request_id,
                run_id=run_id,
                actor_id=actor_id,
                target_id=target_id,
                operation_id=operation_id,
                args_digest=digest,
                validated_args=dict(validated_args),
                effective_allowed_fields=effective_allowed_fields,
                nonce=nonce,
                policy_revision=policy_revision,
                credential_version=credential_version,
                expires_at=expires_at,
                deadline_at=deadline_at,
            )
            self._entries[lease_id] = entry
            self._order.append(lease_id)
            self._request_to_lease[request_id] = lease_id
            self._used_nonces.add((target_id, nonce))
            return EnqueueLeaseOutcome(ok=True, reason_code="queued", lease=entry.to_view())

    async def claim_next(
        self,
        *,
        target_id: str,
        now: datetime,
        credential_version: int,
        policy_revision: int,
        is_run_cancelled: Callable[[str], bool],
        max_lease_seconds: int = MAX_TIMEOUT_SECONDS,
    ) -> ClaimOutcome:
        if max_lease_seconds <= 0:
            raise ValueError("max_lease_seconds must be positive.")
        async with self._lock:
            for lease_id in self._order:
                entry = self._entries[lease_id]
                if entry.target_id != target_id:
                    continue
                if entry.status == "claimed":
                    if (
                        entry.lease_expires_at is not None
                        and now >= entry.lease_expires_at
                    ) or now >= entry.expires_at or now >= entry.deadline_at:
                        entry.status = "expired"
                        entry.claim_token_hash = None
                        entry.terminal_reason = "lease_expired"
                    continue
                if entry.status != "queued":
                    continue
                if is_run_cancelled(entry.run_id):
                    entry.status = "cancelled"
                    entry.terminal_reason = "run_cancelled"
                    continue
                if now >= entry.expires_at or now >= entry.deadline_at:
                    entry.status = "expired"
                    entry.terminal_reason = "expired_before_claim"
                    continue
                if (
                    entry.credential_version != credential_version
                    or entry.policy_revision != policy_revision
                ):
                    entry.status = "revoked"
                    entry.terminal_reason = "stale_revision_or_credential"
                    continue

                claim_token = secrets.token_urlsafe(24)
                entry.status = "claimed"
                entry.claimed_at = now
                entry.claim_token_hash = _hash_token(claim_token)
                entry.lease_expires_at = min(
                    now + timedelta(seconds=max_lease_seconds),
                    entry.expires_at,
                    entry.deadline_at,
                )
                return ClaimOutcome(
                    ok=True,
                    reason_code="claimed",
                    lease=entry.to_view(),
                    claim_token=claim_token,
                )

            return ClaimOutcome(ok=False, reason_code="no_lease_available")

    async def complete_lease(
        self,
        *,
        lease_id: str,
        target_id: str,
        claim_token: str,
        now: datetime,
        credential_version: int,
        policy_revision: int,
        is_run_cancelled: Callable[[str], bool],
    ) -> CompleteLeaseOutcome:
        async with self._lock:
            entry = self._entries.get(lease_id)
            if entry is None or entry.target_id != target_id:
                return CompleteLeaseOutcome(ok=False, reason_code="lease_not_found")
            if entry.status != "claimed":
                return CompleteLeaseOutcome(
                    ok=False,
                    reason_code=f"lease_{entry.status}",
                    lease=entry.to_view(),
                )
            if (
                not claim_token
                or entry.claim_token_hash is None
                or not hmac.compare_digest(_hash_token(claim_token), entry.claim_token_hash)
            ):
                return CompleteLeaseOutcome(ok=False, reason_code="invalid_claim_token")
            if is_run_cancelled(entry.run_id):
                entry.status = "cancelled"
                entry.claim_token_hash = None
                entry.terminal_reason = "run_cancelled"
                return CompleteLeaseOutcome(ok=False, reason_code="cancelled", lease=entry.to_view())
            if (
                (entry.lease_expires_at is not None and now >= entry.lease_expires_at)
                or now >= entry.expires_at
                or now >= entry.deadline_at
            ):
                entry.status = "expired"
                entry.claim_token_hash = None
                entry.terminal_reason = "lease_expired"
                return CompleteLeaseOutcome(ok=False, reason_code="lease_expired", lease=entry.to_view())
            if entry.credential_version != credential_version:
                entry.status = "revoked"
                entry.claim_token_hash = None
                entry.terminal_reason = "credential_rotated"
                return CompleteLeaseOutcome(ok=False, reason_code="credential_rotated", lease=entry.to_view())
            if entry.policy_revision != policy_revision:
                entry.status = "revoked"
                entry.claim_token_hash = None
                entry.terminal_reason = "policy_revision_mismatch"
                return CompleteLeaseOutcome(
                    ok=False,
                    reason_code="policy_revision_mismatch",
                    lease=entry.to_view(),
                )

            entry.status = "completed"
            entry.claim_token_hash = None
            entry.completed_at = now
            entry.terminal_reason = "completed"
            return CompleteLeaseOutcome(ok=True, reason_code="completed", lease=entry.to_view())

    async def revoke_target_leases(self, target_id: str, *, reason: str = "target_revoked") -> int:
        async with self._lock:
            count = 0
            for entry in self._entries.values():
                if entry.target_id == target_id and entry.status in ("queued", "claimed"):
                    entry.status = "revoked"
                    entry.claim_token_hash = None
                    entry.terminal_reason = reason
                    count += 1
            return count

    async def cancel_run_leases(self, run_id: str, *, reason: str = "run_cancelled") -> int:
        async with self._lock:
            count = 0
            for entry in self._entries.values():
                if entry.run_id == run_id and entry.status in ("queued", "claimed"):
                    entry.status = "cancelled"
                    entry.claim_token_hash = None
                    entry.terminal_reason = reason
                    count += 1
            return count

    def get_lease(self, lease_id: str) -> Optional[OperationLease]:
        entry = self._entries.get(lease_id)
        return entry.to_view() if entry is not None else None
