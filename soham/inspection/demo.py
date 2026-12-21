"""Fixture-driven CLI entry point for local contract checks (C1 in S01).

Usage from soham/:
    .\\.venv\\Scripts\\python.exe -m inspection.demo --scenario C1

Uses a fixed UTC clock, in-memory fake HTTP transport, and recording executor.
Never imports backend startup, loads .env files, or performs network/host calls.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import httpx

from inspection.policy import (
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CONDUIT S01 synthetic scenario runner")
    parser.add_argument(
        "--scenario",
        required=True,
        choices=["C1"],
        help="Scenario to run (S01 supports C1; C2-C4 follow in later tasks).",
    )
    args = parser.parse_args(argv)
    if args.scenario == "C1":
        payload = run_c1()
    else:
        parser.error(f"Unsupported scenario: {args.scenario}")
        return 2
    print(json.dumps(payload, indent=2, sort_keys=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
