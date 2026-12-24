"""Phase 2 of docs/AGENT_FIX_PLAN.md: "verified" cannot be faked, and partial fixes are labelled."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.agents import coder, reviewer, scanner, tester
from app.models.schemas import (CheckResult, Finding, Patch, Review, Run, RunCreate, RunState, ScanResult, TestReport)
from app.services import llm, patches
from app.services.orchestrator import Orchestrator, compute_partial, compute_verdict
from app.services.proc import run_cmd
from tests.test_conduit import APPROVE
from tests.test_phase1 import finding, repo

EDIT = "FILE: a.py\n<<<<<<< SEARCH\nx = 1\n=======\n{}\n>>>>>>> REPLACE\n"


@pytest.fixture(autouse=True)
def quiet_scan(monkeypatch):
    """No Semgrep here. A proposed regression test is scanned before it is added."""
    monkeypatch.setattr(coder, "scanner", SimpleNamespace(scan=AsyncMock(return_value=ScanResult(status="ok"))))


@pytest.mark.parametrize("comment", ["x = 2  # nosemgrep", "x = 2  # NOSEC", "x = 2  # noqa"])
async def test_silencing_the_scanner_is_rejected(tmp_path, monkeypatch, comment):
    work = repo(tmp_path, {"a.py": "x = 1\n"})
    monkeypatch.setattr(llm, "complete", AsyncMock(return_value=EDIT.format(comment)))
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.py")]))
    assert result.status == "failed" and (work / "a.py").read_bytes() == b"x = 1\n"
    report = await tester.run_tests(work, "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1\n+" + comment + "\n")
    assert report.checks[0].status == "failed"


def test_a_comment_the_line_already_had_is_not_silencing():
    diff = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1{}\n+x = 2{}\n"
    assert not patches.suppresses(diff.format("  # nosec B314", "  # nosec B314"))
    assert patches.suppresses(diff.format("  # nosec B314", "  # nosec"))
    assert patches.suppresses(diff.format("  # noqa", "") + diff.format("", "  # noqa").replace("a.py", "b.py"))


async def test_scanner_ignores_nosemgrep_comments(tmp_path, monkeypatch):
    run = AsyncMock(return_value=(0, '{"results": [], "errors": []}'))
    monkeypatch.setattr(scanner, "run_cmd", run)
    monkeypatch.setattr(scanner, "_resolve_semgrep", lambda: "semgrep")
    await scanner.scan(tmp_path)
    assert "--disable-nosem" in run.await_args.args[0]


async def test_existing_tests_are_read_only(tmp_path, monkeypatch):
    work = repo(tmp_path, {"a.py": "x = 1\n", "tests/test_a.py": "x = 1\n"})
    monkeypatch.setattr(llm, "complete", AsyncMock(
        return_value=EDIT.format("x = 2") + EDIT.format("x = 2").replace("a.py", "tests/test_a.py")))
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.py")]), None, True)
    assert result.status == "failed" and (work / "tests/test_a.py").read_bytes() == b"x = 1\n"


@pytest.mark.parametrize("name,kept", [
    ("tests/test_fix.py", True), ("tests/new/test_fix.py", True), ("tests/test_a.py", False),
    ("../test_fix.py", False), ("tests/conftest.py", False), (".git/test_fix.py", False), ("app.py", False),
])
async def test_only_new_test_files_may_be_created(tmp_path, monkeypatch, name, kept):
    work = repo(tmp_path, {"a.py": "x = 1\n", "tests/test_a.py": "x = 1\n"})
    reply = EDIT.format("x = 2") + f"\nNEW FILE: {name}\n<<<<<<< CONTENT\ndef test_fix():\n    assert True\n>>>>>>> END\n"
    monkeypatch.setattr(llm, "complete", AsyncMock(return_value=reply))
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.py")]), None, True)
    assert result.status == "ok", result.note
    assert (f"+++ b/{name}" in result.diff) is kept
    assert (work / "tests/test_a.py").read_bytes() == b"x = 1\n"
    # The candidate survives the whole path: undo, apply again, and commit.
    assert await patches.restore(work, "")
    assert not kept or not (work / name).exists()
    assert (await run_cmd(["git", "status", "--porcelain"], cwd=work)) == (0, "")
    assert (await patches.apply_checked(work, result.diff))[0] == 0
    names = await patches.candidate_paths(work, result.diff)
    assert len(names) == 1 + kept
    code, out = await run_cmd(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--only",
                               "-qm", "fix", "--", *names], cwd=work)
    assert code == 0, out
    assert (await run_cmd(["git", "status", "--porcelain"], cwd=work)) == (0, "")


@pytest.mark.parametrize("opening,closing", [
    ("<<<<<<< CONTENT", ">>>>>>> END"), ("<<<<<<< SEARCH\n=======", ">>>>>>> REPLACE"), ("<<<<<<< SEARCH\n=======", ">>>>>>> END")])
async def test_a_mislabelled_new_test_does_not_lose_the_fix(tmp_path, monkeypatch, opening, closing):
    work = repo(tmp_path, {"a.py": "x = 1\n"})
    reply = EDIT.format("x = 2") + f"\nNEW FILE: tests/test_fix.py\n{opening}\ndef test_fix(): pass\n{closing}\n"
    monkeypatch.setattr(llm, "complete", AsyncMock(return_value=reply))
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.py")]), None, True)
    assert result.status == "ok", result.note
    assert (work / "a.py").read_bytes() == b"x = 2\n"
    assert (work / "tests/test_fix.py").read_text() == "def test_fix(): pass\n"


async def test_a_new_test_with_a_finding_is_left_out(tmp_path, monkeypatch):
    work = repo(tmp_path, {"a.py": "x = 1\n"})
    monkeypatch.setattr(coder.scanner, "scan", AsyncMock(
        return_value=ScanResult(status="ok", findings=[finding("test_fix.py")])))
    monkeypatch.setattr(llm, "complete", AsyncMock(
        return_value=EDIT.format("x = 2") + "NEW FILE: tests/test_fix.py\n<<<<<<< CONTENT\nx\n>>>>>>> END\n"))
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.py")]), None, True)
    assert result.status == "ok" and "test_fix" not in result.diff and "left out" in result.explanation


async def test_a_second_edit_keeps_the_file_name_of_the_first(tmp_path, monkeypatch):
    work = repo(tmp_path, {"a.py": "x = 1\ny = 1\n"})
    second = EDIT.format("y = 2").replace("x = 1", "y = 1").removeprefix("FILE: a.py\n")
    monkeypatch.setattr(llm, "complete", AsyncMock(return_value=EDIT.format("x = 2") + second))
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.py")]))
    assert result.status == "ok" and (work / "a.py").read_bytes() == b"x = 2\ny = 2\n"


async def test_a_missing_package_in_one_file_keeps_the_fix_in_the_other(tmp_path, monkeypatch):
    work = repo(tmp_path, {"package.json": "{}", "a.js": "x = 1\n", "b.js": "x = 1\n"})
    monkeypatch.setattr(llm, "complete", AsyncMock(side_effect=[
        EDIT.format("x = 2").replace("a.py", "a.js"),
        EDIT.format("const c = require('csurf')").replace("a.py", "b.js")]))
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.js"), finding("b.js")]))
    assert result.status == "ok" and "+++ b/a.js" in result.diff and "csurf" not in result.diff
    assert "b.js" in result.explanation and "csurf" in result.explanation


def report(left, partial=True, suite="passed"):
    return TestReport(partial=partial, remaining_findings=left, checks=[
        CheckResult(name="patch integrity", status="passed", exit_code=0),
        CheckResult(name="security rescan", status="failed", exit_code=1),
        CheckResult(name="pytest", status=suite, exit_code=0 if suite == "passed" else 1)])


def test_partial_is_never_verified():
    left = [finding("b.py")]
    assert compute_partial(APPROVE, report(left)) and not compute_verdict(APPROVE, report(left))
    assert not compute_partial(APPROVE, report(left, suite="failed"))
    assert not compute_partial(Review(status="ok", verdict="rejected"), report(left))
    before = [finding("a.py"), finding("b.py")]
    assert tester.is_partial(before, left)
    assert not tester.is_partial(before, before)
    assert not tester.is_partial(before, [finding("c.py")])


class Partial:
    """Fixes a.py on the first attempt; b.py never yields a usable patch."""
    async def clone(self, run, dest, token=""):
        dest.mkdir()
        repo(dest, {"a.py": "x = 1\n", "b.py": "y = 1\n"})

    async def head_sha(self, work):
        return (await run_cmd(["git", "rev-parse", "HEAD"], cwd=work))[1].strip()

    async def scan(self, work):
        return ScanResult(status="ok", findings=[finding("a.py", i=1), finding("b.py", i=2)])

    async def patch(self, work, scan, feedback=None):
        if (work / "a.py").read_text() == "x = 2\n":
            return Patch(status="failed", note="no usable edit")
        (work / "a.py").write_bytes(b"x = 2\n")
        return Patch(status="ok", diff=(await run_cmd(["git", "diff"], cwd=work))[1])

    async def review(self, scan, patch):
        return APPROVE.model_copy(deep=True)

    async def test(self, work, diff):
        return report([finding("b.py", i=2)])


async def test_partial_fix_is_kept_and_labelled():
    controller = Orchestrator(Partial())
    run = controller.create(RunCreate(repo_url="https://github.com/example/example"), "123")
    run.max_attempts = 2
    await controller._execute(run)
    assert run.state == RunState.awaiting_approval, run.error
    assert run.partial and not run.verified and run.attempts == 1
    assert "not verified" in run.history[-1].note and "+x = 2" in run.patch.diff
    assert run.artifact_digest and run.commit_sha != run.base_sha


async def test_one_run_at_a_time_and_waiting_run_can_be_cancelled():
    active, peak, release = 0, 0, asyncio.Event()
    controller = Orchestrator(Partial())

    async def execute(run):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await release.wait()
        active -= 1
    controller._execute = execute
    runs = [controller.create(RunCreate(repo_url="https://github.com/example/example"), str(i)) for i in range(3)]
    for run in runs:
        await controller.start(run)
    await asyncio.sleep(0.05)
    assert active == 1 and await controller.cancel(runs[2].id)
    release.set()
    await asyncio.gather(*controller.tasks.values())
    assert peak == 1 and runs[2].state == RunState.cancelled


CSRF = "javascript.express.security.audit.express-check-csurf-middleware-usage.express-check-csurf-middleware-usage"
MANUAL = [finding("server/tests/a.test.js", i=1), finding("app.js", i=2).model_copy(update={"rule": CSRF})]


async def test_findings_it_cannot_fix_never_reach_the_models(tmp_path, monkeypatch):
    work = repo(tmp_path, {"a.py": "x = 1\n", "app.js": "x\n"})
    ask = AsyncMock(return_value=EDIT.format("x = 2"))
    monkeypatch.setattr(llm, "complete", ask)
    scan = ScanResult(status="ok", findings=[finding("a.py", i=3), *MANUAL])
    result = await coder.patch(work, scan)
    assert result.status == "ok" and ask.await_count == 1
    assert "app.js (" in result.explanation and "a.test.js (" in result.explanation  # still reported
    ask.return_value = '{"verdict": "approved", "issues": [], "summary": ""}'
    await reviewer.review(scan, result)
    asked = ask.await_args.args[1]
    assert "a.py" in asked and "csurf" not in asked and "a.test.js" not in asked


async def test_only_unfixable_findings_end_the_run_without_failing(monkeypatch):
    class Manual(Partial):
        async def scan(self, work):
            return ScanResult(status="ok", findings=MANUAL)

        async def patch(self, work, scan, feedback=None):
            return await coder.patch(work, scan, feedback)
    ask = AsyncMock()
    monkeypatch.setattr(llm, "complete", ask)
    controller = Orchestrator(Manual())
    run = controller.create(RunCreate(repo_url="https://github.com/example/example"), "123")
    await controller._execute(run)
    assert run.state == RunState.completed and run.attempts == 1 and not ask.await_count
    assert not run.verified and not run.partial and len(run.scan.findings) == 2
    assert "2 finding(s) need a manual check" in run.history[-1].note and "app.js" in run.history[-1].note
    saved = Run.model_validate_json(run.model_dump_json())
    assert all(f["manual"] for f in saved.model_dump()["scan"]["findings"])  # the page shows this


@pytest.mark.parametrize("label", ["", "a.py\n", "```python\na.py\n```\n\n```python\n"])
async def test_a_fix_without_the_file_label_goes_to_the_one_file_asked_about(tmp_path, monkeypatch, label):
    work = repo(tmp_path, {"a.py": "x = 1\n", "b.py": "x = 1\n"})
    monkeypatch.setattr(llm, "complete", AsyncMock(return_value=EDIT.format("x = 2").replace("FILE: a.py\n", label)))
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.py")]))
    assert result.status == "ok" and (work / "a.py").read_bytes() == b"x = 2\n"
    assert (work / "b.py").read_bytes() == b"x = 1\n"


@pytest.mark.parametrize("quota,shown", [("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "Daily AI limit reached"),
                                         ("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "AI limit reached")])
async def test_a_used_up_ai_limit_is_named_without_quoting_the_provider(tmp_path, monkeypatch, quota, shown):
    monkeypatch.setattr(llm.config, "LLM_API_KEY", "test-key")
    monkeypatch.setattr(llm.config, "LLM_MODEL", "gemini-test")
    monkeypatch.setattr(llm.config, "LLM_API_URL", "")
    monkeypatch.setattr(llm.asyncio, "sleep", AsyncMock())
    real = httpx.AsyncClient

    def answer(request):  # the backup models fail for another reason: the chosen model's reason must win
        code = 429 if "gemini-test" in request.url.path else 404
        return httpx.Response(code, json={"quotaId": quota, "message": "PROVIDER TEXT"})
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **options: real(transport=httpx.MockTransport(answer)))
    work = repo(tmp_path, {"a.py": "x = 1\n"})
    result = await coder.patch(work, ScanResult(status="ok", findings=[finding("a.py")]))
    assert result.status == "unavailable" and result.note.startswith(shown) and "PROVIDER" not in result.note
