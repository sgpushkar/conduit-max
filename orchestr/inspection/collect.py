"""Read-only collector: looks at ONE server you own and writes the observations file CONDUIT reads.

Run it on that server, from orchestr/:
    python -m inspection.collect --owner 123 --target-id my-vps --repo-url https://github.com/me/app \
        --base-sha <commit> --expected-port 80 --expected-port 443 --unit nginx.service > records.json
Then set CONDUIT_TARGET_RECORDS to that file. It changes nothing, uses no sudo and opens no port.

No Python on the server? Run inspection/server_check.sh there and add --from-file server.txt here instead of --unit.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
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
    Coverage,
    Operation,
    Policy,
    PolicyScope,
    RepoContext,
    TargetRecord,
)
from inspection.proxy import _parse_nginx_proxy_text, collect_proxy_config_summary, collect_rate_limit_policy

MAX_OBSERVATIONS = 64  # the most a Recording accepts
MAX_FILE_BYTES = 1024 * 1024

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


class ReplayRunner:
    """Replays what server_check.sh printed. The file is untrusted, so anything unexpected is refused."""

    def __init__(self, text: str):
        lines = [line.removesuffix("\r") for line in text.removeprefix("\ufeff").rstrip("\r\n").split("\n")]
        if lines[0] != "CONDUIT-SERVER-CHECK 1" or lines[-1] != "[end]" or len(lines) < 4:
            raise ValueError("not a complete server check file")
        self.taken_at = datetime.strptime(lines[1], "time %Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        expected = re.fullmatch(r"expected (none|\d{1,5}(?: \d{1,5})*)", lines[2], re.ASCII)
        if not expected:
            raise ValueError("unexpected line in the server check file")
        self.expected_ports = tuple(int(port) for port in expected[1].split() if port != "none")
        if not all(1 <= port <= 65535 for port in self.expected_ports):
            raise ValueError("invalid port in the server check file")
        self.sections: dict[str, tuple[str, list[str]]] = {}
        body = None
        for line in lines[3:-1]:
            if line.startswith("| ") and body is not None:
                body.append(line[2:])
                continue
            header = re.fullmatch(r"\[(os_info|listening_ports|firewall_summary|proxies|nginx_config|deployed_app|service_metadata [\w@.:-]+)\] "
                                  r"(missing|exit=\d{1,3})", line, re.ASCII)
            if not header or header[1] in self.sections:
                raise ValueError("unexpected line in the server check file")
            body = []
            self.sections[header[1]] = (header[2], body)
        names = " ".join(self.sections.get("proxies", ("", []))[1]).split()
        if not set(names) <= {"nginx", "caddy", "traefik", "haproxy", "apache2", "httpd"}:
            raise ValueError("unexpected proxy in the server check file")
        self.proxies = names
        # A label for the finding. The script printed the config, so nothing is opened here.
        self.config_path = f"/etc/{names[0]}" if names else None
        self.deployed = None  # (GitHub "owner/name", commit) of the app folder, when the script was given one
        status, body = self.sections.get("deployed_app", ("", []))
        if status == "exit=0":
            app = re.fullmatch(r"([A-Za-z0-9-]{1,39}/[\w.-]{1,100}) ([0-9a-f]{40})", "\n".join(body), re.ASCII)
            if not app:
                raise ValueError("unexpected app version in the server check file")
            self.deployed = app.groups()
        self.units = [name.split()[1] for name in self.sections if " " in name]
        labels = {"os_info": "system version", "listening_ports": "open ports", "firewall_summary": "firewall rules"}
        if "deployed_app" in self.sections:
            labels["deployed_app"] = "installed app version"
        if names:
            labels["nginx_config"] = "proxy configuration"
        self.gaps = [labels.get(name) or name.replace("service_metadata", "service")
                     for name in [*labels, *(n for n in self.sections if n not in labels and n != "proxies")]
                     if self.sections.get(name, ("",))[0] != "exit=0"]

    @classmethod
    def load(cls, path: Path, *, hours: int = 24, now: datetime) -> ReplayRunner:
        with path.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("server check file is too large")
        check = cls(raw.decode("utf-8", errors="replace"))
        if not timedelta(minutes=-5) <= now - check.taken_at < timedelta(hours=hours):
            raise ValueError("the server check is too old, or the server's clock is ahead: run it again")
        check.taken_at = min(check.taken_at, now)  # a small clock lead is ignored
        check.digest = hashlib.sha256(raw).hexdigest()
        return check

    def _proxy(self) -> RawRunnerResult:
        status, body = self.sections.get("nginx_config", ("", []))
        read = status == "exit=0"
        facts = _parse_nginx_proxy_text("\n".join(body)) if read else {}
        # `nginx -T` expands includes, so the view is complete unless another proxy runs too.
        facts.update(software=", ".join(self.proxies), includes_complete=True if read and self.proxies == ["nginx"] else None)
        return RawRunnerResult(stdout=json.dumps(facts).encode())

    def run(self, request: ExecutionRequest) -> RawRunnerResult:
        if request.provider_id == "proxy_config_reader":
            return self._proxy()
        name = " ".join([request.operation_id, *request.validated_args.get("unit", "").split()])
        status, body = self.sections.get(name, ("", []))
        if status in ("", "missing"):
            return RawRunnerResult(unavailable_reason="Tool is not installed" if status else "Not in the server check")
        code, output = int(status.removeprefix("exit=")), "\n".join(body).encode()
        if code == 124:
            return RawRunnerResult(timed_out=True)
        return RawRunnerResult(exit_code=code, stderr=output) if code else RawRunnerResult(stdout=output)


class FixedClock:
    def __init__(self, time: datetime):
        self.time = time

    def now(self) -> datetime:
        return self.time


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


def collect(*, owner: str, target_id: str, repo_url: str, base_sha: str, expected_ports=(), units=(),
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
    scope = PolicyScope(domains=domains, allowed_domains=(domain,) if domain else (), all_ports=True,
                        allowed_config_paths=(config_path,) if config_path else (), mode="read_only")
    fields: dict = {}
    for spec in OPERATION_REGISTRY.values():
        fields[spec.domain] = fields.get(spec.domain, frozenset()) | spec.allowed_fields
    target = TargetRecord(
        target_id=target_id, owner_id=owner, host_label=target_id, environment_type="vps",
        enrollment_status="enrolled", consent_active=True, consent_expires_at=started + timedelta(hours=hours),
        policy_revision=1, scope=scope, allowed_fields=fields, heartbeat_ttl_seconds=300, last_seen_at=started,
        capabilities=frozenset(spec.required_capability for spec in OPERATION_REGISTRY.values()))
    context = RepoContext(repo_id=repo_url, ref="HEAD", base_sha=base_sha, declared_ports=tuple(expected_ports))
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

    # When over the limit, loopback listeners go first: they are the least exposed.
    observations.sort(key=lambda o: "port" in o.facts and 1 + (o.facts.get("bind_class") == "loopback"))
    if len(observations) > MAX_OBSERVATIONS:
        coverage.append(Coverage(domain=observations[MAX_OBSERVATIONS].domain, tool="collect", status="incomplete",
                                 reason=f"{len(observations) - MAX_OBSERVATIONS} observation(s) over the limit"))

    dump = lambda rows: [row.model_dump(mode="json") for row in rows]
    return dict(owner=owner, repo_url=repo_url, base_sha=base_sha, target_id=target_id, revision=1, mode="read_only",
                expires=(started + timedelta(hours=hours)).isoformat(), domains=list(domains),
                observations=dump(observations[:MAX_OBSERVATIONS]), coverage=dump(coverage[:32]),
                expected_ports=list(expected_ports))


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect read-only facts from this server for CONDUIT")
    parser.add_argument("--owner", required=True, help="your numeric GitHub user id")
    parser.add_argument("--target-id", required=True)
    parser.add_argument("--repo-url", required=True)
    parser.add_argument("--base-sha", required=True, help="the commit the CONDUIT run will scan")
    parser.add_argument("--expected-port", type=int, action="append", default=[],
                        help="a port you meant to open; every other open port is reported too")
    parser.add_argument("--unit", action="append", default=[], help="a systemd service to check")
    parser.add_argument("--config", help="absolute path of one nginx config file")
    parser.add_argument("--domain", help="your domain, for one DNS lookup")
    parser.add_argument("--from-file", help="output of server_check.sh, instead of checking this machine")
    parser.add_argument("--hours", type=int, default=24, help="how long CONDUIT may use the file")
    a = parser.parse_args()
    runner, clock, units, expected, config_path = None, SystemClock(), a.unit, a.expected_port, a.config
    if a.from_file:
        if a.unit or a.config or a.domain:
            parser.error("--unit, --config and --domain check this machine; they do not work with --from-file")
        try:
            runner = ReplayRunner.load(Path(a.from_file), hours=a.hours, now=clock.now())
        except (OSError, ValueError) as error:
            parser.error(str(error))
        # Facts keep the time they were taken, so the file expires from then.
        clock, units, expected = FixedClock(runner.taken_at), runner.units, [*expected, *runner.expected_ports]
        config_path = runner.config_path
    row = collect(owner=a.owner, target_id=a.target_id, repo_url=a.repo_url, base_sha=a.base_sha, expected_ports=expected,
                  units=units, runner=runner, clock=clock, config_path=config_path, domain=a.domain, hours=a.hours)
    json.dump([row], sys.stdout, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
