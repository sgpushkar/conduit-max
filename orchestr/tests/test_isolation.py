"""Inert local repositories and synthetic secrets only. Never run a real host suite."""
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app import config
from app.agents import scanner, tester
from app.models.schemas import RunCreate, RunState, ScanResult
from app.services import proc
from app.services.orchestrator import Orchestrator, Pipeline, _auth_env
from tests.test_conduit import APPROVE, Fake, chk
from tests.test_team import URL, client


async def candidate(root):
    (root / "package.json").write_text('{"scripts":{"test":"node app.js"}}')
    (root / "app.js").write_text("void 0;\n")
    (root / "example.py").write_text("x = 1\n")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=test", "-c",
                                                "user.email=test@example.invalid", "commit", "-qm", "fixture"]):
        code, message = await proc.run_cmd(["git", *args], cwd=root)
        assert code == 0, (args, message)
    (root / "app.js").write_text("void 1;\n")
    (root / "example.py").write_text("x = 2\n")
    (root / "untracked").write_text("private fixture")
    return (await proc.run_cmd(["git", "diff"], cwd=root))[1]


@pytest.fixture
def clean_scan(monkeypatch):
    monkeypatch.setattr(scanner, "scan", AsyncMock(return_value=ScanResult(status="ok")))


@pytest.mark.parametrize("docker", [False, True])
async def test_unsafe_flags_cannot_enable_host_or_network(tmp_path, monkeypatch, clean_scan, docker):
    diff = await candidate(tmp_path)
    monkeypatch.setattr(config, "ALLOW_HOST_TESTS", True)
    monkeypatch.setattr(config, "ALLOW_DOCKER_DEPENDENCY_INSTALL", True)
    monkeypatch.setattr(config, "ALLOW_DOCKER_TESTS", docker)
    which = tester.shutil.which
    monkeypatch.setattr(tester.shutil, "which", lambda name, **kw: "docker" if name == "docker" else which(name, **kw))
    calls = []

    async def observe(args, **kw):
        if args[0] == "git":
            return await proc.run_cmd(args, **kw)
        calls.append(args)
        return 125, "cannot connect to the docker daemon"

    monkeypatch.setattr(tester, "run_cmd", observe)
    report = await tester.run_tests(tmp_path, diff)
    assert all(cmd[0] == "docker" and "--network" in cmd and "none" in cmd for cmd in calls)
    assert len(calls) == int(docker)
    assert report.checks[-1].status == "unavailable"


def test_child_credentials_are_scoped(monkeypatch, tmp_path):
    for key in ("DATABASE_URL", "GITHUB_TOKEN", "LLM_API_KEY", "PYTHONPATH", "SSH_AUTH_SOCK",
                "GIT_ASKPASS", "NODE_OPTIONS", "AWS_SECRET_ACCESS_KEY", "UNEXPECTED_SECRET"):
        monkeypatch.setenv(key, "synthetic-secret")
    seen = []
    monkeypatch.setattr(proc, "public_address", lambda _: "93.184.216.34")
    def capture(args, **kw):
        if "help" in args:
            assert "GIT_CONFIG_VALUE_0" not in kw["env"]
            return proc.subprocess.CompletedProcess(args, 0, b"http.curloptResolve\n")
        if "clone" in args:
            assert "http.curloptResolve=github.com:443:93.184.216.34" in args
            assert "http.followRedirects=false" in args
        seen.append(kw["env"])
        return proc.subprocess.CompletedProcess(args, 0, b"")
    monkeypatch.setattr(proc.subprocess, "run", capture)
    proc._sync_run(["git", "status"], tmp_path, 1, None)
    assert seen and "synthetic-secret" not in seen[0].values()
    assert seen[0]["GIT_TERMINAL_PROMPT"] == "0"
    assert proc._sync_run(["git", "status"], tmp_path, 1, _auth_env("fixture"))[0] != 0
    assert proc._sync_run(["git", "clone", "--", URL, "repo"], tmp_path, 1, _auth_env("fixture"))[0] == 0
    assert len(seen) == 2 and "GIT_CONFIG_VALUE_0" in seen[-1]


@pytest.mark.parametrize("tamper", [False, True])
async def test_disposable_snapshot_and_identity(tmp_path, monkeypatch, clean_scan, tamper):
    diff = await candidate(tmp_path)
    monkeypatch.setattr(config, "ALLOW_DOCKER_TESTS", True)
    which = tester.shutil.which
    monkeypatch.setattr(tester.shutil, "which", lambda name, **kw: "docker" if name == "docker" else which(name, **kw))
    mounts = []

    async def fake(args, **kw):
        if args[0] == "git":
            return await proc.run_cmd(args, **kw)
        if args[0] != "docker":
            return 0, ""
        assert "--pull=never" in args and "--read-only" in args
        assert args[args.index("--network")+1] == "none"
        mount = args[args.index("--mount")+1]
        assert "readonly" in mount
        path = Path(mount.split("src=")[1].split(",")[0])
        mounts.append(path)
        assert path != tmp_path and not (path / ".git").exists()
        assert not (path / "untracked").exists()
        assert (path / "app.js").read_bytes() == (tmp_path / "app.js").read_bytes()
        if tamper:
            (tmp_path / "app.js").write_text("void 2;\n")
        return 0, "1 passing"

    monkeypatch.setattr(tester, "run_cmd", fake)
    report = await tester.run_tests(tmp_path, diff)
    assert mounts and not mounts[0].exists()
    assert report.checks[-1].status == ("failed" if tamper else "passed")


def test_untrusted_admission_denied_before_provider(monkeypatch):
    from app.api import runs
    lookup = AsyncMock(return_value={})
    start = AsyncMock()
    monkeypatch.setattr(runs.GitHub, "repo", lookup)
    monkeypatch.setattr(runs.orch, "start", start)
    response = client("123").post("/api/runs", json={"repo_url": URL})
    assert response.status_code == 403
    lookup.assert_not_called()
    start.assert_not_called()


async def test_queued_remote_clone_denied(tmp_path, monkeypatch):
    import importlib
    module = importlib.import_module("app.services.orchestrator")
    command = AsyncMock(return_value=(0, ""))
    monkeypatch.setattr(module, "run_cmd", command)
    run = Orchestrator().create(RunCreate(repo_url=URL))
    with pytest.raises(PermissionError):
        await Pipeline().clone(run, tmp_path / "repo")
    command.assert_not_called()


async def test_stale_automation_policy_cannot_publish(monkeypatch):
    controller = Orchestrator(Fake(APPROVE, chk("passed")))
    run = controller.create(RunCreate(repo_url=URL, auto_pr=True))
    run.policy["auto_pr"] = True
    publish = AsyncMock()
    monkeypatch.setattr(controller, "publish", publish)
    await controller._execute(run)
    assert run.state == RunState.awaiting_approval
    publish.assert_not_called()

@pytest.mark.parametrize("url", ["http://127.0.0.1/fixture", "https://github.com/a/../b",
                                 "https://github.com/a/b?token=test", "file:///test",
                                 "https://github.com@localhost/a/b", "https://169.254.169.254/a/b"])
def test_branch_admission_rejects_invalid_urls_without_io(monkeypatch, url):
    from app.api import repos
    git = AsyncMock(return_value=(1, ""))
    provider = AsyncMock(return_value=[])
    monkeypatch.setattr(repos, "run_cmd", git, raising=False)
    monkeypatch.setattr(repos.GitHub, "branches", provider)
    response = client("123").get("/api/repositories/branches-by-url", params={"repo_url": url})
    assert response.status_code == 422
    git.assert_not_called()
    provider.assert_not_called()


def test_fixture_only_preflight_and_manual_policy(monkeypatch):
    from app.api import runs
    from app.services.orchestrator import DEMO_URL
    provider = AsyncMock(return_value={})
    start = AsyncMock()
    monkeypatch.setattr(runs.GitHub, "repo", provider)
    monkeypatch.setattr(runs.orch, "start", start)
    c = client("test-fixture-owner")
    response = c.post("/api/runs", json={"repo_url": DEMO_URL})
    assert response.status_code == 202 and response.json()["demo"]
    assert start.await_args.args[1] == ""
    assert c.post("/api/runs", json={"repo_url": DEMO_URL, "auto_pr": True}).status_code == 403
    assert start.await_count == 1
    provider.assert_not_called()


def test_workspaces_never_listed_without_ownership(monkeypatch):
    from app.api import repos
    listing = AsyncMock(return_value=[])
    monkeypatch.setattr(repos, "get_local_workspaces", listing)
    monkeypatch.setattr(repos.GitHub, "repos", AsyncMock(return_value=[]))
    api = client("other")
    api.post("/auth/guest")
    assert api.get("/api/repositories").status_code == 200
    listing.assert_not_called()
    assert client("authenticated").get("/api/repositories").status_code == 200
    listing.assert_awaited_once_with("authenticated")

async def test_staged_content_outside_the_reviewed_diff_fails(tmp_path, monkeypatch, clean_scan):
    diff = await candidate(tmp_path)
    assert (await proc.run_cmd(["git", "add", "untracked"], cwd=tmp_path))[0] == 0
    monkeypatch.setattr(config, "ALLOW_DOCKER_TESTS", False)
    report = await tester.run_tests(tmp_path, diff)
    assert report.checks[0].status == "failed"
    scanner.scan.assert_not_called()


async def test_changed_sandbox_input_after_rescan_fails(tmp_path, monkeypatch):
    diff = await candidate(tmp_path)
    async def mutate(snapshot):
        (snapshot / "app.js").write_text("void 9;")
        return ScanResult(status="ok")
    monkeypatch.setattr(scanner, "scan", mutate)
    monkeypatch.setattr(config, "ALLOW_DOCKER_TESTS", False)
    report = await tester.run_tests(tmp_path, diff)
    assert report.checks[0].status == "failed"


async def test_unavailable_for_no_supported_suite(tmp_path, clean_scan):
    diff = await candidate(tmp_path)
    assert (await proc.run_cmd(["git", "rm", "package.json"], cwd=tmp_path))[0] == 0
    assert (await proc.run_cmd(["git","-c","user.name=t","-c","user.email=t@t",
                                "commit","-qm","no suite"], cwd=tmp_path))[0] == 0
    report = await tester.run_tests(tmp_path, diff)
    assert report.checks[-1].status == "unavailable"
