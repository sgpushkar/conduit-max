"""S05 · Owner-confirmed enrollment, single-use tokens, credential rotation, and heartbeat TTL.

Models the in-memory owner/target protocol separating browser/owner lifecycle actions
(``ActorContext``) from machine authentication (enrollment token and rotating machine
credential). Stores SHA-256 hashes only — raw secrets are returned once at issuance and
never stored in records, views, or audit events.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from inspection.policy import (
    ActorContext,
    Clock,
    EnrollmentStatus,
    EnvironmentType,
    InspectionDomain,
    NonEmptyStr,
    NonNegInt,
    PolicyScope,
    PosInt,
    TargetCapability,
    TargetRecord,
    UtcDatetime,
)

DEFAULT_HEARTBEAT_TTL_SECONDS = 60
DEFAULT_ENROLLMENT_TTL_SECONDS = 300


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _constant_time_hash_match(candidate: str, expected_hash: Optional[str]) -> bool:
    if not candidate or expected_hash is None:
        return False
    return hmac.compare_digest(_hash_secret(candidate), expected_hash)


def compute_install_proof(target_id: str, installation_id: str, challenge_nonce: str) -> str:
    """Compute deterministic proof-of-installation digest binding target, install, and challenge."""
    payload = f"{target_id}|{installation_id}|{challenge_nonce}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class EnrollmentAuditEvent(BaseModel):
    """Sanitized audit entry containing zero secrets, tokens, or proof strings."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: UtcDatetime
    target_id: NonEmptyStr
    actor_id: NonEmptyStr
    action: Literal[
        "register",
        "confirm",
        "enroll",
        "heartbeat",
        "rotate_credential",
        "revoke",
    ]
    outcome: Literal["ok", "denied"]
    reason_code: NonEmptyStr


class TargetView(BaseModel):
    """Owner-facing target projection (never exposes token hashes or credentials)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    target_id: NonEmptyStr
    owner_id: NonEmptyStr
    host_label: NonEmptyStr
    environment_type: EnvironmentType
    enrollment_status: EnrollmentStatus
    online: StrictBool
    owner_confirmed: StrictBool
    consent_active: StrictBool
    consent_expires_at: UtcDatetime
    policy_revision: PosInt
    credential_version: NonNegInt
    heartbeat_ttl_seconds: PosInt
    last_seen_at: Optional[UtcDatetime] = None
    revoked_at: Optional[UtcDatetime] = None


class EnrollmentIssued(BaseModel):
    """One-time response from ``register_target`` containing the expiring enrollment token."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    target_id: NonEmptyStr
    enrollment_token: NonEmptyStr
    challenge_nonce: NonEmptyStr
    expires_at: UtcDatetime
    policy_revision: PosInt


class EnrollmentOutcome(BaseModel):
    """Outcome of ``complete_enrollment`` or ``rotate_machine_credential``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    reason_code: NonEmptyStr
    target_id: NonEmptyStr
    machine_credential: Optional[NonEmptyStr] = None
    credential_version: NonNegInt = 0
    heartbeat_ttl_seconds: Optional[PosInt] = None
    policy_revision: Optional[PosInt] = None


class HeartbeatOutcome(BaseModel):
    """Outcome of machine auth or heartbeat check."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    reason_code: NonEmptyStr
    target_id: NonEmptyStr
    online: StrictBool = False
    credential_version: NonNegInt = 0
    expires_at: Optional[UtcDatetime] = None


class LifecycleOutcome(BaseModel):
    """Outcome of owner-scoped confirmation or revocation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    reason_code: NonEmptyStr
    target_id: NonEmptyStr


@dataclass
class _TargetState:
    target_id: str
    owner_id: str
    host_label: str
    environment_type: EnvironmentType
    scope: PolicyScope
    allowed_fields: dict[InspectionDomain, frozenset[str]]
    capabilities: frozenset[TargetCapability]
    policy_revision: int
    consent_expires_at: datetime
    heartbeat_ttl_seconds: int
    enrollment_status: EnrollmentStatus = "pending"
    consent_active: bool = False
    owner_confirmed: bool = False
    expected_installation_id: Optional[str] = None
    challenge_nonce: str = ""
    enroll_token_hash: Optional[str] = None
    enroll_expires_at: Optional[datetime] = None
    enroll_consumed: bool = False
    installation_id: Optional[str] = None
    machine_credential_hash: Optional[str] = None
    credential_version: int = 0
    last_seen_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


class EnrollmentRegistry:
    """In-memory owner/target enrollment, rotation, revocation, and heartbeat store."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._targets: dict[str, _TargetState] = {}
        self.audit_events: list[EnrollmentAuditEvent] = []

    def _audit(
        self,
        *,
        target_id: str,
        actor_id: str,
        action: Literal["register", "confirm", "enroll", "heartbeat", "rotate_credential", "revoke"],
        outcome: Literal["ok", "denied"],
        reason_code: str,
    ) -> None:
        self.audit_events.append(
            EnrollmentAuditEvent(
                at=self._clock.now(),
                target_id=target_id,
                actor_id=actor_id,
                action=action,
                outcome=outcome,
                reason_code=reason_code,
            )
        )

    def _check_owner(self, actor: ActorContext, target_id: str) -> tuple[Optional[_TargetState], Optional[str]]:
        if actor.is_guest or actor.is_demo:
            return None, "guest_or_demo_denied"
        state = self._targets.get(target_id)
        if state is None or state.owner_id != actor.actor_id:
            return None, "target_not_found"
        return state, None

    def _is_online(self, state: _TargetState, now: datetime) -> bool:
        if state.enrollment_status != "enrolled" or state.revoked_at is not None:
            return False
        if not state.consent_active or now >= state.consent_expires_at:
            return False
        if state.last_seen_at is None:
            return False
        return (now - state.last_seen_at).total_seconds() <= state.heartbeat_ttl_seconds

    def register_target(
        self,
        actor: ActorContext,
        *,
        target_id: str,
        host_label: str,
        environment_type: EnvironmentType = "fixture",
        scope: Optional[PolicyScope] = None,
        consent_expires_at: datetime,
        allowed_fields: Optional[dict[InspectionDomain, frozenset[str]]] = None,
        capabilities: frozenset[TargetCapability] = frozenset(),
        enrollment_ttl_seconds: int = DEFAULT_ENROLLMENT_TTL_SECONDS,
        heartbeat_ttl_seconds: int = DEFAULT_HEARTBEAT_TTL_SECONDS,
        policy_revision: int = 1,
    ) -> EnrollmentIssued:
        if actor.is_guest or actor.is_demo:
            self._audit(
                target_id=target_id,
                actor_id=actor.actor_id,
                action="register",
                outcome="denied",
                reason_code="guest_or_demo_denied",
            )
            raise PermissionError("Guest and demo sessions cannot register targets.")
        previous = self._targets.get(target_id)
        if previous and (previous.enrollment_status != "revoked" or previous.owner_id != actor.actor_id):
            raise ValueError(f"Target '{target_id}' already exists.")
        if enrollment_ttl_seconds <= 0 or heartbeat_ttl_seconds <= 0:
            raise ValueError("TTL values must be positive.")

        eff_scope = scope or PolicyScope(mode="read_only")
        if eff_scope.mode != "read_only":
            raise ValueError("Only read_only scope mode is permitted.")

        now = self._clock.now()
        if consent_expires_at <= now:
            raise ValueError("consent_expires_at must be in the future.")

        enroll_token = secrets.token_urlsafe(32)
        challenge_nonce = secrets.token_urlsafe(16)
        expires_at = now + timedelta(seconds=enrollment_ttl_seconds)

        self._targets[target_id] = _TargetState(
            target_id=target_id,
            owner_id=actor.actor_id,
            host_label=host_label,
            environment_type=environment_type,
            scope=eff_scope,
            allowed_fields=dict(allowed_fields or {}),
            capabilities=frozenset(capabilities),
            policy_revision=policy_revision,
            consent_expires_at=consent_expires_at,
            heartbeat_ttl_seconds=heartbeat_ttl_seconds,
            challenge_nonce=challenge_nonce,
            enroll_token_hash=_hash_secret(enroll_token),
            enroll_expires_at=expires_at,
        )
        self._audit(
            target_id=target_id,
            actor_id=actor.actor_id,
            action="register",
            outcome="ok",
            reason_code="registered_pending_confirmation",
        )
        return EnrollmentIssued(
            target_id=target_id,
            enrollment_token=enroll_token,
            challenge_nonce=challenge_nonce,
            expires_at=expires_at,
            policy_revision=policy_revision,
        )

    def confirm_enrollment(
        self,
        actor: ActorContext,
        target_id: str,
        *,
        expected_installation_id: str,
    ) -> LifecycleOutcome:
        state, err = self._check_owner(actor, target_id)
        if err is not None or state is None:
            self._audit(
                target_id=target_id,
                actor_id=actor.actor_id,
                action="confirm",
                outcome="denied",
                reason_code=err or "target_not_found",
            )
            return LifecycleOutcome(ok=False, reason_code=err or "target_not_found", target_id=target_id)
        if state.revoked_at is not None or state.enrollment_status == "revoked":
            self._audit(
                target_id=target_id,
                actor_id=actor.actor_id,
                action="confirm",
                outcome="denied",
                reason_code="target_revoked",
            )
            return LifecycleOutcome(ok=False, reason_code="target_revoked", target_id=target_id)
        if state.enroll_consumed:
            return LifecycleOutcome(ok=False, reason_code="already_enrolled", target_id=target_id)
        if not expected_installation_id or expected_installation_id != expected_installation_id.strip():
            return LifecycleOutcome(ok=False, reason_code="invalid_installation_id", target_id=target_id)

        state.owner_confirmed = True
        state.expected_installation_id = expected_installation_id
        self._audit(
            target_id=target_id,
            actor_id=actor.actor_id,
            action="confirm",
            outcome="ok",
            reason_code="owner_confirmed",
        )
        return LifecycleOutcome(ok=True, reason_code="owner_confirmed", target_id=target_id)

    def complete_enrollment(
        self,
        *,
        target_id: str,
        enrollment_token: str,
        installation_id: str,
        install_proof: str,
    ) -> EnrollmentOutcome:
        now = self._clock.now()
        state = self._targets.get(target_id)
        if state is None:
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="enroll",
                outcome="denied",
                reason_code="target_not_found",
            )
            return EnrollmentOutcome(ok=False, reason_code="target_not_found", target_id=target_id)

        if state.revoked_at is not None or state.enrollment_status == "revoked":
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="enroll",
                outcome="denied",
                reason_code="target_revoked",
            )
            return EnrollmentOutcome(ok=False, reason_code="target_revoked", target_id=target_id)

        if state.enroll_consumed:
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="enroll",
                outcome="denied",
                reason_code="enrollment_token_used",
            )
            return EnrollmentOutcome(ok=False, reason_code="enrollment_token_used", target_id=target_id)

        if state.enroll_expires_at is None or now >= state.enroll_expires_at:
            state.enrollment_status = "expired"
            state.enroll_token_hash = None
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="enroll",
                outcome="denied",
                reason_code="enrollment_token_expired",
            )
            return EnrollmentOutcome(ok=False, reason_code="enrollment_token_expired", target_id=target_id)

        if not _constant_time_hash_match(enrollment_token, state.enroll_token_hash):
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="enroll",
                outcome="denied",
                reason_code="invalid_enrollment_token",
            )
            return EnrollmentOutcome(ok=False, reason_code="invalid_enrollment_token", target_id=target_id)

        if not state.owner_confirmed or state.expected_installation_id is None:
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="enroll",
                outcome="denied",
                reason_code="owner_confirmation_required",
            )
            return EnrollmentOutcome(ok=False, reason_code="owner_confirmation_required", target_id=target_id)

        if installation_id != state.expected_installation_id:
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="enroll",
                outcome="denied",
                reason_code="installation_id_mismatch",
            )
            return EnrollmentOutcome(ok=False, reason_code="installation_id_mismatch", target_id=target_id)

        expected_proof = compute_install_proof(target_id, installation_id, state.challenge_nonce)
        if not hmac.compare_digest(install_proof, expected_proof):
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="enroll",
                outcome="denied",
                reason_code="invalid_install_proof",
            )
            return EnrollmentOutcome(ok=False, reason_code="invalid_install_proof", target_id=target_id)

        # Single-use token consumed; separate rotating machine credential issued.
        machine_credential = secrets.token_urlsafe(32)
        state.enroll_consumed = True
        state.enroll_token_hash = None
        state.enrollment_status = "enrolled"
        state.consent_active = True
        state.installation_id = installation_id
        state.machine_credential_hash = _hash_secret(machine_credential)
        state.credential_version = 1
        state.last_seen_at = now

        self._audit(
            target_id=target_id,
            actor_id=f"install:{installation_id}",
            action="enroll",
            outcome="ok",
            reason_code="enrolled",
        )
        return EnrollmentOutcome(
            ok=True,
            reason_code="enrolled",
            target_id=target_id,
            machine_credential=machine_credential,
            credential_version=state.credential_version,
            heartbeat_ttl_seconds=state.heartbeat_ttl_seconds,
            policy_revision=state.policy_revision,
        )

    def rotate_machine_credential(self, actor: ActorContext, target_id: str) -> EnrollmentOutcome:
        state, err = self._check_owner(actor, target_id)
        if err is not None or state is None:
            self._audit(
                target_id=target_id,
                actor_id=actor.actor_id,
                action="rotate_credential",
                outcome="denied",
                reason_code=err or "target_not_found",
            )
            return EnrollmentOutcome(ok=False, reason_code=err or "target_not_found", target_id=target_id)

        now = self._clock.now()
        if state.revoked_at is not None or state.enrollment_status == "revoked":
            return EnrollmentOutcome(ok=False, reason_code="target_revoked", target_id=target_id)
        if state.enrollment_status != "enrolled" or not state.consent_active:
            return EnrollmentOutcome(ok=False, reason_code="not_enrolled", target_id=target_id)
        if now >= state.consent_expires_at:
            return EnrollmentOutcome(ok=False, reason_code="consent_expired", target_id=target_id)

        new_credential = secrets.token_urlsafe(32)
        state.machine_credential_hash = _hash_secret(new_credential)
        state.credential_version += 1
        state.last_seen_at = now
        self._audit(
            target_id=target_id,
            actor_id=actor.actor_id,
            action="rotate_credential",
            outcome="ok",
            reason_code="credential_rotated",
        )
        return EnrollmentOutcome(
            ok=True,
            reason_code="credential_rotated",
            target_id=target_id,
            machine_credential=new_credential,
            credential_version=state.credential_version,
            heartbeat_ttl_seconds=state.heartbeat_ttl_seconds,
            policy_revision=state.policy_revision,
        )

    def revoke(self, actor: ActorContext, target_id: str) -> LifecycleOutcome:
        state, err = self._check_owner(actor, target_id)
        if err is not None or state is None:
            self._audit(
                target_id=target_id,
                actor_id=actor.actor_id,
                action="revoke",
                outcome="denied",
                reason_code=err or "target_not_found",
            )
            return LifecycleOutcome(ok=False, reason_code=err or "target_not_found", target_id=target_id)

        now = self._clock.now()
        state.enrollment_status = "revoked"
        state.consent_active = False
        state.revoked_at = state.revoked_at or now
        state.enroll_token_hash = None
        state.machine_credential_hash = None
        self._audit(
            target_id=target_id,
            actor_id=actor.actor_id,
            action="revoke",
            outcome="ok",
            reason_code="revoked",
        )
        return LifecycleOutcome(ok=True, reason_code="revoked", target_id=target_id)

    def verify_machine_session(
        self,
        target_id: str,
        machine_credential: str,
        *,
        require_online: bool = True,
    ) -> HeartbeatOutcome:
        now = self._clock.now()
        state = self._targets.get(target_id)
        if state is None:
            return HeartbeatOutcome(ok=False, reason_code="target_not_found", target_id=target_id)
        if state.revoked_at is not None or state.enrollment_status == "revoked":
            return HeartbeatOutcome(ok=False, reason_code="target_revoked", target_id=target_id)
        if state.enrollment_status != "enrolled" or not state.consent_active:
            return HeartbeatOutcome(ok=False, reason_code="not_enrolled", target_id=target_id)
        if now >= state.consent_expires_at:
            return HeartbeatOutcome(ok=False, reason_code="consent_expired", target_id=target_id)
        if not _constant_time_hash_match(machine_credential, state.machine_credential_hash):
            return HeartbeatOutcome(ok=False, reason_code="invalid_machine_credential", target_id=target_id)
        online = self._is_online(state, now)
        if require_online and not online:
            return HeartbeatOutcome(
                ok=False,
                reason_code="target_offline",
                target_id=target_id,
                online=False,
                credential_version=state.credential_version,
                expires_at=state.consent_expires_at,
            )
        return HeartbeatOutcome(
            ok=True,
            reason_code="session_valid",
            target_id=target_id,
            online=online,
            credential_version=state.credential_version,
            expires_at=state.consent_expires_at,
        )

    def record_heartbeat(self, target_id: str, machine_credential: str) -> HeartbeatOutcome:
        """Accept heartbeat only for active, unexpired, non-stale machine sessions."""
        check = self.verify_machine_session(target_id, machine_credential, require_online=True)
        if not check.ok:
            self._audit(
                target_id=target_id,
                actor_id="machine",
                action="heartbeat",
                outcome="denied",
                reason_code=check.reason_code,
            )
            return check

        state = self._targets[target_id]
        state.last_seen_at = self._clock.now()
        self._audit(
            target_id=target_id,
            actor_id=f"install:{state.installation_id or 'unknown'}",
            action="heartbeat",
            outcome="ok",
            reason_code="heartbeat_accepted",
        )
        return HeartbeatOutcome(
            ok=True,
            reason_code="heartbeat_accepted",
            target_id=target_id,
            online=True,
            credential_version=state.credential_version,
            expires_at=state.consent_expires_at,
        )

    def get_target_record(self, target_id: str) -> Optional[TargetRecord]:
        state = self._targets.get(target_id)
        if state is None:
            return None
        return TargetRecord(
            target_id=state.target_id,
            owner_id=state.owner_id,
            host_label=state.host_label,
            environment_type=state.environment_type,
            enrollment_status=state.enrollment_status,
            consent_active=state.consent_active,
            consent_expires_at=state.consent_expires_at,
            policy_revision=state.policy_revision,
            scope=state.scope,
            allowed_fields=state.allowed_fields,
            capabilities=state.capabilities,
            heartbeat_ttl_seconds=state.heartbeat_ttl_seconds,
            last_seen_at=state.last_seen_at,
            revoked_at=state.revoked_at,
            guest_or_demo=False,
        )

    def get_target_view(self, actor: ActorContext, target_id: str) -> Optional[TargetView]:
        state, err = self._check_owner(actor, target_id)
        if err is not None or state is None:
            return None
        now = self._clock.now()
        return TargetView(
            target_id=state.target_id,
            owner_id=state.owner_id,
            host_label=state.host_label,
            environment_type=state.environment_type,
            enrollment_status=state.enrollment_status,
            online=self._is_online(state, now),
            owner_confirmed=state.owner_confirmed,
            consent_active=state.consent_active,
            consent_expires_at=state.consent_expires_at,
            policy_revision=state.policy_revision,
            credential_version=state.credential_version,
            heartbeat_ttl_seconds=state.heartbeat_ttl_seconds,
            last_seen_at=state.last_seen_at,
            revoked_at=state.revoked_at,
        )
