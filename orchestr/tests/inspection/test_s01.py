"""S01 unit and boundary tests for local policy, closed registry, and C1 demo."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from inspection.demo import run_c1
from inspection.policy import (
    OPERATION_REGISTRY,
    ActorContext,
    AgentInput,
    AgentOutput,
    Cancellation,
    Coverage,
    ExecutionMeta,
    FakeClock,
    Operation,
    Policy,
    PolicyScope,
    RecordingExecutor,
    RepoContext,
    RequestBindingLedger,
    TargetRecord,
    authorize_target_request,
    build_fake_transport,
    dispatch_target_request,
    load_targets_fixture,
)


def _load_fixture() -> tuple[FakeClock, dict[str, TargetRecord]]:
    fixed_utc, targets = load_targets_fixture()
    return FakeClock(fixed_utc), targets


def _repo_context() -> RepoContext:
    return RepoContext(
        repo_id="repo-a",
        ref="main",
        base_sha="1111111111111111111111111111111111111111",
        languages=("python",),
        declared_ports=(8000,),
    )


def _target_input(
    clock: FakeClock,
    target: TargetRecord,
    *,
    operation_id: str = "os_info",
    args: dict[str, Any] | None = None,
    actor_id: str = "owner-a",
    request_id: str = "req-001",
    nonce: str = "nonce-001",
    policy_revision: int | None = None,
    operation_policy_revision: int | None = None,
    scope: PolicyScope | None = None,
    expires_in_seconds: float = 30.0,
    deadline_in_seconds: float = 60.0,
    cancelled: bool = False,
) -> AgentInput:
    now = clock.now()
    rev = target.policy_revision if policy_revision is None else policy_revision
    op_rev = rev if operation_policy_revision is None else operation_policy_revision
    return AgentInput(
        run_id="run-a",
        agent_id="inspector",
        request_id=request_id,
        actor_id=actor_id,
        repo_context=_repo_context(),
        target_id=target.target_id,
        operation=Operation(
            id=operation_id,
            args={} if args is None else args,
            nonce=nonce,
            expires_at=now + timedelta(seconds=expires_in_seconds),
            policy_revision=op_rev,
        ),
        policy=Policy(
            revision=rev,
            scope=target.scope if scope is None else scope,
            max_attempts=1,
            max_inspection_steps=12,
            max_inspection_loops=3,
        ),
        deadline_at=now + timedelta(seconds=deadline_in_seconds),
        cancellation=Cancellation(requested=cancelled, revision=1 if cancelled else 0),
        attempt=1,
    )


def test_registry_is_immutable_and_strictly_read_only() -> None:
    with pytest.raises(TypeError):
        OPERATION_REGISTRY["run_shell"] = OPERATION_REGISTRY["os_info"]  # type: ignore[index]
    for spec in OPERATION_REGISTRY.values():
        assert spec.risk_level == "read_only"
        assert spec.timeout_seconds <= 15
        assert spec.max_output_bytes <= 64 * 1024
        assert spec.allowed_fields
        with pytest.raises(ValidationError):
            spec.risk_level = "write"  # type: ignore[misc]


def test_unknown_fields_and_broader_modes_rejected_locally() -> None:
    with pytest.raises(ValidationError):
        PolicyScope(mode="controlled_verification")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PolicyScope(mode="supervised_remediation")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PolicyScope(unknown_flag=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Policy(
            revision=1,
            scope=PolicyScope(mode="read_only"),
            max_attempts=1,
            max_inspection_steps=12,
            max_inspection_loops=3,
            extra_permission="admin",  # type: ignore[call-arg]
        )


def test_missing_target_selection_and_missing_mode_rejected() -> None:
    clock, _ = _load_fixture()
    now = clock.now()
    with pytest.raises(ValidationError):
        AgentInput(
            run_id="run-a",
            agent_id="inspector",
            request_id="req-missing-target",
            actor_id="owner-a",
            repo_context=_repo_context(),
            target_id=None,
            operation=Operation(id="os_info", args={}),
            policy=Policy(
                revision=1,
                scope=PolicyScope(mode="read_only"),
                max_attempts=1,
                max_inspection_steps=12,
                max_inspection_loops=3,
            ),
            deadline_at=now + timedelta(seconds=60),
            cancellation=Cancellation(requested=False, revision=0),
            attempt=1,
        )
    with pytest.raises(ValidationError):
        AgentInput(
            run_id="run-a",
            agent_id="inspector",
            request_id="req-missing-mode",
            actor_id="owner-a",
            repo_context=_repo_context(),
            target_id="target-a",
            operation=Operation(
                id="os_info",
                args={},
                nonce="n1",
                expires_at=now + timedelta(seconds=30),
                policy_revision=1,
            ),
            policy=Policy(
                revision=1,
                scope=PolicyScope(domains=("os_services",)),  # mode omitted
                max_attempts=1,
                max_inspection_steps=12,
                max_inspection_loops=3,
            ),
            deadline_at=now + timedelta(seconds=60),
            cancellation=Cancellation(requested=False, revision=0),
            attempt=1,
        )


def test_major_version_and_naive_timestamps_rejected() -> None:
    clock, targets = _load_fixture()
    with pytest.raises(ValidationError):
        AgentOutput(
            schema_version="2.0.0",  # type: ignore[arg-type]
            run_id="run-a",
            request_id="req-1",
            agent_id="scanner",
            status="completed",
            coverage=(),
            execution=ExecutionMeta(
                attempt=1,
                started_at=clock.now(),
                ended_at=clock.now(),
                duration_ms=0,
                agent_version="0.1.0",
            ),
        )
    with pytest.raises(ValidationError):
        Operation(
            id="os_info",
            args={},
            nonce="n1",
            expires_at=datetime(2026, 12, 22, 0, 1, 0),  # naive
            policy_revision=targets["target-a"].policy_revision,
        )
    with pytest.raises(ValidationError):
        Operation(
            id="os_info",
            args={},
            nonce="n1",
            expires_at=datetime(2026, 12, 22, 5, 31, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))),
            policy_revision=1,
        )


def test_authorized_request_dispatches_once_with_internal_field_filtering() -> None:
    clock, targets = _load_fixture()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    executor = RecordingExecutor()
    ledger = RequestBindingLedger()
    req = _target_input(clock, target, operation_id="listening_ports", args={"port": 443})

    decision, result, err = dispatch_target_request(req, target, actor, clock, executor, ledger=ledger)
    assert decision.allowed is True
    assert err is None
    assert result is not None
    assert len(executor.calls) == 1
    assert executor.calls[0].operation_id == "listening_ports"
    assert executor.calls[0].validated_args == {"port": 443}
    assert set(executor.calls[0].allowed_fields) == set(
        OPERATION_REGISTRY["listening_ports"].allowed_fields
    )

    # Replaying the exact same request or nonce must fail with zero extra calls.
    d_replay, r_replay, e_replay = dispatch_target_request(req, target, actor, clock, executor, ledger=ledger)
    assert d_replay.allowed is False
    assert d_replay.reason_code == "replay_detected"
    assert r_replay is None and e_replay is not None and e_replay.retryable is False
    assert len(executor.calls) == 1

    # Reusing request_id with altered args fails with request_id_conflict.
    altered = _target_input(clock, target, operation_id="listening_ports", args={"port": 8000}, nonce="nonce-002")
    d_conflict, _, _ = dispatch_target_request(altered, target, actor, clock, executor, ledger=ledger)
    assert d_conflict.allowed is False
    assert d_conflict.reason_code == "request_id_conflict"
    assert len(executor.calls) == 1


@pytest.mark.parametrize(
    ("target_key", "actor", "kwargs", "expected_code"),
    [
        ("target-b", ActorContext(actor_id="owner-a"), {}, "owner_mismatch"),
        ("target-a", ActorContext(actor_id="owner-a", is_guest=True), {}, "guest_or_demo_denied"),
        ("target-a", ActorContext(actor_id="owner-a", is_demo=True), {}, "guest_or_demo_denied"),
        ("target-pending", ActorContext(actor_id="owner-a"), {}, "not_enrolled"),
        ("target-revoked", ActorContext(actor_id="owner-a"), {}, "target_revoked"),
        ("target-offline", ActorContext(actor_id="owner-a"), {}, "target_offline"),
        ("target-empty", ActorContext(actor_id="owner-a"), {}, "domain_not_allowed"),
        ("target-a", ActorContext(actor_id="owner-a"), {"policy_revision": 99}, "policy_revision_mismatch"),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_policy_revision": 99},
            "policy_revision_mismatch",
        ),
        ("target-a", ActorContext(actor_id="owner-a"), {"cancelled": True}, "cancelled"),
        ("target-a", ActorContext(actor_id="owner-a"), {"expires_in_seconds": -1}, "operation_expired"),
        ("target-a", ActorContext(actor_id="owner-a"), {"deadline_in_seconds": -1}, "deadline_expired"),
        ("target-a", ActorContext(actor_id="owner-a"), {"operation_id": "run_shell"}, "unknown_operation"),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "os_info", "args": {"extra": "boom"}},
            "invalid_operation_args",
        ),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "service_metadata", "args": {"unit": "nginx.service; id"}},
            "invalid_operation_args",
        ),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "proxy_config_summary", "args": {"config_path": "/etc/nginx/../shadow"}},
            "invalid_operation_args",
        ),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "proxy_config_summary", "args": {"config_path": "/etc/shadow"}},
            "config_path_denied",
        ),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "dns_records", "args": {"domain": "other.example.test", "record_type": "A"}},
            "dns_domain_denied",
        ),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "listening_ports", "args": {"port": 22}},
            "port_denied",
        ),
    ],
)
def test_denied_inputs_yield_zero_executor_calls(
    target_key: str,
    actor: ActorContext,
    kwargs: dict[str, Any],
    expected_code: str,
) -> None:
    clock, targets = _load_fixture()
    target = targets[target_key]
    executor = RecordingExecutor()
    req = _target_input(clock, target, **kwargs)

    decision, result, err = dispatch_target_request(req, target, actor, clock, executor)
    assert decision.allowed is False
    assert decision.reason_code == expected_code
    assert result is None
    assert err is not None and err.retryable is False
    assert executor.calls == []


def test_scope_expansion_and_expired_consent_denied() -> None:
    clock, targets = _load_fixture()
    target_b = targets["target-b"]
    actor_b = ActorContext(actor_id="owner-b")
    executor = RecordingExecutor()
    expanded_scope = PolicyScope(
        domains=("os_services", "containers"),
        allowed_domains=(),
        allowed_ports=(),
        allowed_config_paths=(),
        mode="read_only",
    )
    req_expand = _target_input(clock, target_b, actor_id="owner-b", scope=expanded_scope)
    decision = authorize_target_request(req_expand, target_b, actor_b, clock)
    assert decision.allowed is False
    assert decision.reason_code == "scope_expansion_denied"

    # Advance fake clock past consent expiry (1 hour + 1 second).
    target_a = targets["target-a"]
    actor_a = ActorContext(actor_id="owner-a")
    req_ok = _target_input(
        clock, target_a, expires_in_seconds=7200, deadline_in_seconds=7200
    )
    clock.advance(seconds=3601)
    d_exp, _, _ = dispatch_target_request(req_ok, target_a, actor_a, clock, executor)
    assert d_exp.allowed is False
    assert d_exp.reason_code == "consent_expired"
    assert executor.calls == []


def test_coverage_gap_requires_reason_and_fake_transport_stays_offline() -> None:
    with pytest.raises(ValidationError):
        Coverage(domain="containers", tool="provider", status="unavailable")

    requests_seen: list[httpx.Request] = []
    transport = build_fake_transport(recorder=requests_seen)
    with httpx.Client(transport=transport) as client:
        resp = client.get("https://control-plane.example.test/health")
    assert resp.status_code == 403
    assert len(requests_seen) == 1


def test_c1_demo_emits_no_target_work_and_omits_capabilities_on_wire() -> None:
    payload = run_c1()
    assert payload["scenario"] == "C1"
    assert payload["target_work_emitted"] is False
    assert payload["inspector_invoked"] is False
    assert payload["coder_invoked"] is False
    assert payload["delivery_invoked"] is False
    assert payload["executor_calls"] == 0
    assert payload["transport_calls"] == 0

    output = payload["agent_output"]
    assert output["schema_version"] == "1.0.0"
    assert output["run_id"] == "run-a"
    assert output["status"] == "completed"
    assert output["findings"] == []
    assert "capabilities" not in output
    assert "target_id" not in output
    assert "observations" not in output
    assert output["coverage"][0]["status"] == "completed"
    assert output["coverage"][0]["inspected_count"] == 0
