"""S05 unit and boundary tests for enrollment, rotation, heartbeat TTL, and HTTPS client."""

from __future__ import annotations

import ast
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from inspection.client import (
    BackoffPolicy,
    OutboundAgentClient,
    validate_control_plane_origin,
)
from inspection.enrollment import (
    EnrollmentRegistry,
    compute_install_proof,
)
from inspection.policy import ActorContext, FakeClock, PolicyScope

CONTROL_ORIGIN = "https://control.example.test"


def _make_registry() -> tuple[FakeClock, EnrollmentRegistry, ActorContext]:
    clock = FakeClock("2026-12-22T00:00:00Z")
    registry = EnrollmentRegistry(clock)
    owner = ActorContext(actor_id="owner-a")
    return clock, registry, owner


def _register_and_confirm(
    clock: FakeClock,
    registry: EnrollmentRegistry,
    owner: ActorContext,
    *,
    target_id: str = "target-a",
    installation_id: str = "install-001",
    enrollment_ttl_seconds: int = 300,
    heartbeat_ttl_seconds: int = 60,
):
    issued = registry.register_target(
        owner,
        target_id=target_id,
        host_label="synthetic-web-01",
        environment_type="fixture",
        scope=PolicyScope(domains=("os_services",), mode="read_only"),
        consent_expires_at=clock.now() + timedelta(hours=1),
        capabilities=frozenset({"os_inventory"}),
        enrollment_ttl_seconds=enrollment_ttl_seconds,
        heartbeat_ttl_seconds=heartbeat_ttl_seconds,
    )
    confirm = registry.confirm_enrollment(owner, target_id, expected_installation_id=installation_id)
    assert confirm.ok is True
    proof = compute_install_proof(target_id, installation_id, issued.challenge_nonce)
    return issued, proof


def test_enrollment_requires_owner_confirmation_install_proof_and_consumes_token_once() -> None:
    clock, registry, owner = _make_registry()
    foreign = ActorContext(actor_id="owner-b")
    guest = ActorContext(actor_id="guest-1", is_guest=True)
    demo = ActorContext(actor_id="demo-1", is_demo=True)

    # Guest/demo cannot register targets.
    with pytest.raises(PermissionError):
        registry.register_target(
            guest,
            target_id="target-g",
            host_label="guest-host",
            consent_expires_at=clock.now() + timedelta(hours=1),
        )
    with pytest.raises(PermissionError):
        registry.register_target(
            demo,
            target_id="target-d",
            host_label="demo-host",
            consent_expires_at=clock.now() + timedelta(hours=1),
        )

    # Past consent expiry rejected.
    with pytest.raises(ValueError):
        registry.register_target(
            owner,
            target_id="target-bad",
            host_label="bad",
            consent_expires_at=clock.now() - timedelta(seconds=1),
        )

    issued = registry.register_target(
        owner,
        target_id="target-a",
        host_label="synthetic-web-01",
        scope=PolicyScope(domains=("os_services",), mode="read_only"),
        consent_expires_at=clock.now() + timedelta(hours=1),
        capabilities=frozenset({"os_inventory"}),
    )
    proof = compute_install_proof("target-a", "install-001", issued.challenge_nonce)

    # Foreign owner cannot confirm or view target.
    assert registry.confirm_enrollment(foreign, "target-a", expected_installation_id="install-001").ok is False
    assert registry.get_target_view(foreign, "target-a") is None

    # Cannot enroll before owner confirmation.
    unconfirmed = registry.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="install-001",
        install_proof=proof,
    )
    assert unconfirmed.ok is False and unconfirmed.reason_code == "owner_confirmation_required"

    # Confirm, then fail on wrong proof without burning token.
    assert registry.confirm_enrollment(owner, "target-a", expected_installation_id="install-001").ok is True
    bad_proof = registry.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="install-001",
        install_proof="0" * 64,
    )
    assert bad_proof.ok is False and bad_proof.reason_code == "invalid_install_proof"

    # Succeed once, issuing a distinct rotating machine credential.
    enrolled = registry.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="install-001",
        install_proof=proof,
    )
    assert enrolled.ok is True
    assert enrolled.machine_credential is not None
    assert enrolled.machine_credential != issued.enrollment_token
    assert enrolled.credential_version == 1

    # Enrollment token cannot be reused as enrollment or machine credential.
    replay = registry.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="install-001",
        install_proof=proof,
    )
    assert replay.ok is False and replay.reason_code == "enrollment_token_used"
    as_machine = registry.verify_machine_session("target-a", issued.enrollment_token)
    assert as_machine.ok is False and as_machine.reason_code == "invalid_machine_credential"

    # Zero raw tokens appear in audit events, views, or target records.
    view = registry.get_target_view(owner, "target-a")
    rec = registry.get_target_record("target-a")
    assert view is not None and rec is not None
    serialized = str(registry.audit_events) + view.model_dump_json() + rec.model_dump_json()
    assert issued.enrollment_token not in serialized
    assert enrolled.machine_credential not in serialized


def test_expired_enrollment_token_rotation_revocation_and_60s_heartbeat_ttl() -> None:
    clock, registry, owner = _make_registry()

    # Expired enrollment token fails closed.
    exp_issued, exp_proof = _register_and_confirm(
        clock, registry, owner, target_id="target-exp", enrollment_ttl_seconds=60
    )
    clock.advance(seconds=61)
    exp_res = registry.complete_enrollment(
        target_id="target-exp",
        enrollment_token=exp_issued.enrollment_token,
        installation_id="install-001",
        install_proof=exp_proof,
    )
    assert exp_res.ok is False and exp_res.reason_code == "enrollment_token_expired"

    # Active target: heartbeat within 60s keeps online; >60s marks offline & denies stale session.
    issued, proof = _register_and_confirm(clock, registry, owner, target_id="target-a", heartbeat_ttl_seconds=60)
    enrolled = registry.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="install-001",
        install_proof=proof,
    )
    assert enrolled.ok and enrolled.machine_credential is not None
    cred_v1 = enrolled.machine_credential

    clock.advance(seconds=60)
    hb_ok = registry.record_heartbeat("target-a", cred_v1)
    assert hb_ok.ok is True and hb_ok.online is True

    # Rotate credential: old credential immediately denied, new credential works.
    rotated = registry.rotate_machine_credential(owner, "target-a")
    assert rotated.ok is True and rotated.machine_credential is not None
    cred_v2 = rotated.machine_credential
    assert cred_v2 != cred_v1 and rotated.credential_version == 2
    assert registry.record_heartbeat("target-a", cred_v1).ok is False
    assert registry.record_heartbeat("target-a", cred_v2).ok is True

    # Advance 61s past heartbeat TTL: marked offline and stale session denied.
    clock.advance(seconds=61)
    view_offline = registry.get_target_view(owner, "target-a")
    assert view_offline is not None and view_offline.online is False
    stale_check = registry.verify_machine_session("target-a", cred_v2)
    assert stale_check.ok is False and stale_check.reason_code == "target_offline"
    stale_hb = registry.record_heartbeat("target-a", cred_v2)
    assert stale_hb.ok is False and stale_hb.reason_code == "target_offline"

    # Revoke target: credential invalid immediately even after fresh rotation.
    rev = registry.revoke(owner, "target-a")
    assert rev.ok is True
    assert registry.verify_machine_session("target-a", cred_v2, require_online=False).reason_code == "target_revoked"
    assert registry.rotate_machine_credential(owner, "target-a").reason_code == "target_revoked"


@pytest.mark.parametrize(
    "bad_origin",
    [
        "http://control.example.test",
        "https://user:pass@control.example.test",
        "https://control.example.test?token=abc",
        "https://control.example.test/api",
        "https://169.254.169.254",
        "https://metadata.google.internal",
        "https://[fd00:ec2::254]",
        "https://0.0.0.0",
    ],
)
def test_validate_control_plane_origin_rejects_unsafe_origins(bad_origin: str) -> None:
    with pytest.raises(ValueError):
        validate_control_plane_origin(bad_origin)


@pytest.mark.asyncio
async def test_outbound_client_blocks_redirects_auth_retries_and_uses_bounded_backoff() -> None:
    fake_cred = "".join(("cred", "_", "a1b2c3d4e5f6", "998877665544"))
    seen_requests: list[httpx.Request] = []
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    # 1. Redirect (302) must NOT be followed and must NOT be retried.
    def _redirect_handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(302, headers={"Location": "https://evil.example.test/steal"})

    client_redir = OutboundAgentClient(
        origin=CONTROL_ORIGIN,
        target_id="target-a",
        machine_credential=fake_cred,
        transport=httpx.MockTransport(_redirect_handler),
        backoff=BackoffPolicy(base_seconds=1.0, multiplier=2.0, max_seconds=5.0, max_retries=3),
        sleep_fn=_fake_sleep,
    )
    res_redir = await client_redir.send_heartbeat(policy_revision=1)
    assert res_redir.ok is False and res_redir.reason_code == "redirect_denied"
    assert res_redir.attempts == 1 and sleeps == []
    assert len(seen_requests) == 1
    assert seen_requests[0].headers["Authorization"] == f"Bearer {fake_cred}"
    assert fake_cred not in str(seen_requests[0].url)

    # 2. 401/403 denial must NOT retry and must NOT leak credential.
    auth_calls = 0

    def _deny_handler(_: httpx.Request) -> httpx.Response:
        nonlocal auth_calls
        auth_calls += 1
        return httpx.Response(403, json={"error": "revoked"})

    client_deny = OutboundAgentClient(
        origin=CONTROL_ORIGIN,
        target_id="target-a",
        machine_credential=fake_cred,
        transport=httpx.MockTransport(_deny_handler),
        sleep_fn=_fake_sleep,
    )
    res_deny = await client_deny.poll_once(policy_revision=1)
    assert res_deny.ok is False and res_deny.reason_code == "unauthorized"
    assert auth_calls == 1 and sleeps == []
    assert fake_cred not in res_deny.model_dump_json()

    # 3. Transient 503 retries with bounded exponential backoff then succeeds.
    flaky_calls = 0

    def _flaky_handler(_: httpx.Request) -> httpx.Response:
        nonlocal flaky_calls
        flaky_calls += 1
        if flaky_calls < 3:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json={"operation": None})

    client_flaky = OutboundAgentClient(
        origin=CONTROL_ORIGIN,
        target_id="target-a",
        machine_credential=fake_cred,
        transport=httpx.MockTransport(_flaky_handler),
        backoff=BackoffPolicy(base_seconds=1.0, multiplier=2.0, max_seconds=1.5, max_retries=3),
        sleep_fn=_fake_sleep,
    )
    res_flaky = await client_flaky.poll_once(policy_revision=1)
    assert res_flaky.ok is True
    assert res_flaky.attempts == 3
    assert res_flaky.delays_seconds == (1.0, 1.5)
    assert sleeps == [1.0, 1.5]

    # Verify client.py never passes verify=False or follow_redirects=True.
    client_src = Path(__file__).resolve().parent.parent / "inspection" / "client.py"
    tree = ast.parse(client_src.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "verify":
                    assert isinstance(kw.value, ast.Constant) and kw.value.value is True
                if kw.arg == "follow_redirects":
                    assert isinstance(kw.value, ast.Constant) and kw.value.value is False
