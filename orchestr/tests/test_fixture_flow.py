"""Demo fixture: the verdict note, discard and token lifetime, with real Git."""
from pathlib import Path

import pytest

from app.agents import tester
from app.models.schemas import (CheckResult, Finding, Patch, Review, RunCreate, RunState,
                                ScanResult, TestReport)
from app.services.orchestrator import Orchestrator, Pipeline, PolicyError
from app.services.proc import run_cmd

SCAN = ScanResult(status="ok", findings=[Finding(id="F1", rule="r", severity="high", file="users.py", message="m")])


class Fixture(Pipeline):
    """Real clone and Git; scan, patch, review and test are stubbed."""
    suite = "passed"

    async def scan(self, work):
        return SCAN

    async def patch(self, work, scan, feedback=None):
        path = work / "users.py"
        path.write_bytes(path.read_bytes() + b"# fixed\n")
        diff = (await run_cmd(["git", "diff", "--no-ext-diff"], cwd=work))[1]
        return Patch(status="ok", diff=diff, explanation="e")

    async def review(self, scan, patch):
        return Review(status="ok", approved=True)

    async def test(self, work, diff):
        return TestReport(checks=[
            CheckResult(name="patch integrity", status="passed", exit_code=0),
            CheckResult(name="security rescan", status="passed", exit_code=0),
            CheckResult(name="pytest", status=self.suite, exit_code=0 if self.suite == "passed" else 125,
                        output="" if self.suite == "passed" else "image missing")])


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.WORKSPACE_DIR", tmp_path)


async def go(pipe, token=""):
    orch = Orchestrator(pipe)
    run = orch.create(RunCreate(repo_url="https://github.com/a/b"), demo=True, token=token)
    await orch.start(run, token)
    await orch.tasks[run.id]
    return orch, run


async def git(work, *args):
    return (await run_cmd(["git", *args], cwd=work))[1].strip()


async def test_unavailable_check_is_named_in_final_note():
    pipe = Fixture()
    pipe.suite = "unavailable"
    _, run = await go(pipe)
    assert run.state == RunState.completed and not run.verified
    assert run.history[-1].note == "Not verified: pytest unavailable (image missing)"


async def test_missing_image_is_named(tmp_path, monkeypatch):
    async def missing(args, **kwargs):
        return 125, "No such image"

    monkeypatch.setattr(tester, "run_cmd", missing)
    monkeypatch.setattr(tester.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(tester.config, "ALLOW_DOCKER_TESTS", True)
    check = await tester._suite(Path("snapshot"), ("pytest", "conduit-python:3.12", "python -m pytest -q"), [])
    assert check.status == "unavailable" and "conduit-python:3.12" in check.output


async def test_discard_restores_the_fixture():
    orch, run = await go(Fixture())
    assert run.state == RunState.awaiting_approval, run.error
    work = Path(run.local_path)
    assert "# fixed" in (work / "users.py").read_text()
    await orch.reject(run)
    assert run.state == RunState.rejected
    assert await git(work, "branch", "--show-current") == "main"
    assert not await git(work, "branch", "--list", run.branch)
    assert "# fixed" not in (work / "users.py").read_text()


async def test_failed_checkout_records_no_rejection():
    orch, run = await go(Fixture())
    await git(Path(run.local_path), "branch", "-m", "main", "elsewhere")
    with pytest.raises(PolicyError) as error:
        await orch.reject(run)
    assert error.value.status == 409 and run.state == RunState.awaiting_approval


async def test_token_is_dropped_after_a_run():
    orch, run = await go(Fixture(), token="t")
    assert run.id not in orch._tokens
