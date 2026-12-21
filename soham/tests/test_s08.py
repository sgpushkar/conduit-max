"""S08 unit and scenario tests for inspection graph port, follow-up budget, and C2."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from inspection.adapter import InspectionPortAdapter
from inspection.analyzer import FollowupRequest
from inspection.broker import AgentBroker
from inspection.demo import run_c2
from inspection.enrollment import EnrollmentRegistry, compute_install_proof
from inspection.followup import (
    DEFAULT_MAX_INSPECTION_LOOPS,
    DEFAULT_MAX_INSPECTION_STEPS,
    FollowupBudget,
    normalize_operation_key,
)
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


def _setup_port() -> tuple[FakeClock, AgentBroker, InspectionPortAdapter, ActorContext, str]:
    clock = FakeClock("2026-12-22T00:00:00Z")
    enrollment = EnrollmentRegistry(clock)
    owner = ActorContext(actor_id="owner-a")
    scope = PolicyScope(domains=("os_services", "network_ports"), allowed_ports=(6379,), mode="read_only")
    issued = enrollment.register_target(
        owner,
        target_id="target-a",
        host_label="synthetic-web-01",
        environment_type="fixture",
        scope=scope,
        consent_expires_at=clock.now() + timedelta(hours=1),
        allowed_fields={
            "os_services": frozenset({"os_id", "version_id", "kernel_release", "architecture"}),
            "network_ports": frozenset({"protocol", "bind_address", "bind_class", "port", "owner_name"}),
        },
        capabilities=frozenset({"os_inventory", "listening_sockets", "firewall_summary"}),
        heartbeat_ttl_seconds=60,
    )
    assert enrollment.confirm_enrollment(owner, "target-a", expected_installation_id="inst-s08").ok
    proof = compute_install_proof("target-a", "inst-s08", issued.challenge_nonce)
    enrolled = enrollment.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="inst-s08",
        install_proof=proof,
    )
    assert enrolled.ok and enrolled.machine_credential is not None
    broker = AgentBroker(enrollment, clock)
    return clock, broker, InspectionPortAdapter(broker, clock), owner, enrolled.machine_credential


def _input(
    clock: FakeClock,
    *,
    agent_id: str = "inspector",
    target_id: str | None = "target-a",
    operation_id: str = "os_info",
    args: dict[str, Any] | None = None,
    request_id: str = "req-s08-001",
    nonce: str = "nonce-s08-001",
    deadline_seconds: float = 120.0,
    cancelled: bool = False,
) -> AgentInput:
    now = clock.now()
    scope = (
        PolicyScope(domains=("os_services", "network_ports"), allowed_ports=(6379,), mode="read_only")
        if target_id is not None
        else PolicyScope()
    )
    return AgentInput(
        run_id="run-a",
        agent_id=agent_id,  # type: ignore[arg-type]
        request_id=request_id,
        actor_id="owner-a",
        repo_context=RepoContext(repo_id="repo-a", ref="main", base_sha="8" * 40, declared_ports=(8000,)),
        target_id=target_id,
        operation=Operation(
            id=operation_id,
            args={} if args is None else args,
            nonce=nonce if target_id is not None else None,
            expires_at=(now + timedelta(seconds=30)) if target_id is not None else None,
            policy_revision=1 if target_id is not None else None,
        ),
        policy=Policy(
            revision=1,
            scope=scope,
            max_attempts=1,
            max_inspection_steps=DEFAULT_MAX_INSPECTION_STEPS,
            max_inspection_loops=DEFAULT_MAX_INSPECTION_LOOPS,
        ),
        deadline_at=now + timedelta(seconds=deadline_seconds),
        cancellation=Cancellation(requested=cancelled, revision=1 if cancelled else 0),
        attempt=1,
    )


def test_c2_zero_code_findings_then_disconnect_emits_gap_and_no_host_action() -> None:
    payload = run_c2()
    assert payload["scenario"] == "C2"
    assert payload["code_findings_count"] == 0
    assert payload["observations_returned"] == 1
    assert payload["followup_status"] == "unavailable"
    assert payload["host_action_invoked"] is False
    assert payload["coder_invoked"] is False
    assert payload["delivery_invoked"] is False

    step1 = payload["inspector_step1"]
    analysis = payload["infra_analysis"]
    followup = payload["inspector_followup"]
    assert step1["status"] == "completed"
    assert len(step1["observations"]) == 1
    assert "capabilities" not in step1
    assert analysis["findings"][0]["status"] == "suspected"
    assert analysis["inspection_requests"][0]["operation"]["id"] == "firewall_summary"
    assert "capabilities" not in analysis
    assert followup["coverage"][0]["status"] == "unavailable"
    assert followup["coverage"][0]["reason"]
    assert "capabilities" not in followup


def test_followup_budget_deduplicates_normalizes_and_enforces_12_steps_3_loops() -> None:
    clock = FakeClock("2026-12-22T00:00:00Z")
    now = clock.now()
    deadline = now + timedelta(seconds=120)
    budget = FollowupBudget()

    # Equivalent container_inventory args normalize to the same key.
    op_a = Operation(id="container_inventory", args={})
    op_b = Operation(id="container_inventory", args={"include_stopped": False, "container_ids": []})
    assert normalize_operation_key(op_a) == normalize_operation_key(op_b)

    assert budget.try_consume_step(op_a, now=now, deadline_at=deadline).allowed is True
    dup = budget.try_consume_step(op_b, now=now, deadline_at=deadline)
    assert dup.allowed is False and dup.reason_code == "duplicate_request_suppressed"
    assert dup.steps_used == 2  # duplicate attempt is still counted

    # Invalid operation counts toward step budget.
    inv = budget.try_consume_step(Operation(id="run_shell", args={}), now=now, deadline_at=deadline)
    assert inv.allowed is False and inv.reason_code == "invalid_operation"
    assert inv.steps_used == 3

    # Remaining 9 steps exhaust the 12-step default cap cleanly.
    for port in range(1, 10):
        d = budget.try_consume_step(
            Operation(id="listening_ports", args={"port": port}), now=now, deadline_at=deadline
        )
        assert d.allowed is True
    exhausted = budget.try_consume_step(Operation(id="os_info", args={}), now=now, deadline_at=deadline)
    assert exhausted.allowed is False and exhausted.reason_code == "step_budget_exhausted"
    assert "inspection_step_budget_exhausted" in budget.limitations

    # Loop cap stops at 3.
    for _ in range(3):
        assert budget.try_enter_loop(now=now, deadline_at=deadline).allowed is True
    loop_stop = budget.try_enter_loop(now=now, deadline_at=deadline)
    assert loop_stop.allowed is False and loop_stop.reason_code == "loop_budget_exhausted"
    assert "inspection_loop_budget_exhausted" in budget.limitations

    # filter_followups suppresses duplicates and exhausted budgets without mutating state.
    accepted, suppressed = budget.filter_followups(
        (FollowupRequest(operation=Operation(id="os_info", args={}), reason="test"),)
    )
    assert accepted == ()
    assert "inspection_loop_budget_exhausted" in suppressed


@pytest.mark.asyncio
async def test_adapter_handles_code_only_duplicates_cancellation_and_deadline() -> None:
    clock, broker, adapter, owner, cred = _setup_port()
    budget = FollowupBudget()

    # Code-only input skips target inspection with zero broker audits.
    skip_out = await adapter.run_inspector_step(
        _input(clock, agent_id="scanner", target_id=None, operation_id="code_scan"),
        owner,
        budget,
    )
    assert skip_out.status == "skipped"
    assert broker.audit_records == []

    # First os_info succeeds; duplicate second attempt is suppressed before broker dispatch.
    ok_out = await adapter.run_inspector_step(
        _input(clock, operation_id="os_info"),
        owner,
        budget,
        machine_credential=cred,
        executor_fn=lambda _: ({"os_id": "ubuntu"}, "ubuntu"),
    )
    assert ok_out.status == "completed"
    audits_before_dup = len(broker.audit_records)

    dup_out = await adapter.run_inspector_step(
        _input(clock, operation_id="os_info", request_id="req-s08-dup", nonce="nonce-s08-dup"),
        owner,
        budget,
        machine_credential=cred,
    )
    assert dup_out.status == "incomplete"
    assert dup_out.errors[0].code == "duplicate_request_suppressed"
    assert len(broker.audit_records) == audits_before_dup

    # Cancellation stops inspector and infra_analyzer cleanly.
    cancel_out = await adapter.run_inspector_step(
        _input(clock, operation_id="firewall_summary", request_id="req-s08-cancel", nonce="nonce-c", cancelled=True),
        owner,
        budget,
        machine_credential=cred,
    )
    assert cancel_out.status == "cancelled"
    cancel_infra = adapter.run_infra_analyzer(
        _input(clock, agent_id="infra_analyzer", operation_id="os_info", request_id="req-s08-ci", nonce="nonce-ci", cancelled=True),
        budget,
        observations=(),
        coverage=(),
    )
    assert cancel_infra.status == "cancelled"

    # Expired deadline stops cleanly with explicit error.
    deadline_out = await adapter.run_inspector_step(
        _input(clock, operation_id="firewall_summary", request_id="req-s08-dl", nonce="nonce-dl", deadline_seconds=-1),
        owner,
        budget,
        machine_credential=cred,
    )
    assert deadline_out.status == "incomplete"
    assert deadline_out.errors[0].code == "deadline_expired"
