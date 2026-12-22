"""Phase 1 of docs/AGENT_FIX_PLAN.md: the code agents work on real repositories."""
import subprocess

import pytest

from app import config
from app.agents import coder, scanner, tester
from app.models.schemas import Finding, ScanResult
from app.services import llm


def finding(file, line=1, i=1):
    return Finding(id=f"F{i}", rule="r", severity="high", file=file, line=line, message="m", evidence="")


def repo(tmp_path, files):
    for name, content in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(content.encode())
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    return tmp_path


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(config, "LLM_API_KEY", "fixture-canary-987654")
    monkeypatch.setattr(config, "LLM_MODEL", "gemini-fixture")


@pytest.mark.parametrize("line", [
    "const password = req.body.password;",
    'token = request.headers["authorization"]',
    'SECRET = os.environ["SECRET_KEY"]',
    "const apiKey = process.env.API_KEY",
    'q = "SELECT * FROM u WHERE password=\'" + pw + "\'"',
])
async def test_code_mentioning_secrets_passes_through(line, model, monkeypatch):
    sent = []

    async def request(system, user):
        sent.append(user)
        return user
    monkeypatch.setattr(llm, "_request", request)
    assert await llm.complete("s", line) == line
    assert sent == [line]


async def test_secret_values_stay_local_and_are_restored(model, monkeypatch):
    source = 'password = "hunter2-real"\nkey = "AKIAABCDEFGHIJKLMNOP"\n'
    sent = []

    async def request(system, user):
        sent.append(system + user)
        return user
    monkeypatch.setattr(llm, "_request", request)
    assert await llm.complete("s", source) == source
    assert "hunter2-real" not in sent[0] and "AKIAABCDEFGHIJKLMNOP" not in sent[0]


async def test_invented_placeholder_is_rejected(model, monkeypatch):
    async def request(system, user):
        return 'x = "__CONDUIT_SECRET_9__"'
    monkeypatch.setattr(llm, "_request", request)
    with pytest.raises(llm.LLMUnavailable):
        await llm.complete("s", "x = 1")


def test_node_project_with_tests_folder_uses_npm(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.test.js").write_text("")
    assert tester.detect(tmp_path)[0] == "npm test"


def test_python_project_with_package_json_uses_pytest(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("")
    assert tester.detect(tmp_path)[0] == "pytest"


async def test_one_bad_file_does_not_block_the_others(tmp_path, monkeypatch):
    work = repo(tmp_path, {"a.py": "x = 1\n", ".env": "y = 1\n", "b.py": "z = 1\n"})

    async def complete(system, user):
        if "Target File: a.py" in user:
            return "nothing useful"
        return "FILE: b.py\n<<<<<<< SEARCH\nz = 1\n=======\nz = 2\n>>>>>>> REPLACE\n---EXPLANATION---\nfixed"
    monkeypatch.setattr(llm, "complete", complete)
    result = await coder.patch(work, ScanResult(status="ok", findings=[
        finding("a.py", i=1), finding(".env", i=2), finding("b.py", i=3)]))
    assert result.status == "ok", result.note
    assert "+z = 2" in result.diff
    assert "a.py" in result.explanation and ".env" in result.explanation


async def test_parse_errors_are_reported_not_fatal(tmp_path, monkeypatch):
    out = ('{"results": [], "errors": [{"level": "warn", "path": "bad\\\\x.js", "message": "Syntax error"}]}')

    async def run_cmd(cmd, **kw):
        return 0, out
    monkeypatch.setattr(scanner, "run_cmd", run_cmd)
    monkeypatch.setattr(scanner, "_resolve_semgrep", lambda: "semgrep")
    result = await scanner.scan(tmp_path)
    assert result.status == "ok" and result.unparsed == ["bad/x.js"] and "1 file" in result.note


def test_large_file_context_is_copyable():
    content = "".join(f"value_{n} = {n}\n" for n in range(2000))
    window = coder.extract_windowed_context(content, [finding("a.py", line=1000)])
    assert "\nvalue_999 = 999\n" in window


def test_reviewer_sees_the_changed_part_of_a_large_file(tmp_path):
    from app.agents.reviewer import _changed_file_excerpts
    (tmp_path / "a.py").write_text("".join(f"value_{n} = {n}\n" for n in range(2000)))
    excerpt = _changed_file_excerpts(tmp_path, "+++ b/a.py\n@@ -1500,1 +1500,1 @@\n")
    assert "value_1499 = 1499" in excerpt


FAILS = "FAILED tests/test_a.py::test_old - boom\n1 failed, 3 passed in 0.1s\n"


@pytest.mark.parametrize("before,after,ok", [
    (FAILS, FAILS, True),
    (FAILS, "FAILED tests/test_a.py::test_new - boom\n1 failed, 3 passed in 0.1s\n", False),
    (FAILS, "FAILED tests/test_a.py::test_old - boom\n1 failed, 2 passed in 0.1s\n", False),
    ("crash", "crash", False),
])
def test_only_new_failures_count(before, after, ok):
    assert tester.only_known_failures(before, after) is ok


async def test_real_prompts_are_accepted(model, monkeypatch):
    from app.agents import reviewer

    async def request(system, user):
        return "ok"
    monkeypatch.setattr(llm, "_request", request)
    for prompt in (coder.SYS, reviewer.SYS):
        assert await llm.complete(prompt, 'password = "hunter2-real"') == "ok"
