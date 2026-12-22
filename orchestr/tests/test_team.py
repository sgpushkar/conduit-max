"""Local integration tests use an isolated fixture repo, recorded facts and fake providers."""
from datetime import datetime, timedelta, timezone
import json
import asyncio
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from app import config
from app.agents import scanner, tester
from app.main import app
from app.models.schemas import RunState, RunCreate, ScanResult, CheckResult, TestReport
from app.security import sessions
from app.services.orchestrator import Orchestrator, Pipeline, PolicyError, compute_verdict
from app.services.proc import run_cmd
from app.services import team
from tests.test_conduit import Fake, APPROVE, chk
from tests.test_store import mk


BASE = "a" * 40
URL = "https://github.com/example/example"


@pytest.fixture
def recording(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    path = tmp_path / "records.json"
    row = dict(owner="123", target_id="sample", revision=1, mode="read_only", repo_url=URL,
               base_sha=BASE, expires=(now + timedelta(minutes=5)).isoformat(), domains=["os_services"],
               coverage=[dict(domain="os_services", tool="fixture", status="completed")],
               observations=[dict(id="os", target_id="sample", domain="os_services", summary="canary",
                  facts=dict(unit="example.service", user="root", no_new_privileges=False),
                  evidence_refs=[dict(id="ev", target_id="sample", ref_id="req", base_sha=BASE,
                    source_agent="inspector", source_type="command_output", captured_at=now.isoformat(),
                    excerpt_redacted="canary")])])
    path.write_text(json.dumps([row]))
    monkeypatch.setattr(config, "TARGET_RECORDS", str(path))
    return path


def client(owner):
    sid, session = sessions.new_session()
    session.user_id, session.token = owner, "fake"
    api = TestClient(app)
    api.cookies.set(sessions.COOKIE, sid)
    api.headers["X-CSRF-Token"] = session.csrf
    return api


class Local(Fake):
    async def clone(self, run, dest, token=""):
        dest.mkdir()
        (dest / "app.py").write_text("pass\n")
        for args in (["init", "-q"], ["add", "app.py"]):
            assert (await run_cmd(["git", *args], cwd=dest))[0] == 0

    async def head_sha(self, work):
        return BASE


async def test_real_team_handoff_and_revocation(recording):
    pipe = Local(APPROVE, chk("passed"), scan=ScanResult(status="ok"))
    pipe.patch = AsyncMock()
    controller = Orchestrator(pipe)
    run = controller.create(RunCreate(repo_url=URL, target_id="sample"), "123")
    run.target_pin = team.records("123")["sample"].pin()
    await controller._execute(run)
    assert run.state == RunState.completed, run.error
    assert run.inventory["languages"] == ["Python"]
    assert run.infrastructure["findings"][0]["status"] == "confirmed"
    assert run.infrastructure["proposals"][0]["status"] == "proposed"
    pipe.patch.assert_not_awaited()
    assert not run.commit_sha and not run.verified
    api, other = client("123"), client("456")
    assert [t["target_id"] for t in other.get("/api/runs/targets").json()] == [team.SAMPLE]
    assert [t["target_id"] for t in api.get("/api/runs/targets").json()] == [team.SAMPLE, "sample"]
    url = f"/api/runs/{run.id}/report?version=1.0.0"
    assert other.get(url).status_code == 404
    response = api.get(url)
    assert response.status_code == 200, response.text
    bundle = response.json()
    assert "canary" not in response.text
    assert bundle["executive_summary"]["counts_by_status"]["confirmed"] == 1
    assert bundle["remediation"]["outcomes"][0]["status"] == "unresolved"
    assert bundle["remediation"]["proposals"][0]["status"] == "proposed"
    recording.write_text("[]")
    assert api.get(url).status_code == 403
    assert not any(r["id"] == run.id for r in api.get("/api/runs").json())


@pytest.mark.parametrize("owner,url,auto", [("456", URL, False), ("123", URL + "x", False),
                                            ("demo", URL, False), ("123", URL, True)])
def test_target_rejection_precedes_network(recording, owner, url, auto):
    response = client(owner).post("/api/runs", json=dict(repo_url=url, target_id="sample", auto_pr=auto))
    assert response.status_code == 403


@pytest.mark.parametrize("route", ["approve", "approval"])
async def test_bound_approval_and_reports(route):
    controller = Orchestrator(Fake(APPROVE, chk("passed")))
    run = controller.create(RunCreate(repo_url=URL), "123")
    await controller._execute(run)
    api = client("123")
    url = f"/api/runs/{run.id}"
    assert api.get(url + "/report").json()["diff"] == "d"
    report = api.get(url + "/report?version=1.0.0").json()
    assert report["remediation"]["outcomes"][0]["status"] == "unresolved"
    assert "diff" not in report and "local_path" not in report
    body = dict(confirm=True, action="local", commit_sha=run.base_sha, attempt=1,
                diff_hash=run.artifact_digest)
    for delta in (dict(attempt=2), dict(commit_sha="different"), dict(diff_hash="other")):
        assert api.post(url + "/" + route, json={**body, **delta}).status_code == 409
    assert api.post(url + "/" + route, json=body).status_code == 200


async def test_failed_reverse_and_empty_patch(tmp_path, monkeypatch):
    monkeypatch.setattr(tester, "run_cmd", AsyncMock(side_effect=[(0, "f"), (1, "error"), (0, "")]))
    for diff in ("changed", ""):
        result = await tester.run_tests(tmp_path, diff)
        assert result.checks[0].status == "failed"
        assert not compute_verdict(APPROVE, result)


@pytest.mark.parametrize("code,raw", [(1, '{"results":[]}'), (0, '{}'), (0, '{"results":[],"errors":[{}]}')])
async def test_invalid_scanner_data(tmp_path, monkeypatch, code, raw):
    monkeypatch.setattr(scanner, "_resolve_semgrep", lambda: "fixture")
    monkeypatch.setattr(scanner, "run_cmd", AsyncMock(return_value=(code, raw)))
    assert (await scanner.scan(tmp_path)).status == "failed"


def test_integrity_and_rescan_without_behavior_are_insufficient():
    results = TestReport(checks=[CheckResult(name=k, exit_code=0, status="passed")
                                 for k in ("patch integrity", "security rescan")])
    assert not compute_verdict(APPROVE, results)


async def test_competing_workers_and_stale_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTO_PUBLISH_RELEASED", True)  # simulate a pre-hold job
    store = await mk(tmp_path)
    controller = Orchestrator(store=store)
    run = controller.create(RunCreate(repo_url=URL, auto_pr=True), "123")
    await store.save(run)
    copies = [await store.get(run.id), await store.get(run.id)]
    for copy in copies:
        controller.transition(copy, RunState.cloning)
    assert sorted(await asyncio.gather(*(store.claim_clone(copy) for copy in copies))) == [False, True]
    await store.revoke(run.id, run.user_id)
    await store.save(copies[0])
    latest = await store.get(run.id)
    assert not latest.policy["auto_pr"]
    assert "automation revoked by user" in latest.policy["actions"]


async def test_duplicate_delivery_claim_is_denied(tmp_path):
    store = await mk(tmp_path)
    controller = Orchestrator(Fake(APPROVE, chk("passed")), store=store)
    run = controller.create(RunCreate(repo_url=URL), "123")
    await controller._execute(run)
    stale = await store.get(run.id)
    assert await store.claim_delivery(run, "pr", "conduit/test", False)
    assert not await store.claim_delivery(stale, "pr", "conduit/test", False)
    with pytest.raises(PermissionError):
        await store.save(stale)


@pytest.mark.parametrize("changed", [True, False])
async def test_only_exact_reviewed_commit_can_leave_workspace(tmp_path, monkeypatch, changed):
    from app.services import orchestrator
    from app.models.schemas import Patch
    from tests.test_patch_paths import repository, patch
    await repository(tmp_path)
    run = Orchestrator().create(RunCreate(repo_url=URL))
    run.base_sha, run.commit_sha = BASE, "b" * 40
    run.patch = Patch(status="ok", diff=patch("two.txt"))
    run.artifact_digest = team.digest(run)
    calls = AsyncMock(side_effect=[(0, run.commit_sha), (0, BASE),
                                 (0, "changed" if changed else run.patch.diff), (0, "")])
    monkeypatch.setattr(orchestrator, "run_cmd", calls)
    action = Pipeline().commit_push(tmp_path, "conduit/test", "test", "fake", URL, reviewed=run)
    if changed:
        with pytest.raises(PolicyError):
            await action
        assert calls.await_count == 3
    else:
        await action
        assert calls.await_args.args[0][-1] == run.commit_sha + ":refs/heads/conduit/test"


async def test_failed_inventory_records_real_status(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(team, "inventory", AsyncMock(return_value=SimpleNamespace(status="failed", repo_context=None)))
    pipe = Local(APPROVE, chk("passed"), scan=ScanResult(status="ok"))
    controller = Orchestrator(pipe)
    run = controller.create(RunCreate(repo_url=URL), "123")
    await team.execute(run, tmp_path, pipe, controller.store,
                       clone=AsyncMock(return_value="inventory"),
                       patch=AsyncMock(), review=AsyncMock(), test=AsyncMock())
    assert run.inventory["status"] == "failed"
