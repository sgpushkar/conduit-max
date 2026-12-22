"""Phase 3 items 11, 12 and 15 of docs/AGENT_FIX_PLAN.md: collector, follow-up loop, sample server."""
import json

import pytest

from app.models.schemas import RunCreate, RunState, ScanResult
from app.services import team
from app.services.orchestrator import DEMO_URL, Orchestrator
from inspection import collect as collector
from inspection.executor import RawRunnerResult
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
    row = collector.collect(**ARGS, ports=(22, 443), runner=needed)
    assert needed.calls == ["os_info", "listening_ports", "firewall_summary"]
    team.Recording.model_validate_json(json.dumps(row))
    collector.collect(**ARGS, ports=(443,), runner=quiet)
    assert "firewall_summary" not in quiet.calls


def test_step_budget_is_a_hard_limit():
    runner = Exposed()
    collector.collect(**ARGS, ports=(22,), units=[f"u{n}.service" for n in range(30)], runner=runner)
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


@pytest.mark.parametrize("url,target,status", [(DEMO_URL, "sample-server", 202), (URL, "sample-server", 403),
                                               (DEMO_URL, "other", 403)])
def test_sample_server_belongs_to_the_fixture_only(monkeypatch, url, target, status):
    from unittest.mock import AsyncMock
    from app.api import runs
    monkeypatch.setattr(runs.orch, "start", AsyncMock())
    assert client("123").post("/api/runs", json={"repo_url": url, "target_id": target}).status_code == status
