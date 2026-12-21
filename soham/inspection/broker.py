"""S06 · Control-plane broker with triple authorization checks and egress/DNS guards.

Coordinates ``EnrollmentRegistry``, ``LeaseStore``, ``RequestBindingLedger``, and S01's
``authorize_target_request``. Re-checks authority at **dispatch** (enqueue), **execution**
(claim_next), and **return** (submit_result). Revocation, disconnect, rotation, expiry,
or cancellation discards late payloads and prevents offline backlog execution.
"""

from __future__ import annotations

import ipaddress
import urllib.parse
from collections.abc import Sequence
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, StrictBool

from inspection.client import validate_control_plane_origin
from inspection.enrollment import EnrollmentRegistry
from inspection.leases import ClaimOutcome, LeaseStore, OperationLease
from inspection.policy import (
    MAX_TIMEOUT_SECONDS,
    ActorContext,
    AgentInput,
    Clock,
    NonEmptyStr,
    NonNegInt,
    RequestBindingLedger,
    UtcDatetime,
    authorize_target_request,
)
from inspection.redactor import redact_text

_AWS_IPV6_METADATA = ipaddress.ip_address("fd00:ec2::254")
_REVOKE_BACKLOG_REASONS = frozenset(
    {"target_revoked", "consent_expired", "target_offline", "not_enrolled"}
)


class EgressCheckOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: StrictBool
    reason_code: NonEmptyStr


def check_redirect_allowed(status_code: int) -> EgressCheckOutcome:
    """Unconditionally block HTTP redirects on broker/agent boundaries."""
    if 300 <= status_code < 400:
        return EgressCheckOutcome(allowed=False, reason_code="redirect_denied")
    return EgressCheckOutcome(allowed=True, reason_code="no_redirect")


def validate_egress_destination(
    url: str,
    *,
    resolved_ips: Sequence[str],
    pinned_ips: Optional[frozenset[str]] = None,
) -> EgressCheckOutcome:
    """Deny unsafe origins, metadata/link-local/unspecified IPs, and unauthorized DNS changes."""
    parts = urllib.parse.urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else url
    try:
        validate_control_plane_origin(origin)
    except ValueError:
        return EgressCheckOutcome(allowed=False, reason_code="unsafe_destination")

    if parts.query or parts.fragment:
        return EgressCheckOutcome(allowed=False, reason_code="url_query_or_fragment_denied")

    if not resolved_ips:
        return EgressCheckOutcome(allowed=False, reason_code="dns_resolution_empty")

    normalized_ips: set[str] = set()
    for raw_ip in resolved_ips:
        try:
            addr = ipaddress.ip_address(raw_ip.strip())
        except ValueError:
            return EgressCheckOutcome(allowed=False, reason_code="invalid_resolved_ip")
        check = (
            addr.ipv4_mapped
            if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None
            else addr
        )
        if check.is_link_local or check.is_unspecified or check.is_multicast:
            return EgressCheckOutcome(allowed=False, reason_code="metadata_or_reserved_ip_denied")
        if isinstance(addr, ipaddress.IPv6Address) and addr == _AWS_IPV6_METADATA:
            return EgressCheckOutcome(allowed=False, reason_code="metadata_or_reserved_ip_denied")
        normalized_ips.add(str(addr))

    if pinned_ips is not None and not normalized_ips.issubset(pinned_ips):
        return EgressCheckOutcome(allowed=False, reason_code="dns_pin_mismatch")

    return EgressCheckOutcome(allowed=True, reason_code="allowed")


class BrokerAuditRecord(BaseModel):
    """Sanitized broker audit event (zero credentials, claim tokens, or raw payloads)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: UtcDatetime
    phase: Literal["dispatch", "claim", "return", "revoke", "rotate", "cancel"]
    request_id: NonEmptyStr
    run_id: NonEmptyStr
    target_id: NonEmptyStr
    operation_id: NonEmptyStr
    outcome: Literal["ok", "denied", "discarded"]
    reason_code: NonEmptyStr


class AcceptedResult(BaseModel):
    """Minimized, scrubbed result accepted by the broker after return re-authorization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: NonEmptyStr
    run_id: NonEmptyStr
    target_id: NonEmptyStr
    operation_id: NonEmptyStr
    completed_at: UtcDatetime
    redaction_count: NonNegInt = 0
    dropped_field_count: NonNegInt = 0
    data_redacted: Optional[dict[str, Any]] = None
    output_redacted: Optional[str] = None


class BrokerEnqueueOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    reason_code: NonEmptyStr
    lease: Optional[OperationLease] = None


class BrokerResultOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    accepted: StrictBool
    reason_code: NonEmptyStr
    result: Optional[AcceptedResult] = None


class AgentBroker:
    """In-memory broker enforcing dispatch/claim/return authorization and revocation."""

    def __init__(
        self,
        enrollment: EnrollmentRegistry,
        clock: Clock,
        *,
        leases: Optional[LeaseStore] = None,
        ledger: Optional[RequestBindingLedger] = None,
    ) -> None:
        self._enrollment = enrollment
        self._clock = clock
        self._leases = leases or LeaseStore()
        self._ledger = ledger or RequestBindingLedger()
        self._cancelled_runs: set[str] = set()
        self.audit_records: list[BrokerAuditRecord] = []
        self.accepted_results: dict[str, AcceptedResult] = {}

    def is_run_cancelled(self, run_id: str) -> bool:
        return run_id in self._cancelled_runs

    def _audit(
        self,
        *,
        phase: Literal["dispatch", "claim", "return", "revoke", "rotate", "cancel"],
        request_id: str,
        run_id: str,
        target_id: str,
        operation_id: str,
        outcome: Literal["ok", "denied", "discarded"],
        reason_code: str,
    ) -> None:
        self.audit_records.append(
            BrokerAuditRecord(
                at=self._clock.now(),
                phase=phase,
                request_id=request_id,
                run_id=run_id,
                target_id=target_id,
                operation_id=operation_id,
                outcome=outcome,
                reason_code=reason_code,
            )
        )

    async def enqueue(self, agent_input: AgentInput, actor: ActorContext) -> BrokerEnqueueOutcome:
        """Checkpoint 1 (dispatch): validate owner, consent, scope, binding, and replay."""
        target_id = agent_input.target_id
        if target_id is None:
            self._audit(
                phase="dispatch",
                request_id=agent_input.request_id,
                run_id=agent_input.run_id,
                target_id="none",
                operation_id=agent_input.operation.id,
                outcome="denied",
                reason_code="missing_target_selection",
            )
            return BrokerEnqueueOutcome(ok=False, reason_code="missing_target_selection")

        if self.is_run_cancelled(agent_input.run_id) or agent_input.cancellation.requested:
            self._audit(
                phase="dispatch",
                request_id=agent_input.request_id,
                run_id=agent_input.run_id,
                target_id=target_id,
                operation_id=agent_input.operation.id,
                outcome="denied",
                reason_code="cancelled",
            )
            return BrokerEnqueueOutcome(ok=False, reason_code="cancelled")

        target = self._enrollment.get_target_record(target_id)
        decision = authorize_target_request(
            agent_input, target, actor, self._clock, ledger=self._ledger
        )
        if not decision.allowed:
            self._audit(
                phase="dispatch",
                request_id=agent_input.request_id,
                run_id=agent_input.run_id,
                target_id=target_id,
                operation_id=agent_input.operation.id,
                outcome="denied",
                reason_code=decision.reason_code,
            )
            return BrokerEnqueueOutcome(ok=False, reason_code=decision.reason_code)

        view = self._enrollment.get_target_view(actor, target_id)
        if view is None or view.credential_version < 1:
            self._audit(
                phase="dispatch",
                request_id=agent_input.request_id,
                run_id=agent_input.run_id,
                target_id=target_id,
                operation_id=agent_input.operation.id,
                outcome="denied",
                reason_code="not_enrolled",
            )
            return BrokerEnqueueOutcome(ok=False, reason_code="not_enrolled")

        assert decision.validated_args is not None
        assert agent_input.operation.nonce is not None
        assert agent_input.operation.expires_at is not None

        enq = await self._leases.enqueue(
            request_id=agent_input.request_id,
            run_id=agent_input.run_id,
            actor_id=actor.actor_id,
            target_id=target_id,
            operation_id=agent_input.operation.id,
            validated_args=decision.validated_args,
            effective_allowed_fields=decision.effective_allowed_fields,
            nonce=agent_input.operation.nonce,
            policy_revision=agent_input.policy.revision,
            credential_version=view.credential_version,
            expires_at=agent_input.operation.expires_at,
            deadline_at=agent_input.deadline_at,
        )
        self._audit(
            phase="dispatch",
            request_id=agent_input.request_id,
            run_id=agent_input.run_id,
            target_id=target_id,
            operation_id=agent_input.operation.id,
            outcome="ok" if enq.ok else "denied",
            reason_code=enq.reason_code,
        )
        return BrokerEnqueueOutcome(ok=enq.ok, reason_code=enq.reason_code, lease=enq.lease)

    async def claim_next(
        self,
        target_id: str,
        machine_credential: str,
        *,
        max_lease_seconds: int = MAX_TIMEOUT_SECONDS,
    ) -> ClaimOutcome:
        """Checkpoint 2 (execution): re-check machine session and atomically claim at most once."""
        auth = self._enrollment.verify_machine_session(
            target_id, machine_credential, require_online=True
        )
        if not auth.ok:
            # Never let an attacker with a bogus credential clear a valid target's queue.
            if auth.reason_code in _REVOKE_BACKLOG_REASONS:
                await self._leases.revoke_target_leases(target_id, reason=auth.reason_code)
            self._audit(
                phase="claim",
                request_id="poll",
                run_id="poll",
                target_id=target_id,
                operation_id="poll",
                outcome="denied",
                reason_code=auth.reason_code,
            )
            return ClaimOutcome(ok=False, reason_code=auth.reason_code)

        target = self._enrollment.get_target_record(target_id)
        if target is None or target.scope.mode != "read_only" or not target.consent_active:
            await self._leases.revoke_target_leases(target_id, reason="policy_revoked")
            return ClaimOutcome(ok=False, reason_code="policy_revoked")

        claim = await self._leases.claim_next(
            target_id=target_id,
            now=self._clock.now(),
            credential_version=auth.credential_version,
            policy_revision=target.policy_revision,
            is_run_cancelled=self.is_run_cancelled,
            max_lease_seconds=max_lease_seconds,
        )
        if claim.ok and claim.lease is not None:
            self._audit(
                phase="claim",
                request_id=claim.lease.request_id,
                run_id=claim.lease.run_id,
                target_id=target_id,
                operation_id=claim.lease.operation_id,
                outcome="ok",
                reason_code="claimed",
            )
        return claim

    async def submit_result(
        self,
        target_id: str,
        machine_credential: str,
        *,
        lease_id: str,
        claim_token: str,
        data: Optional[dict[str, Any]] = None,
        output_text: Optional[str] = None,
    ) -> BrokerResultOutcome:
        """Checkpoint 3 (return): re-check session, revocation, expiry, and cancel before accepting."""
        lease = self._leases.get_lease(lease_id)
        req_id = lease.request_id if lease else lease_id
        run_id = lease.run_id if lease else "unknown"
        op_id = lease.operation_id if lease else "unknown"

        auth = self._enrollment.verify_machine_session(
            target_id, machine_credential, require_online=True
        )
        if not auth.ok:
            if auth.reason_code in _REVOKE_BACKLOG_REASONS:
                await self._leases.revoke_target_leases(target_id, reason=auth.reason_code)
            self._audit(
                phase="return",
                request_id=req_id,
                run_id=run_id,
                target_id=target_id,
                operation_id=op_id,
                outcome="discarded",
                reason_code=auth.reason_code,
            )
            return BrokerResultOutcome(ok=False, accepted=False, reason_code=auth.reason_code)

        target = self._enrollment.get_target_record(target_id)
        if target is None or target.scope.mode != "read_only" or not target.consent_active:
            await self._leases.revoke_target_leases(target_id, reason="policy_revoked")
            self._audit(
                phase="return",
                request_id=req_id,
                run_id=run_id,
                target_id=target_id,
                operation_id=op_id,
                outcome="discarded",
                reason_code="policy_revoked",
            )
            return BrokerResultOutcome(ok=False, accepted=False, reason_code="policy_revoked")

        completed = await self._leases.complete_lease(
            lease_id=lease_id,
            target_id=target_id,
            claim_token=claim_token,
            now=self._clock.now(),
            credential_version=auth.credential_version,
            policy_revision=target.policy_revision,
            is_run_cancelled=self.is_run_cancelled,
        )
        if not completed.ok or completed.lease is None:
            self._audit(
                phase="return",
                request_id=req_id,
                run_id=run_id,
                target_id=target_id,
                operation_id=op_id,
                outcome="discarded",
                reason_code=completed.reason_code,
            )
            return BrokerResultOutcome(ok=False, accepted=False, reason_code=completed.reason_code)

        # Defense-in-depth: minimize & redact again at broker return boundary.
        from inspection.redactor import redact_and_minimize

        total_redactions = 0
        dropped_count = 0
        clean_data: Optional[dict[str, Any]] = None
        clean_output: Optional[str] = None

        if data is not None:
            clean_data, data_red, dropped_count = redact_and_minimize(
                data, completed.lease.effective_allowed_fields
            )
            total_redactions += data_red
        if output_text is not None:
            clean_output, out_red = redact_text(output_text)
            total_redactions += out_red

        accepted = AcceptedResult(
            request_id=completed.lease.request_id,
            run_id=completed.lease.run_id,
            target_id=target_id,
            operation_id=completed.lease.operation_id,
            completed_at=self._clock.now(),
            redaction_count=total_redactions,
            dropped_field_count=dropped_count,
            data_redacted=clean_data,
            output_redacted=clean_output,
        )
        self.accepted_results[accepted.request_id] = accepted
        self._audit(
            phase="return",
            request_id=accepted.request_id,
            run_id=accepted.run_id,
            target_id=target_id,
            operation_id=accepted.operation_id,
            outcome="ok",
            reason_code="accepted",
        )
        return BrokerResultOutcome(ok=True, accepted=True, reason_code="accepted", result=accepted)

    async def revoke_target(self, actor: ActorContext, target_id: str) -> tuple[bool, str]:
        out = self._enrollment.revoke(actor, target_id)
        if out.ok:
            await self._leases.revoke_target_leases(target_id, reason="target_revoked")
            self._audit(
                phase="revoke",
                request_id="lifecycle",
                run_id="lifecycle",
                target_id=target_id,
                operation_id="revoke",
                outcome="ok",
                reason_code="target_revoked",
            )
        return out.ok, out.reason_code

    async def rotate_target_credential(self, actor: ActorContext, target_id: str):
        out = self._enrollment.rotate_machine_credential(actor, target_id)
        if out.ok:
            await self._leases.revoke_target_leases(target_id, reason="credential_rotated")
            self._audit(
                phase="rotate",
                request_id="lifecycle",
                run_id="lifecycle",
                target_id=target_id,
                operation_id="rotate",
                outcome="ok",
                reason_code="credential_rotated",
            )
        return out

    async def cancel_run(self, run_id: str) -> int:
        self._cancelled_runs.add(run_id)
        cancelled = await self._leases.cancel_run_leases(run_id, reason="run_cancelled")
        self._audit(
            phase="cancel",
            request_id="lifecycle",
            run_id=run_id,
            target_id="all",
            operation_id="cancel",
            outcome="ok",
            reason_code="run_cancelled",
        )
        return cancelled
