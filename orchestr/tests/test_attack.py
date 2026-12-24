"""The attack replay. The harness really runs here, on small fixtures written in this file."""
import asyncio
import subprocess
import sys

import pytest

from app.agents import attacker, tester
from app.models.schemas import (AttackReport, CheckResult, Finding, Patch, Review, RunCreate, RunState, ScanResult,
                                TestReport)
from app.services import llm
from app.services.orchestrator import Orchestrator, compute_verdict

VULNERABLE = '''def find(db, name):
    return db.execute("SELECT name FROM users WHERE name = '%s'" % name).fetchall()
'''
FIXED = VULNERABLE.replace("'%s'\" % name", "?\", (name,)")
SCRIPT = '''import sqlite3
from users import find
PAYLOAD = "' OR '1'='1"
def _db():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE users (name TEXT)")
    db.executemany("INSERT INTO users VALUES (?)", [("ann",), ("bob",)])
    return db
def normal():
    rows = find(_db(), "ann")
    return rows == [("ann",)], str(rows)
def attack():
    rows = find(_db(), PAYLOAD)
    return len(rows) == 2, str(rows)
'''
SQL = Finding(id="1", rule="python.lang.security.audit.formatted-sql-query.formatted-sql-query", severity="high",
              file="users.py", line=2, message="SQL built from text")
SCAN = ScanResult(status="ok", findings=[SQL])


def reply(script, number=1):
    return f"ATTACK {number}: Read every user\n<<<<<<< CODE\n{script}\n>>>>>>> END"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    (root / "users.py").write_text(VULNERABLE, newline="\n")
    for args in (["init", "-q"], ["config", "core.autocrlf", "false"], ["add", "."],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=root, check=True)

    async def suite(snapshot, suite, javascript):
        done = subprocess.run([sys.executable, attacker.SCRIPT], cwd=snapshot, capture_output=True, text=True)
        return CheckResult(name=suite[0], status="passed" if done.returncode == 0 else "failed", output=done.stdout)
    monkeypatch.setattr(tester, "_suite", suite)
    return root


def answer(monkeypatch, *replies):
    prompts, queue = [], list(replies)

    async def complete(system, user):
        prompts.append(user)
        return queue.pop(0)
    monkeypatch.setattr(llm, "complete", complete)
    return prompts


def prepared(repo, monkeypatch, script=SCRIPT):
    answer(monkeypatch, reply(script), reply(script))
    return asyncio.run(attacker.prepare(repo, SCAN))


def replayed(repo, report, source, remaining=()):
    (repo / "users.py").write_text(source, newline="\n")
    return asyncio.run(attacker.replay(repo, report, list(remaining)))


def test_attack_works_before_and_is_blocked_after(repo, monkeypatch):
    report = prepared(repo, monkeypatch)
    [attack] = report.attacks
    assert attack.before.attack == "breached" and "bob" in attack.before.observed
    assert attack.payload == "' OR '1'='1" and attack.kind == "SQL injection"
    check = replayed(repo, report, FIXED)
    assert (check.name, check.status) == ("attack replay", "passed")
    assert (attack.after.attack, attack.after.normal) == ("blocked", "works")
    assert not (repo / attacker.SCRIPT).exists()


@pytest.mark.parametrize("source,attack,normal", [
    (VULNERABLE + "# changed\n", "breached", "works"),
    ("def find(db, name):\n    return []\n", "unknown", "broken"),  # deleted the feature
    ("import missing_package\n" + FIXED, "unknown", "broken"),
    # Crashes only on the hostile input. That is not a refusal.
    ("def find(db, name):\n    if \"'\" in name:\n        undefined_name\n    return [(name,)]\n", "unknown", "works"),
])
def test_bad_fixes_never_pass(repo, monkeypatch, source, attack, normal):
    report = prepared(repo, monkeypatch)
    check = replayed(repo, report, source)
    assert check.status == "failed"
    assert (report.attacks[0].after.attack, report.attacks[0].after.normal) == (attack, normal)


def test_refusing_the_input_counts_as_blocked(repo, monkeypatch):
    report = prepared(repo, monkeypatch)
    check = replayed(repo, report, "def find(db, name):\n    if \"'\" in name:\n        raise ValueError('bad')\n"
                                   "    return [(name,)]\n")
    assert check.status == "passed" and report.attacks[0].after.observed == "Refused with ValueError"


@pytest.mark.parametrize("script", [
    SCRIPT.replace("len(rows) == 2", "False"),
    SCRIPT.replace("from users import find", "import users\ndef find(db, name):\n    return db.execute("
                   "\"SELECT name FROM users WHERE name = '%s'\" % name).fetchall()"),  # attacks its own copy
    SCRIPT.replace("rows = find(_db(), PAYLOAD)", "raise ValueError('own error')"),
    SCRIPT.replace("return len(rows) == 2, str(rows)", "return True"),
    "import sys\nsys.exit(0)",
    "import os\nos._exit(0)",
    "not python",
])
def test_unproven_attacks_are_dropped(repo, monkeypatch, script):
    report = prepared(repo, monkeypatch, script)
    assert report.attacks == [] and report.note == "0 of 1 attack(s) worked on the original code"


def test_second_try_hears_why_the_first_failed(repo, monkeypatch):
    prompts = answer(monkeypatch, reply("import nothing_here"), reply(SCRIPT).replace("< CODE", "< KEY"))
    assert len(asyncio.run(attacker.prepare(repo, SCAN)).attacks) == 1
    assert "nothing_here" in prompts[1] and "nothing_here" not in prompts[0]


def test_finding_that_is_still_reported_does_not_fail_the_replay(repo, monkeypatch):
    report = prepared(repo, monkeypatch)
    assert replayed(repo, report, VULNERABLE, [SQL]) is None  # kept as a partial fix, not judged twice
    assert replayed(repo, report, "def find(db, name):\n    return []\n", [SQL]).status == "failed"


def test_missing_sandbox_is_unavailable(repo, monkeypatch):
    report = prepared(repo, monkeypatch)

    async def none(*_):
        return CheckResult(name="attack", status="unavailable")
    monkeypatch.setattr(tester, "_suite", none)
    assert asyncio.run(attacker.replay(repo, report, [])).status == "unavailable"
    answer(monkeypatch, reply(SCRIPT))
    assert asyncio.run(attacker.prepare(repo, SCAN)).status == "unavailable"


def test_a_crash_in_flask_is_not_a_refusal(repo, monkeypatch):
    pytest.importorskip("flask")
    # Without the harness hook this crash would come back as a quiet HTTP 500.
    route = ("from flask import Flask, request\napp = Flask(__name__)\n@app.get('/')\ndef index():\n"
             "    name = request.args['n']\n    if \"'\" in name:\n        BODY\n    return 'ok'\n")
    script = ("from users import app\nPAYLOAD = \"'\"\ndef normal():\n    r = app.test_client().get('/?n=a')\n"
              "    return r.status_code == 200, r.get_data(as_text=True)\ndef attack():\n"
              "    r = app.test_client().get('/', query_string={'n': PAYLOAD})\n"
              "    return r.get_data(as_text=True) == 'all rows', str(r.status_code)")
    (repo / "users.py").write_text(route.replace("BODY", "return 'all rows'"), newline="\n")
    report = prepared(repo, monkeypatch, script)
    assert len(report.attacks) == 1
    assert replayed(repo, report, route.replace("BODY", "undefined_name")).status == "failed"
    assert replayed(repo, report, route.replace("BODY", "return 'no', 400")).status == "passed"


@pytest.mark.parametrize("rule,kind", [
    ("python.flask.security.injection.tainted-sql-string.tainted-sql-string", "SQL injection"),
    ("python.lang.security.audit.subprocess-shell-true.subprocess-shell-true", "Command injection"),
    ("python.flask.security.injection.path-traversal-open.path-traversal-open", "Path traversal"),
    ("javascript.express.nosql-injection", ""),
    ("python.lang.security.insecure-hash-algorithms-md5", ""),
])
def test_kinds(rule, kind):
    assert attacker.kind_of(rule) == kind


def test_pull_request_text_has_outcomes_but_no_payload(repo, monkeypatch):
    report = prepared(repo, monkeypatch)
    replayed(repo, report, FIXED)
    text = "\n".join(attacker.pr_lines(report))
    assert "| SQL injection in `users.py:2` | worked | blocked | works |" in text
    assert "OR" not in text and attacker.pr_lines(AttackReport(status="ok")) == []


def test_run_goes_back_to_the_coder_until_the_attack_is_blocked(tmp_path, monkeypatch):
    """The first fix satisfies the reviewer, the tests and the scanner. Only the attack shows that it is wrong."""
    monkeypatch.setattr("app.config.WORKSPACE_DIR", tmp_path)
    seen, order = [], []

    class Pipe:
        async def clone(self, run, dest, token=""):
            dest.mkdir(parents=True)

        async def head_sha(self, work):
            return "a" * 40

        async def scan(self, work):
            return SCAN

        async def attack(self, work, scan):
            order.append("attack")
            item = attacker.Attack(title="t", kind="SQL injection", file="users.py", line=2, code="x",
                                   before=attacker.AttackOutcome(normal="works", attack="breached"))
            return AttackReport(status="ok", attacks=[item])

        async def patch(self, work, scan, feedback):
            order.append("patch")
            seen.append(feedback)
            return Patch(status="ok", diff=f"--- a/users.py\n+++ b/users.py\n@@ -1 +1 @@\n-a\n+{len(seen)}\n")

        async def review(self, scan, patch):
            return Review(status="ok", verdict="approved")

        async def test(self, work, diff):
            return TestReport(checks=[CheckResult(name=n, status="passed", exit_code=0)
                                      for n in ("patch integrity", "security rescan", "pytest")])

        async def replay(self, work, report, remaining):
            good = len(seen) == 2
            return CheckResult(name="attack replay", status="passed" if good else "failed", exit_code=int(not good),
                               output="the attack still works")

    async def go():
        monkeypatch.setattr("app.services.patches.restore", lambda *_: asyncio.sleep(0, True))
        orch = Orchestrator(pipeline=Pipe())
        run = orch.create(RunCreate(repo_url="https://github.com/o/r"))
        await orch._execute(run)
        return run
    run = asyncio.run(go())
    assert order == ["attack", "patch", "patch"]  # attacks are written once, before any fix
    assert seen[0] is None and "the attack still works" in seen[1]
    assert run.state == RunState.awaiting_approval and run.verified and run.attempts == 2


def test_replay_result_decides_the_verdict():
    review = Review(status="ok", verdict="approved")
    base = [CheckResult(name=n, status="passed", exit_code=0) for n in ("patch integrity", "security rescan", "pytest")]
    for status, code, want in (("passed", 0, True), ("failed", 1, False), ("unavailable", None, False)):
        check = CheckResult(name="attack replay", status=status, exit_code=code)
        assert compute_verdict(review, TestReport(checks=[*base, check])) is want
