"""Fixture-driven CLI entry point for local contract checks (C1 and C2).

Usage from orchestr/:
    .\\.venv\\Scripts\\python.exe -m inspection.demo --scenario C1
    .\\.venv\\Scripts\\python.exe -m inspection.demo --scenario C2

Uses a fixed UTC clock, in-memory fake HTTP transport, and recording doubles.
Never imports backend startup, loads .env files, or performs network/host calls.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import timedelta
from typing import Any

import httpx

from inspection.adapter import InspectionPortAdapter
from inspection.broker import AgentBroker
from inspection.enrollment import EnrollmentRegistry, compute_install_proof
from inspection.followup import FollowupBudget
from inspection.host import Observation
from inspection.policy import (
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
    build_fake_transport,
    load_targets_fixture,
)


def run_c1() -> dict[str, Any]:
    """Execute shared scenario C1: code-only, no target_id, complete zero-finding coverage."""
    fixed_clock_utc, _ = load_targets_fixture()
    clock = FakeClock(fixed_clock_utc)
    started_at = clock.now()
    executor = RecordingExecutor()
    http_requests: list[httpx.Request] = []
    transport = build_fake_transport(recorder=http_requests)

    # Validate the fake transport is in-memory only and unused during C1.
    with httpx.Client(transport=transport):
        agent_input = AgentInput(
            run_id="run-a",
            agent_id="scanner",
            request_id="req-c1-001",
            actor_id="owner-a",
            repo_context=RepoContext(
                repo_id="repo-a",
                ref="main",
                base_sha="0000000000000000000000000000000000000000",
                languages=("python",),
                manifests=("pyproject.toml",),
            ),
            # target_id intentionally omitted for code-only C1 run.
            operation=Operation(id="code_scan_fixture", args={}),
            policy=Policy(
                revision=1,
                scope=PolicyScope(),
                max_attempts=2,
                max_inspection_steps=0,
                max_inspection_loops=0,
            ),
            deadline_at=clock.advance(seconds=60),
            cancellation=Cancellation(requested=False, revision=0),
            attempt=1,
        )

    ended_at = started_at
    assert agent_input.target_id is None
    assert not executor.calls, "C1 must not invoke the target executor."
    assert not http_requests, "C1 must not emit outbound transport calls."

    output = AgentOutput(
        run_id=agent_input.run_id,
        request_id=agent_input.request_id,
        agent_id=agent_input.agent_id,
        status="completed",
        findings=(),
        evidence_refs=(),
        coverage=(
            Coverage(
                domain="application_sast",
                tool="fixture_c1_stub",
                version="0.1.0",
                status="completed",
                expected_count=0,
                inspected_count=0,
            ),
        ),
        errors=(),
        warnings=(),
        execution=ExecutionMeta(
            attempt=agent_input.attempt,
            started_at=started_at,
            ended_at=ended_at,
            duration_ms=0,
            agent_version="soham-s01-demo-0.1.0",
        ),
        repo_context=agent_input.repo_context,
    )
    return {
        "scenario": "C1",
        "target_work_emitted": False,
        "inspector_invoked": False,
        "coder_invoked": False,
        "delivery_invoked": False,
        "executor_calls": len(executor.calls),
        "transport_calls": len(http_requests),
        "agent_output": output.to_contract_dict(),
    }


async def _run_c2_async() -> dict[str, Any]:
    """Execute shared scenario C2: enrolled target-a, zero code findings, disconnect on follow-up."""
    clock = FakeClock("2026-12-22T00:00:00Z")
    enrollment = EnrollmentRegistry(clock)
    owner = ActorContext(actor_id="owner-a")
    scope = PolicyScope(
        domains=("network_ports",),
        allowed_ports=(6379,),
        mode="read_only",
    )
    issued = enrollment.register_target(
        owner,
        target_id="target-a",
        host_label="synthetic-web-01",
        environment_type="fixture",
        scope=scope,
        consent_expires_at=clock.now() + timedelta(hours=1),
        allowed_fields={
            "network_ports": frozenset(
                {
                    "protocol",
                    "bind_address",
                    "bind_class",
                    "port",
                    "owner_name",
                    "backend",
                    "default_inbound_policy",
                    "rules_summary",
                }
            )
        },
        capabilities=frozenset({"listening_sockets", "firewall_summary"}),
        heartbeat_ttl_seconds=60,
    )
    enrollment.confirm_enrollment(owner, "target-a", expected_installation_id="inst-c2")
    proof = compute_install_proof("target-a", "inst-c2", issued.challenge_nonce)
    enrolled = enrollment.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="inst-c2",
        install_proof=proof,
    )
    assert enrolled.ok and enrolled.machine_credential is not None

    broker = AgentBroker(enrollment, clock)
    adapter = InspectionPortAdapter(broker, clock)
    budget = FollowupBudget(max_steps=12, max_loops=3)
    repo = RepoContext(
        repo_id="repo-a",
        ref="main",
        base_sha="0000000000000000000000000000000000000000",
        languages=("python",),
        declared_ports=(8000,),
    )
    policy = Policy(
        revision=1,
        scope=scope,
        max_attempts=1,
        max_inspection_steps=12,
        max_inspection_loops=3,
    )

    step1_input = AgentInput(
        run_id="run-a",
        agent_id="inspector",
        request_id="req-c2-001",
        actor_id="owner-a",
        repo_context=repo,
        target_id="target-a",
        operation=Operation(
            id="listening_ports",
            args={"port": 6379},
            nonce="nonce-c2-001",
            expires_at=clock.now() + timedelta(seconds=30),
            policy_revision=1,
        ),
        policy=policy,
        deadline_at=clock.now() + timedelta(seconds=300),
        cancellation=Cancellation(requested=False, revision=0),
        attempt=1,
    )
    inspector_step1 = await adapter.run_inspector_step(
        step1_input,
        owner,
        budget,
        machine_credential=enrolled.machine_credential,
        executor_fn=lambda _: (
            {
                "protocol": "tcp",
                "bind_address": "0.0.0.0",
                "bind_class": "wildcard",
                "port": 6379,
                "owner_name": None,
            },
            "tcp 0.0.0.0:6379 class=wildcard owner=unknown",
        ),
    )

    obs_list = tuple(Observation.model_validate(o) for o in (inspector_step1.observations or ()))
    analyzer_input = AgentInput(
        run_id="run-a",
        agent_id="infra_analyzer",
        request_id="req-c2-002",
        actor_id="owner-a",
        repo_context=repo,
        target_id="target-a",
        operation=Operation(
            id="firewall_summary",
            args={},
            nonce="nonce-c2-002",
            expires_at=clock.now() + timedelta(seconds=30),
            policy_revision=1,
        ),
        policy=policy,
        deadline_at=clock.now() + timedelta(seconds=300),
        cancellation=Cancellation(requested=False, revision=0),
        attempt=1,
    )
    infra_analysis = adapter.run_infra_analyzer(
        analyzer_input,
        budget,
        observations=obs_list,
        coverage=inspector_step1.coverage,
    )

    # Simulate target disconnect past 60s heartbeat TTL on follow-up.
    clock.advance(seconds=61)
    followup_op = (infra_analysis.inspection_requests or ())[0]["operation"]
    followup_input = AgentInput(
        run_id="run-a",
        agent_id="inspector",
        request_id="req-c2-003",
        actor_id="owner-a",
        repo_context=repo,
        target_id="target-a",
        operation=Operation(
            id=followup_op["id"],
            args=followup_op["args"],
            nonce="nonce-c2-003",
            expires_at=clock.now() + timedelta(seconds=30),
            policy_revision=1,
        ),
        policy=policy,
        deadline_at=clock.now() + timedelta(seconds=300),
        cancellation=Cancellation(requested=False, revision=0),
        attempt=1,
    )
    inspector_followup = await adapter.run_inspector_step(
        followup_input,
        owner,
        budget,
        machine_credential=enrolled.machine_credential,
        executor_fn=lambda _: ({}, ""),
    )

    return {
        "scenario": "C2",
        "code_findings_count": 0,
        "observations_returned": len(inspector_step1.observations or ()),
        "followup_status": inspector_followup.status,
        "host_action_invoked": False,
        "coder_invoked": False,
        "delivery_invoked": False,
        "inspector_step1": inspector_step1.to_contract_dict(),
        "infra_analysis": infra_analysis.to_contract_dict(),
        "inspector_followup": inspector_followup.to_contract_dict(),
    }


def run_c2() -> dict[str, Any]:
    """Synchronous wrapper for shared scenario C2."""
    return asyncio.run(_run_c2_async())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CONDUIT S01/S08 synthetic scenario runner")
    parser.add_argument(
        "--scenario",
        required=True,
        choices=["C1", "C2"],
        help="Scenario to run (C1 and C2 implemented; C3-C4 follow in later tasks).",
    )
    args = parser.parse_args(argv)
    if args.scenario == "C1":
        payload = run_c1()
    elif args.scenario == "C2":
        payload = run_c2()
    else:
        parser.error(f"Unsupported scenario: {args.scenario}")
        return 2
    print(json.dumps(payload, indent=2, sort_keys=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
