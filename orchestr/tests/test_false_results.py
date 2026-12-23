"""A repository must not look clean or verified without evidence."""
import json
import subprocess
from unittest.mock import AsyncMock

import pytest

from app.agents import scanner, tester
from app.models.schemas import CheckResult, Finding, RunCreate, RunState, ScanResult
from app.services import coderun
from app.services.orchestrator import Orchestrator, compute_verdict
from tests.test_conduit import APPROVE, chk
from tests.test_phase3 import Local
from tests.test_team import URL


async def test_files_semgrep_left_out_are_listed(tmp_path, monkeypatch):
    for name in ("app.js", "hidden.js", "tests/a.py", "README.md", ".git/hook.py"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    monkeypatch.setattr(scanner, "_resolve_semgrep", lambda: "semgrep")
    monkeypatch.setattr(scanner, "run_cmd", AsyncMock(return_value=(0, json.dumps(
        {"results": [], "errors": [], "paths": {"scanned": ["app.js"]}}))))
    result = await scanner.scan(tmp_path)
    assert result.skipped == ["hidden.js", "tests/a.py"]
    assert result.note == "2 file(s) were not scanned: hidden.js, tests/a.py"


async def test_a_partial_scan_is_not_reported_as_clean():
    scan = ScanResult(status="ok", skipped=["app.js"], note="1 file(s) were not scanned: app.js")
    controller = Orchestrator(Local(APPROVE, chk("passed"), scan=scan))
    run = controller.create(RunCreate(repo_url=URL), demo=True)
    await controller.start(run)
    await controller.tasks[run.id]
    assert run.state == RunState.completed and "not a clean result" in run.history[-1].note


@pytest.mark.parametrize("suite,output,ok", [
    ("pytest", "3 passed, 1 skipped in 0.1s", True),
    ("pytest", "4 skipped in 0.1s", False),
    ("pytest", "1 test collected in 0.1s", False),
    ("npm test", "", False),
    ("npm test", "TODO", False),
    ("npm test", "Test Suites: 1 passed, 1 total\nTests:       2 skipped, 1 passed, 3 total", True),
    ("npm test", "Test Suites: 1 passed, 1 total\nTests:       1 todo, 1 total", False),
    ("npm test", " Test Files  1 passed (1)\n\x1b[2m      Tests \x1b[22m \x1b[32m4 passed\x1b[39m (4)", True),
    ("npm test", " Test Files  1 passed (1)\n      Tests  4 skipped (4)", False),
    ("npm test", "  3 passing (10ms)", True),
    ("npm test", "  0 passing (1ms)", False),
    ("npm test", "# tests 2\n# pass 1\n# skipped 1", True),
    ("npm test", "\u2139 tests 1\n\u2139 pass 0\n\u2139 skipped 1", False),
    ("go test", "=== RUN   TestA\n--- PASS: TestA (0.00s)\nPASS\nok  \tx\t0.1s", True),
    ("go test", "--- SKIP: TestA (0.00s)\nPASS\nok  \tx\t0.1s", False),
    ("cargo test", "test result: ok. 2 passed; 0 failed; 1 ignored", True),
    ("cargo test", "test result: ok. 0 passed; 0 failed; 1 ignored", False),
    ("mvn test", "[INFO] Tests run: 12, Failures: 0, Errors: 0, Skipped: 1", True),
    ("mvn test", "[INFO] Tests run: 1, Failures: 0, Errors: 0, Skipped: 1", False),
    ("mvn test", "[INFO] BUILD SUCCESS", False),
])
def test_only_a_test_that_passed_counts(suite, output, ok):
    assert tester.ran_a_test(suite, output) is ok


@pytest.mark.parametrize("output,verified", [("", False), ("  3 passing (10ms)", True)])
async def test_an_empty_test_command_cannot_verify_a_fix(tmp_path, monkeypatch, output, verified):
    (tmp_path / "package.json").write_text('{"scripts": {"test": "exit 0"}}')
    (tmp_path / "app.js").write_text("eval(x)\n")
    for args in (["init", "-q"], ["add", "."],
                 ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "app.js").write_text("x\n")
    diff = (await tester.run_cmd(["git", "diff"], cwd=tmp_path))[1]
    monkeypatch.setattr(coderun, "ENABLED", True)
    monkeypatch.setattr(coderun, "install", AsyncMock(return_value=""))
    monkeypatch.setattr(tester, "_suite", AsyncMock(return_value=CheckResult(
        name="npm test", status="passed", exit_code=0, output=output)))
    monkeypatch.setattr(scanner, "scan", AsyncMock(return_value=ScanResult(status="ok")))
    before = [Finding(id="F1", rule="r", severity="high", file="app.js", message="m")]
    report = await tester.run_tests(tmp_path, diff, before)
    assert compute_verdict(APPROVE, report) is verified
    # A patched file the rescan left out is not evidence either.
    scanner.scan.return_value = ScanResult(status="ok", skipped=["app.js"])
    assert not compute_verdict(APPROVE, await tester.run_tests(tmp_path, diff, before))
