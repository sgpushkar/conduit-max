"""Phase 3 items 11, 12 and 15 of docs/AGENT_FIX_PLAN.md: collector, follow-up loop, sample server."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app import config
from app.models.schemas import Run, RunCreate, RunState, ScanResult
from app.services import team
from app.services.orchestrator import DEMO_URL, Orchestrator
from inspection import analyzer, collect as collector
from inspection.executor import COMMAND_SPECS, RawRunnerResult
from inspection.policy import (
    ActorContext, AgentInput, Cancellation, Operation, Policy, PolicyScope, RepoContext, TargetRecord,
    authorize_target_request,
)
from tests.test_conduit import APPROVE, chk
from tests.test_team import URL, Local, client

ARGS = dict(owner="123", target_id="vps", repo_url=URL, base_sha="a" * 40)


class Exposed(collector.SampleRunner):
    def __init__(self):
        self.calls = []

    def run(self, request):
        self.calls.append(request.operation_id)
        return super().run(request)


def test_follow_up_runs_only_when_a_finding_needs_it():
    needed, quiet = Exposed(), Exposed()
    row = collector.collect(**ARGS, runner=needed)
    assert needed.calls == ["os_info", "listening_ports", "firewall_summary"]
    team.Recording.model_validate_json(json.dumps(row))
    collector.collect(**ARGS, expected_ports=(22,), runner=quiet)
    assert "firewall_summary" not in quiet.calls


def test_step_budget_is_a_hard_limit():
    runner = Exposed()
    collector.collect(**ARGS, units=[f"u{n}.service" for n in range(30)], runner=runner)
    assert len(runner.calls) == 12


def test_host_runner_reports_missing_tools_and_reads_only_the_allowed_config(tmp_path):
    row = collector.collect(**ARGS, config_path="/nonexistent/conduit.conf")
    assert not [o for o in row["observations"] if o["domain"] == "reverse_proxy"]
    assert any(c["domain"] == "reverse_proxy" and c["status"] == "unavailable" for c in row["coverage"])


def test_collector_strips_secrets():
    class Leaky(collector.SampleRunner):
        def run(self, request):
            if request.provider_id == "proxy_config_reader":
                return RawRunnerResult(stdout=b"location /a {\nproxy_set_header Authorization Bearer-canary-123456;\n}\n")
            return super().run(request)
    assert "canary" not in json.dumps(collector.collect(**ARGS, config_path="/etc/nginx/a.conf", runner=Leaky()))


async def test_sample_server_runs_the_infra_agents_on_the_fixture():
    controller = Orchestrator(Local(APPROVE, chk("passed"), scan=ScanResult(status="ok")))
    run = controller.create(RunCreate(repo_url=DEMO_URL, target_id=team.SAMPLE), "demo:1", demo=True)
    await controller._execute(run)
    assert run.state == RunState.completed, run.error
    assert run.infrastructure["findings"] and "made-up" in run.infrastructure["limitations"][0]


async def test_each_server_agent_gets_its_own_turn(monkeypatch):
    seen = []
    monkeypatch.setattr(team.event_bus, "publish", lambda run: seen.append(
        (run.state.value, bool(run.scan), None if run.infrastructure is None else "findings" in run.infrastructure)))
    controller = Orchestrator(Local(APPROVE, chk("passed"), scan=ScanResult(status="ok")))
    run = controller.create(RunCreate(repo_url=DEMO_URL, target_id=team.SAMPLE), "demo:1", demo=True)
    await controller._execute(run)
    turns = [("scanning", True, None), ("scanning", True, False), ("completed", True, True)]
    assert [s for s in seen if s in turns] == turns  # Inspector working, Infra Analyzer working, done


@pytest.mark.parametrize("url,target,status", [(DEMO_URL, "sample-server", 202), (URL, "sample-server", 403),
                                               (DEMO_URL, "other", 403)])
def test_sample_server_belongs_to_the_fixture_only(monkeypatch, url, target, status):
    from app.api import runs
    monkeypatch.setattr(runs.orch, "start", AsyncMock())
    assert client("123").post("/api/runs", json={"repo_url": url, "target_id": target}).status_code == status


class Ports(collector.SampleRunner):
    """The sample server with its own `ss` lines and firewall."""

    def __init__(self, *listeners, policy="drop", rules=()):
        self.ss = "\n".join(f'tcp LISTEN 0 1 {bind} 0.0.0.0:* users:(("{owner}",pid=1,fd=1))' for bind, owner in listeners)
        self.nft = json.dumps({"nftables": [{"chain": {"type": "filter", "hook": "input", "policy": policy}}, *(
            {"rule": {"expr": [{"match": {"left": {"payload": {"protocol": "tcp", "field": "dport"}}, "right": port}},
                               {"accept": None}]}} for port in rules)]})

    def run(self, request):
        output = {"listening_ports": self.ss, "firewall_summary": self.nft}.get(request.operation_id)
        return RawRunnerResult(stdout=output.encode()) if output else super().run(request)


def reported(runner, **options):
    """What a run reports for this server: collect, load, correlate."""
    row = team.Recording.model_validate_json(json.dumps(collector.collect(**ARGS, runner=runner, **options)))
    run = Run(id="r", repo_url=URL, user_id="123", base_sha="a" * 40)
    context = RepoContext(repo_id="r", ref="HEAD", base_sha="a" * 40)
    return team.correlate(run, row, context)["findings"]


def findings(runner, **options):
    return {(f["rule"], f["severity"], f["status"]) for f in reported(runner, **options)}


EXPOSED = ("NET-WILDCARD-EXPOSED-001", "high", "confirmed")
DROPPED = ("NET-WILDCARD-FW-DROP-001", "low", "observed")
UNKNOWN = ("NET-WILDCARD-UNKNOWN-FW-002", "medium", "suspected")


@pytest.mark.parametrize("listener,firewall,expected", [
    (("0.0.0.0:6379", "redis"), dict(policy="accept"), {EXPOSED}),
    (("8.8.4.4:6379", "redis"), dict(policy="accept"), {EXPOSED}),  # bound straight to a public address
    (("127.0.0.1:6379", "redis"), dict(policy="accept"), set()),
    (("0.0.0.0:22", "sshd"), dict(policy="accept"), {("NET-WILDCARD-EXPOSED-001", "medium", "suspected")}),
    (("0.0.0.0:22", "nc"), dict(policy="accept"), {EXPOSED}),
    (("0.0.0.0:6379", "redis"), {}, {DROPPED}),
    (("0.0.0.0:6379", "docker-proxy"), {}, {UNKNOWN}),
    (("0.0.0.0:808", "app"), dict(rules=[8080]), {DROPPED}),
    (("0.0.0.0:8005", "app"), dict(rules=[{"set": [22, {"range": [8000, 8010]}]}]), {EXPOSED}),
    (("0.0.0.0:6379", "redis"), dict(rules=[*range(1000, 1025), 6379]), {UNKNOWN}),  # the rule was cut
])
def test_unlisted_ports_reach_the_report(listener, firewall, expected):
    assert findings(Ports(listener, **firewall)) == expected


@pytest.mark.parametrize("port,owner,title,risk", [
    (22, "sshd", "SSH (port 22) is open to outside connections, which is risky", "control the whole server"),
    (22, "nc", "Port 22 (nc) is open to outside connections", "Attackers could reach this service directly"),
    (4321, "app", "Port 4321 (app) is open to outside connections", "Attackers could reach this service directly"),
    *((port, "x", f"Port {port} (x) is open to outside connections", f"Port {port} is normally")
      for port in analyzer._PORT_RISKS),
])
@pytest.mark.parametrize("firewall", [dict(policy="accept"), {}, dict(rules=[*range(1000, 1025), 9])])
def test_port_findings_say_what_could_happen(port, owner, title, risk, firewall):
    [finding] = reported(Ports((f"0.0.0.0:{port}", owner), **firewall))
    if firewall.get("policy") == "accept":
        assert finding["title"] == title
    assert risk in finding["impact"] and finding["impact"].endswith(".")  # not cut short
    assert not any("REDACTED" in finding[key] for key in ("title", "impact", "remediation_direction"))


def test_expected_ports_are_remembered_inside_the_run():
    assert findings(Ports(("0.0.0.0:6379", "redis"), policy="accept"), expected_ports=(6379,)) == set()


def test_over_the_limit_keeps_exposed_ports_and_says_so():
    local = [(f"127.0.0.1:{port}", "app") for port in range(2000, 2070)]
    row = collector.collect(**ARGS, runner=Ports(*local, ("0.0.0.0:6379", "redis"), policy="accept"))
    assert len(row["observations"]) == 64 and any(o["facts"].get("port") == 6379 for o in row["observations"])
    assert any(o["facts"].get("backend") for o in row["observations"])
    assert any(c["status"] == "incomplete" and "over the limit" in c["reason"] for c in row["coverage"])


def test_all_ports_must_be_granted_by_the_target():
    clock = collector.SystemClock()
    wide, narrow = (PolicyScope(domains=("network_ports",), all_ports=flag, allowed_ports=(443,), mode="read_only")
                    for flag in (True, False))
    now = clock.now()
    later = now + timedelta(minutes=1)
    target = TargetRecord(target_id="t", owner_id="1", host_label="t", environment_type="vps",
                          enrollment_status="enrolled", consent_active=True, consent_expires_at=later,
                          policy_revision=1, scope=narrow, heartbeat_ttl_seconds=300, last_seen_at=now,
                          allowed_fields={"network_ports": frozenset({"port"})}, capabilities=frozenset({"listening_sockets"}))
    request = AgentInput(
        run_id="r", agent_id="inspector", request_id="q", actor_id="1", target_id="t", deadline_at=later, attempt=1,
        repo_context=RepoContext(repo_id="r", ref="HEAD", base_sha="a" * 40),
        policy=Policy(revision=1, scope=wide, max_attempts=1, max_inspection_steps=1, max_inspection_loops=1),
        cancellation=Cancellation(requested=False, revision=0),
        operation=Operation(id="listening_ports", args={}, nonce="n", policy_revision=1, expires_at=later))
    actor = ActorContext(actor_id="1")
    assert authorize_target_request(request, target, actor, clock).reason_code == "scope_expansion_denied"
    assert authorize_target_request(request, target.model_copy(update={"scope": wide}), actor, clock).allowed


NOW = datetime.now(timezone.utc).replace(microsecond=0)
CHECK = """CONDUIT-SERVER-CHECK 1
time @NOW
expected 8000 9000
[os_info] exit=0
| Linux 6.8.0 x86_64
[listening_ports] exit=0
| tcp LISTEN 0 1 0.0.0.0:6379 0.0.0.0:*
[firewall_summary] exit=1
| Operation not permitted (you must be root)
[proxies] exit=0
| nginx
[nginx_config] exit=0
| block {
| upstream app {
| server 127.0.0.1:6379;
| }
| server {
| listen 443 ssl;
| ssl_protocols TLSv1.2 TLSv1.3;
| location / {
| proxy_pass http://app;
| }
| }
| }
[service_metadata app.service] exit=0
| Id=app.service
| User=root
| NoNewPrivileges=no
| ProtectSystem=no
[end]
""".replace("@NOW", f"{NOW:%Y-%m-%dT%H:%M:%SZ}")


def test_server_check_file_becomes_findings():
    runner = collector.ReplayRunner(CHECK.replace("\n", "\r\n"))
    assert runner.units == ["app.service"] and runner.taken_at == NOW
    found = findings(runner, units=runner.units, clock=collector.FixedClock(NOW), config_path=runner.config_path)
    assert found == {UNKNOWN, ("PROXY-BYPASS-001", "medium", "suspected"), ("OS-SERVICE-ROOT-UNHARDENED-001", "high", "confirmed")}


@pytest.mark.parametrize("old,new", [
    ("CHECK 1", "CHECK 2"), ("[end]\n", ""), ("[os_info]", "[shell]"), ("[os_info]", "[firewall_summary]"),
    ("| Linux", "Linux"), ("exit=0\n| Linux", "exit=x\n| Linux"), ("time 20", "time x20"),
    ("expected 8000", "expected 0"), ("expected 8000", "expected x"),
])
def test_damaged_server_check_file_is_refused(old, new):
    with pytest.raises(ValueError):
        collector.ReplayRunner(CHECK.replace(old, new, 1))


def test_server_check_text_cannot_forge_a_section():
    runner = collector.ReplayRunner(CHECK.replace("| Linux 6.8.0", "| [end]\u2028[listening_ports] exit=0 6.8.0"))
    assert len(runner.sections) == 6


@pytest.mark.parametrize("age,ok", [(0, True), (23, True), (25, False), (-1, False)])
def test_server_check_file_expires_from_when_it_was_taken(tmp_path, monkeypatch, capsys, age, ok):
    taken = datetime.now(timezone.utc) - timedelta(hours=age)
    path = tmp_path / "server.txt"
    path.write_text(CHECK.replace(f"{NOW:%Y-%m-%dT%H:%M:%SZ}", f"{taken:%Y-%m-%dT%H:%M:%SZ}"))
    monkeypatch.setattr("sys.argv", ["collect", "--owner", "1", "--target-id", "t", "--repo-url", URL,
                                     "--base-sha", "a" * 40, "--from-file", str(path)])
    if not ok:
        with pytest.raises(SystemExit):
            collector.main()
        return
    collector.main()
    row = team.Recording.model_validate_json(json.dumps(json.loads(capsys.readouterr().out)[0]))
    assert abs(row.expires - taken - timedelta(hours=24)) < timedelta(seconds=2)


def test_script_runs_the_same_commands_as_the_collector():
    script = Path(collector.__file__).with_name("server_check.sh").read_text()
    for name in ("os_info", "listening_ports", "firewall_summary", "service_metadata"):
        assert " ".join(COMMAND_SPECS[name].argv_prefix) in script


@pytest.fixture
def checks(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SERVER_CHECKS", tmp_path)
    monkeypatch.setattr(config, "OWNER_ID", "123")
    (tmp_path / "vps.txt").write_text(CHECK)
    return tmp_path


async def infra_run(pin=None, sha="a" * 40):
    pipe = Local(APPROVE, chk("passed"), scan=ScanResult(status="ok"))
    pipe.head_sha = AsyncMock(return_value=sha)
    controller = Orchestrator(pipe)
    run = controller.create(RunCreate(repo_url=URL, target_id="vps"), "123")
    run.target_pin = pin or team.servers("123")["vps"].pin()
    await controller._execute(run)
    return run


async def test_one_server_check_works_for_different_commits(checks):
    for sha in ("a" * 40, "b" * 40):
        run = await infra_run(sha=sha)
        assert run.state == RunState.completed, run.error
        assert "NET-WILDCARD-UNKNOWN-FW-002" in {f["rule"] for f in run.infrastructure["findings"]}


async def test_changed_or_expired_server_check_stops_the_run(checks):
    pin = team.servers("123")["vps"].pin()
    (checks / "vps.txt").write_text(CHECK.replace("6379", "6380"))
    assert (await infra_run(pin)).state == RunState.failed
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    (checks / "vps.txt").write_text(CHECK.replace(f"{NOW:%Y-%m-%dT%H:%M:%SZ}", f"{old:%Y-%m-%dT%H:%M:%SZ}"))
    assert "vps" not in team.servers("123") and (await infra_run(pin)).state == RunState.failed


def test_only_the_owner_sees_server_checks(checks, monkeypatch):
    (checks / "broken.txt").write_text("hello")
    (checks / "bad name.txt").write_text(CHECK)
    rows = {t["target_id"]: t for t in client("123").get("/api/runs/targets").json()}
    assert set(rows) == {team.SAMPLE, "vps", "broken"}
    assert rows["vps"]["status"] == "active" and rows["vps"]["gaps"] == ["firewall rules"]
    assert rows["broken"]["status"] == "offline"
    assert [t["target_id"] for t in client("456").get("/api/runs/targets").json()] == [team.SAMPLE]
    monkeypatch.setattr(config, "OWNER_ID", "")
    assert [t["target_id"] for t in client("123").get("/api/runs/targets").json()] == [team.SAMPLE]


@pytest.mark.parametrize("user,target,status", [("123", "vps", 202), ("123", "broken", 403), ("456", "vps", 403)])
def test_starting_a_run_with_a_server_check(checks, monkeypatch, user, target, status):
    from app.api import runs
    (checks / "broken.txt").write_text("hello")
    monkeypatch.setattr(config, "REMOTE_RUNS_RELEASED", True)
    monkeypatch.setattr(runs.orch, "start", AsyncMock())
    monkeypatch.setattr(runs.GitHub, "repo", AsyncMock(return_value={
        "id": 1, "full_name": "example/example", "default_branch": "main"}))
    response = client(user).post("/api/runs", json={"repo_url": URL, "target_id": target})
    assert response.status_code == status, response.text
    if status == 202:
        assert client(user).get(f"/api/runs/{response.json()['id']}").status_code == 200
        (checks / "vps.txt").unlink()
        assert client(user).get(f"/api/runs/{response.json()['id']}").status_code == 403


async def test_the_owner_can_still_read_past_server_runs(checks, monkeypatch):
    from app.api import runs
    from app.models.schemas import Run
    pin = team.servers("123")["vps"].pin()
    old = Run(repo_url=URL, user_id="123", target_id="vps", target_pin=pin, state=RunState.awaiting_approval, policy={"server_check": True})
    running = old.model_copy(update=dict(id="1" * 32, state=RunState.scanning))
    recorded = old.model_copy(update=dict(id="2" * 32, policy={"server_check": False}))
    foreign = old.model_copy(update=dict(id="3" * 32, user_id="456"))
    monkeypatch.setattr(runs.orch, "store", store := type(runs.orch.store)())
    monkeypatch.setattr(store, "runs", {r.id: r for r in (old, running, recorded, foreign)})
    (checks / "vps.txt").unlink()
    me = client("123")
    assert [r["id"] for r in me.get("/api/runs").json()] == [old.id]
    assert me.get(f"/api/runs/{old.id}").status_code == 200
    assert [me.get(f"/api/runs/{r.id}").status_code for r in (running, recorded, foreign)] == [403, 403, 404]
    assert me.post(f"/api/runs/{old.id}/reject").status_code == 403  # acting on it still needs a valid check
    assert client("456").get("/api/runs").json() == []
    monkeypatch.setattr(config, "OWNER_ID", "999")
    assert me.get("/api/runs").json() == []


@pytest.mark.parametrize("old,new,rule,present", [
    ("6379;", "3000;", "PROXY-BYPASS-001", False),  # forwards to a port that is not open
    ("0.0.0.0:6379", "127.0.0.1:6379", "PROXY-BYPASS-001", False),  # only the proxy can reach it
    ("expected 8000", "expected 6379", "PROXY-BYPASS-001", True),  # the app's own port is still a bypass
    ("TLSv1.2 TLSv1.3", "TLSv1 TLSv1.2", "PROXY-WEAK-TLS-001", True),
    ("| nginx\n", "| caddy\n| nginx\n", "PROXY-INCLUDES-INCOMPLETE-001", True),
    ("", "", "PROXY-INCLUDES-INCOMPLETE-001", False),
])
async def test_proxy_findings(checks, old, new, rule, present):
    (checks / "vps.txt").write_text(CHECK.replace(old, new, 1))
    run = await infra_run()
    assert run.state == RunState.completed, run.error
    assert (rule in {f["rule"] for f in run.infrastructure["findings"]}) is present


async def test_report_names_the_port(checks):
    from app.services.reports import bundle
    run = await infra_run()
    [port] = [f for f in bundle(run)["infrastructure_security"]["findings"]
              if f["title"] == "Port 6379 may be open to outside connections"]
    assert "Redis often has no login" in port["impact"] and "127.0.0.1" in port["remediation_direction"]
    for finding in run.infrastructure["findings"]:  # runs saved before these fields existed
        del finding["impact"], finding["remediation_direction"]
    assert bundle(run)["infrastructure_security"]["findings"][0]["impact"] == "See evidence"


APP = "[deployed_app] exit=0\n| Example/Example " + "a" * 40 + "\n[service_metadata"


@pytest.mark.parametrize("section,sha,expected", [
    (APP, "a" * 40, dict(status="same", repo="Example/Example", commit="a" * 40)),
    (APP, "b" * 40, dict(status="other_version", repo="Example/Example", commit="a" * 40)),
    (APP.replace("Example/Example", "someone/else"), "a" * 40, dict(status="other_repo", repo="someone/else", commit="a" * 40)),
    ("[deployed_app] exit=1\n| nothing\n[service_metadata", "a" * 40, dict(status="unknown")),
    ("[service_metadata", "a" * 40, dict(status="unknown")),
])
async def test_a_run_says_if_its_repository_is_on_the_server(checks, section, sha, expected):
    (checks / "vps.txt").write_text(CHECK.replace("[service_metadata", section))
    run = await infra_run(sha=sha)
    assert run.state == RunState.completed and run.infrastructure["deployment"] == expected
    listed = {t["target_id"]: t for t in client("123").get("/api/runs/targets").json()}["vps"]
    assert listed["installed"] == expected.get("repo")
    assert ("installed app version" in listed["gaps"]) == ("exit=1" in section)


@pytest.mark.parametrize("line", ["a/b", "a/b " + "A" * 40, "a/b/c " + "a" * 40, "<b>/x " + "a" * 40, "a/b " + "a" * 40 + "\n| more"])
def test_a_forged_app_version_is_refused(line):
    with pytest.raises(ValueError):
        collector.ReplayRunner(CHECK.replace("[service_metadata", f"[deployed_app] exit=0\n| {line}\n[service_metadata"))


async def test_the_log_shows_each_agent_and_hides_repository_tricks(checks, capsys):
    from app.models.schemas import Patch
    run = await infra_run()
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith(f"[run {run.id[:8]}] ")]
    assert [line.split("] ")[1][:15].strip() for line in lines] == [
        "Workspace", "Workspace", "Repo Analyzer", "Repo Analyzer", "Scanner", "Scanner",
        "Infra Analyzer", "Infra Analyzer", "Result"]
    assert "0 problem(s) found" in lines[5] and "completed" in lines[-1]
    run.files, run.patch = ["a\n[run fake] Result\x1b[2J", "caf\u00e9.py", "ghp_" + "a1B2" * 9], Patch(status="ok")
    team.say(run, "Coder", team._finished(run, "patch"))
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and "\x1b" not in out and out.isascii() and "ghp_a1B2" not in out
