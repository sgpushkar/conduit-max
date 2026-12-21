"""S06 unit, concurrency, revocation, and egress-guard tests."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from inspection.broker import (
    AgentBroker,
    check_redirect_allowed,
    validate_egress_destination,
)
from inspection.enrollment import EnrollmentRegistry, compute_install_proof
from inspection.policy import (
    ActorContext,
    AgentInput,
    Cancellation,
    FakeClock,
    Operation,
    Policy,
    PolicyScope,
    RepoContext,
)


def _setup_enrolled() -> tuple[FakeClock, EnrollmentRegistry, AgentBroker, ActorContext, str]:
    clock = FakeClock("2026-12-22T00:00:00Z")
    enrollment = EnrollmentRegistry(clock)
    owner = ActorContext(actor_id="owner-a")
    scope = PolicyScope(domains=("os_services",), mode="read_only")
    issued = enrollment.register_target(
        owner,
        target_id="target-a",
        host_label="synthetic-web-01",
        environment_type="fixture",
        scope=scope,
        consent_expires_at=clock.now() + timedelta(hours=1),
        allowed_fields={"os_services": frozenset({"os_id", "version_id", "kernel_release", "architecture"})},
        capabilities=frozenset({"os_inventory"}),
        heartbeat_ttl_seconds=60,
    )
    assert enrollment.confirm_enrollment(owner, "target-a", expected_installation_id="inst-1").ok
    proof = compute_install_proof("target-a", "inst-1", issued.challenge_nonce)
    enrolled = enrollment.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="inst-1",
        install_proof=proof,
    )
    assert enrolled.ok and enrolled.machine_credential is not None
    broker = AgentBroker(enrollment, clock)
    return clock, enrollment, broker, owner, enrolled.machine_credential


def _make_input(
    clock: FakeClock,
    *,
    request_id: str = "req-s06-001",
    run_id: str = "run-a",
    actor_id: str = "owner-a",
    target_id: str = "target-a",
    nonce: str = "nonce-s06-001",
    expires_in_seconds: float = 30.0,
    deadline_in_seconds: float = 60.0,
    args: dict[str, Any] | None = None,
) -> AgentInput:
    now = clock.now()
    return AgentInput(
        run_id=run_id,
        agent_id="inspector",
        request_id=request_id,
        actor_id=actor_id,
        repo_context=RepoContext(repo_id="repo-a", ref="main", base_sha="6" * 40, languages=("python",)),
        target_id=target_id,
        operation=Operation(
            id="os_info",
            args={} if args is None else args,
            nonce=nonce,
            expires_at=now + timedelta(seconds=expires_in_seconds),
            policy_revision=1,
        ),
        policy=Policy(
            revision=1,
            scope=PolicyScope(domains=("os_services",), mode="read_only"),
            max_attempts=1,
            max_inspection_steps=12,
            max_inspection_loops=3,
        ),
        deadline_at=now + timedelta(seconds=deadline_in_seconds),
        cancellation=Cancellation(requested=False, revision=0),
        attempt=1,
    )


@pytest.mark.asyncio
async def test_concurrent_polls_claim_at_most_once_and_return_is_scrubbed() -> None:
    clock, _, broker, owner, cred = _setup_enrolled()
    enq = await broker.enqueue(_make_input(clock), owner)
    assert enq.ok and enq.lease is not None

    claims = await asyncio.gather(*[broker.claim_next("target-a", cred) for _ in range(8)])
    winners = [c for c in claims if c.ok]
    assert len(winners) == 1
    assert sum(1 for c in claims if not c.ok and c.reason_code == "no_lease_available") == 7

    winner = winners[0]
    assert winner.lease is not None and winner.claim_token is not None
    # Claim token must not appear on the stored lease view or broker audit log.
    assert winner.claim_token not in winner.lease.model_dump_json()
    assert winner.claim_token not in str(broker.audit_records)

    # Bogus credential from attacker cannot revoke or complete the legitimate lease.
    spoof = await broker.submit_result(
        "target-a",
        "".join(("wrong", "_", "cred", "123456")),
        lease_id=winner.lease.lease_id,
        claim_token=winner.claim_token,
        data={"os_id": "linux"},
    )
    assert spoof.accepted is False and spoof.reason_code == "invalid_machine_credential"

    fake_gh = "".join(("gh", "p_", "5544332211", "abcdefghijklmnop"))
    res = await broker.submit_result(
        "target-a",
        cred,
        lease_id=winner.lease.lease_id,
        claim_token=winner.claim_token,
        data={"os_id": "ubuntu", "kernel_release": f"6.8-{fake_gh}", "secret_extra": "drop-me"},
        output_text=f"token={fake_gh}",
    )
    assert res.ok and res.accepted and res.result is not None
    assert "secret_extra" not in (res.result.data_redacted or {})
    assert res.result.dropped_field_count == 1
    assert res.result.redaction_count == 2
    assert fake_gh not in res.model_dump_json()
    assert cred not in str(broker.audit_records)


@pytest.mark.asyncio
async def test_revocation_disconnect_rotation_cancel_and_expiry_cannot_restore_authority() -> None:
    # 1. Revocation during active lease discards result.
    clock, _, broker, owner, cred = _setup_enrolled()
    await broker.enqueue(_make_input(clock), owner)
    claim = await broker.claim_next("target-a", cred)
    assert claim.ok and claim.lease and claim.claim_token
    ok_rev, _ = await broker.revoke_target(owner, "target-a")
    assert ok_rev
    canary = "".join(("sk", "-", "RevokedPayloadCanary123456"))
    res_rev = await broker.submit_result(
        "target-a", cred, lease_id=claim.lease.lease_id, claim_token=claim.claim_token, data={"os_id": canary}
    )
    assert res_rev.accepted is False and res_rev.reason_code == "target_revoked"
    assert broker.accepted_results == {}
    assert canary not in res_rev.model_dump_json()

    # 2. Disconnect (>60s) discards result and prevents backlog execution.
    clock2, _, broker2, owner2, cred2 = _setup_enrolled()
    await broker2.enqueue(_make_input(clock2, expires_in_seconds=300, deadline_in_seconds=300), owner2)
    await broker2.enqueue(
        _make_input(
            clock2,
            request_id="req-s06-backlog",
            nonce="nonce-backlog",
            expires_in_seconds=300,
            deadline_in_seconds=300,
        ),
        owner2,
    )
    c2 = await broker2.claim_next("target-a", cred2)
    assert c2.ok and c2.lease and c2.claim_token
    clock2.advance(seconds=61)
    r2 = await broker2.submit_result(
        "target-a", cred2, lease_id=c2.lease.lease_id, claim_token=c2.claim_token, data={"os_id": "linux"}
    )
    assert r2.accepted is False and r2.reason_code == "target_offline"
    assert (await broker2.claim_next("target-a", cred2)).ok is False
    assert broker2.accepted_results == {}

    # 3. Rotation during lease invalidates old credential and revokes stale queued work.
    clock3, _, broker3, owner3, cred3 = _setup_enrolled()
    await broker3.enqueue(_make_input(clock3), owner3)
    c3 = await broker3.claim_next("target-a", cred3)
    assert c3.ok and c3.lease and c3.claim_token
    rotated = await broker3.rotate_target_credential(owner3, "target-a")
    assert rotated.ok and rotated.machine_credential is not None
    cred3_new = rotated.machine_credential
    assert (
        await broker3.submit_result(
            "target-a", cred3, lease_id=c3.lease.lease_id, claim_token=c3.claim_token, data={"os_id": "linux"}
        )
    ).accepted is False
    assert (
        await broker3.submit_result(
            "target-a", cred3_new, lease_id=c3.lease.lease_id, claim_token=c3.claim_token, data={"os_id": "linux"}
        )
    ).accepted is False

    # 4. Run cancellation discards late results.
    clock4, _, broker4, owner4, cred4 = _setup_enrolled()
    await broker4.enqueue(_make_input(clock4), owner4)
    c4 = await broker4.claim_next("target-a", cred4)
    assert c4.ok and c4.lease and c4.claim_token
    await broker4.cancel_run("run-a")
    r4 = await broker4.submit_result(
        "target-a", cred4, lease_id=c4.lease.lease_id, claim_token=c4.claim_token, data={"os_id": "linux"}
    )
    assert r4.accepted is False and r4.reason_code == "lease_cancelled"

    # 5. Expired retry cannot claim or complete a stale lease.
    clock5, _, broker5, owner5, cred5 = _setup_enrolled()
    await broker5.enqueue(_make_input(clock5, expires_in_seconds=10, deadline_in_seconds=60), owner5)
    clock5.advance(seconds=11)
    assert (await broker5.claim_next("target-a", cred5)).ok is False
    assert broker5.accepted_results == {}


@pytest.mark.asyncio
async def test_bogus_claim_does_not_clear_legitimate_queue_and_egress_guards_enforce_pins() -> None:
    clock, _, broker, owner, cred = _setup_enrolled()
    enq = await broker.enqueue(_make_input(clock), owner)
    assert enq.ok

    # Attacker sending invalid credential cannot wipe target-a's queued lease.
    bad_claim = await broker.claim_next("target-a", "".join(("bogus", "_", "token", "987654")))
    assert bad_claim.ok is False and bad_claim.reason_code == "invalid_machine_credential"

    real_claim = await broker.claim_next("target-a", cred)
    assert real_claim.ok is True

    # Redirects denied unconditionally.
    for code in (301, 302, 307, 308):
        assert check_redirect_allowed(code).allowed is False
    assert check_redirect_allowed(200).allowed is True

    # Metadata, link-local, unspecified, query strings, and DNS rebinding denied.
    assert validate_egress_destination(
        "https://control.example.test/api/agent/poll",
        resolved_ips=["169.254.169.254"],
    ).reason_code == "metadata_or_reserved_ip_denied"
    assert validate_egress_destination(
        "https://control.example.test/api/agent/poll",
        resolved_ips=["fd00:ec2::254"],
    ).reason_code == "metadata_or_reserved_ip_denied"
    assert validate_egress_destination(
        "https://control.example.test/api/agent/poll",
        resolved_ips=["0.0.0.0"],
    ).reason_code == "metadata_or_reserved_ip_denied"
    assert validate_egress_destination(
        "https://control.example.test/api/agent/poll?token=abc",
        resolved_ips=["93.184.216.34"],
    ).reason_code == "url_query_or_fragment_denied"
    assert validate_egress_destination(
        "https://control.example.test/api/agent/poll",
        resolved_ips=["93.184.216.99"],
        pinned_ips=frozenset({"93.184.216.34"}),
    ).reason_code == "dns_pin_mismatch"
    assert validate_egress_destination(
        "https://control.example.test/api/agent/poll",
        resolved_ips=["93.184.216.34"],
        pinned_ips=frozenset({"93.184.216.34"}),
    ).allowed is True
