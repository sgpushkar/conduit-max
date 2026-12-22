"""Read-only collector: looks at ONE server you own and writes the observations file CONDUIT reads.

Run it on that server, from orchestr/:
    python -m inspection.collect --owner 123 --target-id my-vps --repo-url https://github.com/me/app \
        --base-sha <commit> --port 80 --port 443 --unit nginx.service > records.json
Then set CONDUIT_TARGET_RECORDS to that file. It changes nothing, uses no sudo and opens no port.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys

from inspection.analyzer import analyze_infrastructure
from inspection.containers import collect_container_inventory
from inspection.dns import collect_dns_records
from inspection.executor import BoundedExecutor, CommandRunner, ExecutionRequest, RawRunnerResult
from inspection.followup import FollowupBudget
from inspection.host import collect_os_info, collect_service_metadata, collect_services_list, load_linux_fixture
from inspection.network import collect_firewall_summary, collect_listening_ports, collect_network_interfaces
from inspection.policy import (
    OPERATION_REGISTRY,
    ActorContext,
    AgentInput,
    Cancellation,
    Clock,
    Operation,
    Policy,
    PolicyScope,
    RepoContext,
    TargetRecord,
)
from inspection.proxy import collect_proxy_config_summary, collect_rate_limit_policy

COLLECTORS = {
    "os_info": collect_os_info,
    "services_list": collect_services_list,
    "service_metadata": collect_service_metadata,
    "network_interfaces": collect_network_interfaces,
    "listening_ports": collect_listening_ports,
    "firewall_summary": collect_firewall_summary,
    "proxy_config_summary": collect_proxy_config_summary,
    "rate_limit_policy": collect_rate_limit_policy,
    "dns_records": collect_dns_records,
    "container_inventory": collect_container_inventory,
}


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class HostRunner:
    """Runs the executor's fixed, already authorized commands on this machine."""

    def run(self, request: ExecutionRequest) -> RawRunnerResult:
        if request.provider_id in ("proxy_config_reader", "rate_limit_reader"):
            # The executor has already checked this path against --config.
            try:
                with Path(request.validated_args["config_path"]).open("rb") as stream:
                    return RawRunnerResult(stdout=stream.read(request.max_output_bytes + 1))
            except OSError as error:
                return RawRunnerResult(unavailable_reason=f"Config not readable: {type(error).__name__}")
        if request.kind != "argv":
            return RawRunnerResult(unavailable_reason="Not collected: this needs access to the Docker socket")
        try:
            done = subprocess.run(request.argv, env=dict(request.env), stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=request.timeout_seconds)
        except FileNotFoundError:
            return RawRunnerResult(unavailable_reason=f"{request.argv[0]} is not installed")
        except subprocess.TimeoutExpired:
            return RawRunnerResult(timed_out=True)
        return RawRunnerResult(exit_code=done.returncode, stdout=done.stdout, stderr=done.stderr)


class SampleRunner:
    """Replays the bundled made-up server. Touches nothing."""

    def run(self, request: ExecutionRequest) -> RawRunnerResult:
        data = load_linux_fixture()
        output = {
            "os_info": data["os_info_uname"],
            "service_metadata": data["service_metadata_unknown_user"],
            "listening_ports": data["ss_tulpn"],
            "firewall_summary": json.dumps(data["nft_ruleset_ok"]),
        }.get(request.operation_id)
        if output is None:
            return RawRunnerResult(unavailable_reason="Not part of the sample server")
        return RawRunnerResult(stdout=output.encode())


def collect(*, owner: str, target_id: str, repo_url: str, base_sha: str, ports=(), declared_ports=(), units=(),
            config_path=None, domain=None, hours=24, runner: CommandRunner | None = None,
            clock: Clock | None = None) -> dict:
    """Run the first checks, then the analyzer's follow-ups, within 12 steps and 3 loops."""
    clock = clock or SystemClock()
    started = clock.now()
    deadline = started + timedelta(minutes=3)
    steps = [("os_info", {}), ("listening_ports", {})] + [("service_metadata", {"unit": unit}) for unit in units]
    if config_path:
        steps.append(("proxy_config_summary", {"config_path": config_path}))
    domains = {OPERATION_REGISTRY[name].domain for name, _ in steps}
    if config_path:
        domains.add("rate_limiting")
    if domain:
        domains.add("dns_domain")
    domains = tuple(sorted(domains))
    scope = PolicyScope(domains=domains, allowed_domains=(domain,) if domain else (), allowed_ports=tuple(ports),
                        allowed_config_paths=(config_path,) if config_path else (), mode="read_only")
    fields: dict = {}
    for spec in OPERATION_REGISTRY.values():
        fields[spec.domain] = fields.get(spec.domain, frozenset()) | spec.allowed_fields
    target = TargetRecord(
        target_id=target_id, owner_id=owner, host_label=target_id, environment_type="vps",
        enrollment_status="enrolled", consent_active=True, consent_expires_at=started + timedelta(hours=hours),
        policy_revision=1, scope=scope, allowed_fields=fields, heartbeat_ttl_seconds=300, last_seen_at=started,
        capabilities=frozenset(spec.required_capability for spec in OPERATION_REGISTRY.values()))
    context = RepoContext(repo_id=repo_url, ref="HEAD", base_sha=base_sha, declared_ports=tuple(declared_ports))
    policy = Policy(revision=1, scope=scope, max_attempts=1, max_inspection_steps=12, max_inspection_loops=3)
    executor, budget, actor = BoundedExecutor(runner or HostRunner()), FollowupBudget(), ActorContext(actor_id=owner)
    observations, coverage = [], []

    while steps:
        for name, args in steps:
            now = clock.now()
            if not budget.try_consume_step(Operation(id=name, args=args), now=now, deadline_at=deadline).allowed:
                continue
            number = budget.steps_used
            request = AgentInput(
                run_id="collect", agent_id="inspector", request_id=f"{target_id}-{number}", actor_id=owner,
                repo_context=context, target_id=target_id, policy=policy, deadline_at=deadline, attempt=1,
                cancellation=Cancellation(requested=False, revision=0),
                operation=Operation(id=name, args=args, nonce=f"step-{number}", policy_revision=1,
                                    expires_at=now + timedelta(seconds=30)))
            result = COLLECTORS[name](executor, request, target, actor, clock)
            observations.extend(result.observations)
            coverage.append(result.coverage)
        analysis = analyze_infrastructure(
            target_id=target_id, repo_context=context, observations=observations, coverage=coverage,
            allowed_domains=domains, config_path=config_path, dns_domain=domain)
        wanted, _ = budget.filter_followups(analysis.inspection_requests)
        if not wanted or not budget.try_enter_loop(now=clock.now(), deadline_at=deadline).allowed:
            break
        steps = [(item.operation.id, item.operation.args) for item in wanted]

    dump = lambda rows: [row.model_dump(mode="json") for row in rows]
    return dict(owner=owner, repo_url=repo_url, base_sha=base_sha, target_id=target_id, revision=1, mode="read_only",
                expires=(started + timedelta(hours=hours)).isoformat(), domains=list(domains),
                observations=dump(observations[:64]), coverage=dump(coverage[:32]))


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect read-only facts from this server for CONDUIT")
    parser.add_argument("--owner", required=True, help="your numeric GitHub user id")
    parser.add_argument("--target-id", required=True)
    parser.add_argument("--repo-url", required=True)
    parser.add_argument("--base-sha", required=True, help="the commit the CONDUIT run will scan")
    parser.add_argument("--port", type=int, action="append", default=[], help="a port you allow it to report")
    parser.add_argument("--declared-port", type=int, action="append", default=[], help="a port your app should use")
    parser.add_argument("--unit", action="append", default=[], help="a systemd service to check")
    parser.add_argument("--config", help="absolute path of one nginx config file")
    parser.add_argument("--domain", help="your domain, for one DNS lookup")
    parser.add_argument("--hours", type=int, default=24, help="how long CONDUIT may use the file")
    a = parser.parse_args()
    row = collect(owner=a.owner, target_id=a.target_id, repo_url=a.repo_url, base_sha=a.base_sha, ports=a.port,
                  declared_ports=a.declared_port, units=a.unit, config_path=a.config, domain=a.domain, hours=a.hours)
    json.dump([row], sys.stdout, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
