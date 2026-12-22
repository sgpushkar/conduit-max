import os
import time
import pytest
from fastapi.testclient import TestClient
from app import config
from app.agents import coder, reviewer, tester
from app.main import app
from app.models.schemas import CheckResult, Finding, Patch, Review, RunCreate, RunState, ScanResult
from app.security import crypto, sessions
from app.security.ratelimit import RateLimiter
from app.services.orchestrator import Orchestrator, cleanup_workspaces
from app.services.store import MemoryStore
from tests.test_conduit import APPROVE, Fake, chk
from tests.test_store import mk


def test_verify_rescan_detects_remaining_and_resolved_findings():
    before = [Finding(id="F1", rule="sqli", severity="high", file="app.py", line=10, message="sql")]
    ok, msg = tester.verify_rescan(before, [], ["app.py"])
    assert ok and "1 targeted finding(s) resolved" in msg

    still_bad, msg_bad = tester.verify_rescan(before, before, ["app.py"])
    assert not still_bad and "Unresolved targeted findings" in msg_bad

    new_vuln = [Finding(id="F2", rule="cmd-inj", severity="critical", file="app.py", line=20, message="rce")]
    regressed, msg_reg = tester.verify_rescan(before, new_vuln, ["app.py"])
    assert not regressed and "New high/critical findings" in msg_reg


def test_detect_multiple_languages(tmp_path):
    go_dir = tmp_path / "go"
    go_dir.mkdir()
    (go_dir / "go.mod").write_text("module example.com/app\n")
    assert tester.detect(go_dir)[0] == "go test"

    rust_dir = tmp_path / "rust"
    rust_dir.mkdir()
    (rust_dir / "Cargo.toml").write_text("[package]\nname='app'\n")
    assert tester.detect(rust_dir)[0] == "cargo test"

    mvn_dir = tmp_path / "mvn"
    mvn_dir.mkdir()
    (mvn_dir / "pom.xml").write_text("<project/>")
    assert tester.detect(mvn_dir)[0] == "mvn test"


async def test_coder_windowed_context_and_path_traversal_guard(tmp_path):
    from tests.test_patch_paths import repository
    lines = [f"line_{i} = {i}" for i in range(1, 501)]
    lines[449] = "eval(user_input)"
    big = "\n".join(lines)
    f = Finding(id="F1", rule="eval", severity="high", file="app.py", line=450, message="eval")
    ctx = coder.extract_windowed_context(big, [f], radius=10, max_chars=2500)
    assert "eval(user_input)" in ctx
    assert "Lines 440-460" in ctx

    (tmp_path / "ok.py").write_text("x = 1\n")
    await repository(tmp_path)
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("keep")
    assert coder._safe_target_path(tmp_path, "../secret.txt") is None
    assert coder._safe_target_path(tmp_path, "ok.py") == (tmp_path / "ok.py").resolve()


async def test_coder_batches_more_than_five_findings(tmp_path, monkeypatch):
    from tests.test_patch_paths import repository
    monkeypatch.setattr(config, "MAX_FINDINGS_PER_RUN", 12)
    (tmp_path / "a.py").write_text("x = 1\n")
    await repository(tmp_path)
    scan = ScanResult(
        status="ok",
        findings=[Finding(id=f"F{i}", rule="r", severity="high", file="a.py", line=1, message="m") for i in range(7)],
    )
    calls = []

    async def fake_batch(workdir, batch_findings, feedback=None, generate_regression_test=False):
        calls.append(len(batch_findings))
        (workdir / "a.py").write_text("x = 2\n")
        return True, f"fixed {len(batch_findings)}", ""

    monkeypatch.setattr(coder, "_patch_batch", fake_batch)
    res = await coder.patch(tmp_path, scan)
    assert res.status == "ok" and calls == [5, 2]


async def test_reviewer_rejects_invalid_verdict(monkeypatch):
    async def fake_llm(sys_p, usr_p):
        return '{"verdict": "maybe", "issues": [], "summary": "unclear"}'

    monkeypatch.setattr(reviewer.llm, "complete", fake_llm)
    r = await reviewer.review(ScanResult(status="ok"), Patch(status="ok", diff="--- a/x\n+++ b/x\n"))
    assert r.status == "failed" and "Invalid reviewer verdict" in r.summary


async def test_redis_session_persistence_encrypts_token(monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setattr(config, "TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())

    class FakeKV:
        def __init__(self):
            self.data = {}
        async def set(self, k, v, ex=None): self.data[k] = v
        async def get(self, k): return self.data.get(k)
        async def delete(self, k): self.data.pop(k, None)

    kv = FakeKV()
    sessions.set_session_redis(kv)
    try:
        sessions.SESSIONS.clear()
        sid, s = sessions.new_session()
        s.user_id = "u42"
        s.token = "ghp_super_secret_token"
        await sessions.save_session(sid, s)
        assert "ghp_super_secret_token" not in kv.data[f"session:{sid}"]
        sessions.SESSIONS.clear()  # simulate worker restart
        loaded = await sessions.load_session(sid)
        assert loaded is not None and loaded.user_id == "u42" and loaded.token == "ghp_super_secret_token"
        await sessions.delete_session(sid)
        assert await sessions.load_session(sid) is None
    finally:
        sessions.set_session_redis(None)


def test_guest_sessions_isolated_and_runs_listed(monkeypatch):
    from app.api import runs as runs_api
    sessions.SESSIONS.clear()
    MemoryStore._shared_runs.clear()
    MemoryStore._shared_cancel.clear()
    runs_api.run_limiter.clear()

    c1 = TestClient(app)
    c2 = TestClient(app)
    g1 = c1.post("/auth/guest").json()
    g2 = c2.post("/auth/guest").json()
    assert g1["user_id"] != g2["user_id"]

    # Create a run directly in store for c1
    r1 = runs_api.orch.create(RunCreate(repo_url="https://github.com/a/b"), user_id=g1["user_id"])
    runs_api.orch.store.runs[r1.id] = r1

    assert c1.get("/api/runs").json()[0]["id"] == r1.id
    assert c2.get("/api/runs").json() == []
    assert c2.get(f"/api/runs/{r1.id}").status_code == 404


def test_run_rate_limiter_blocks_excess_requests(monkeypatch):
    from app.api import runs as runs_api
    sessions.SESSIONS.clear()
    MemoryStore._shared_runs.clear()
    monkeypatch.setattr(runs_api, "run_limiter", RateLimiter(limit=2, window_seconds=60))

    async def noop_start(run, token=""):
        await runs_api.orch.store.save(run)

    monkeypatch.setattr(runs_api.orch, "start", noop_start)

    c = TestClient(app)
    c.post("/auth/demo")
    csrf = c.get("/api/me").json()["csrf"]
    headers = {"X-CSRF-Token": csrf}

    assert c.post("/api/runs", json={"repo_url": "https://github.com/a/b"}, headers=headers).status_code == 202
    assert c.post("/api/runs", json={"repo_url": "https://github.com/a/c"}, headers=headers).status_code == 202
    res = c.post("/api/runs", json={"repo_url": "https://github.com/a/d"}, headers=headers)
    assert res.status_code == 429


async def test_pgstore_list_runs_and_count_active(tmp_path):
    st = await mk(tmp_path)
    o = Orchestrator(Fake(APPROVE, chk("passed")), store=st)
    r1 = o.create(RunCreate(repo_url="https://github.com/a/1"), "u1")
    r2 = o.create(RunCreate(repo_url="https://github.com/a/2"), "u1")
    r3 = o.create(RunCreate(repo_url="https://github.com/a/3"), "u2")
    await st.save(r1)
    await st.save(r2)
    await st.save(r3)
    assert await st.count_active("u1") == 2
    u1_runs = await st.list_runs("u1")
    assert {r.id for r in u1_runs} == {r1.id, r2.id}


def test_cleanup_workspaces_removes_expired_and_excess(tmp_path):
    old_dir = tmp_path / "old"
    mid_dir = tmp_path / "mid"
    new_dir = tmp_path / "new"
    for d in (old_dir, mid_dir, new_dir):
        d.mkdir()
    now = time.time()
    os.utime(old_dir, (now - 48 * 3600, now - 48 * 3600))
    os.utime(mid_dir, (now - 3600, now - 3600))
    os.utime(new_dir, (now, now))

    removed = cleanup_workspaces(tmp_path, ttl_hours=24, max_count=1)
    assert removed == 2
    assert not old_dir.exists() and not mid_dir.exists() and new_dir.exists()


async def test_patch_history_records_attempts_and_branch_protection(monkeypatch):
    monkeypatch.setattr(config, "MAX_ATTEMPTS", 2)
    seq = [Review(status="ok", verdict="changes_requested", issues=["too broad"]), APPROVE]

    class GHProtected:
        def __init__(self, t): pass
        async def repo(self, o, r): return {"id": 42, "full_name": "a/b", "default_branch": "main", "permissions": {"push": True}}
        async def branch_sha(self, o, r, b): return "abc123"
        async def branch_protection(self, o, r, b): return {"required_status_checks": {"strict": True}}
        async def create_pr(self, *a, **proof): return {"html_url": "https://github.com/a/b/pull/9"}

    class FakePub(Fake):
        async def commit_push(self, *a): pass

    async def _ret(v): return v
    o = Orchestrator(FakePub(APPROVE, chk("passed")), GHProtected)
    o.pipe.review = lambda s, p: _ret(seq.pop(0))
    r = o.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    r.policy["repository_id"] = 42
    await o._execute(r)
    assert len(r.patch_history) == 2
    assert r.patch_history[0].review_verdict == "changes_requested"
    assert r.patch_history[1].review_verdict == "approved" and r.patch_history[1].tests_passed is True
    await o.publish(r, "tok")
    assert r.policy.get("branch_protected") is True


def test_sse_events_endpoint_streams_initial_run():
    from app.api import runs as runs_api
    sessions.SESSIONS.clear()
    MemoryStore._shared_runs.clear()
    c = TestClient(app)
    c.post("/auth/demo")
    r = runs_api.orch.create(RunCreate(repo_url="https://github.com/a/b"), user_id="demo")
    runs_api.orch.store.runs[r.id] = r
    # Directly verify event_bus yields initial snapshot before streaming
    import asyncio
    from app.services.events import event_bus

    async def read_first():
        gen = event_bus.subscribe(r.id, initial=r)
        first = await gen.__anext__()
        await gen.aclose()
        return first

    payload = asyncio.run(read_first())
    assert r.id in payload


async def test_coder_persists_changes_and_tester_verifies_in_place(tmp_path, monkeypatch):
    from app.services.proc import run_cmd

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("x = eval(input())\n", encoding="utf-8")
    for cmd in (
        ["git", "init", "-q"],
        ["git", "add", "."],
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
    ):
        await run_cmd(cmd, cwd=repo)

    async def fake_llm(sys_p, usr_p):
        return (
            "FILE: app.py\n"
            "<<<<<<< SEARCH\n"
            "x = eval(input())\n"
            "=======\n"
            "x = input()\n"
            ">>>>>>> REPLACE\n"
            "---EXPLANATION---\n"
            "Removed eval."
        )

    monkeypatch.setattr(coder.llm, "complete", fake_llm)
    scan = ScanResult(
        status="ok",
        findings=[Finding(id="F1", rule="eval", severity="high", file="app.py", line=1, message="eval")],
    )
    p = await coder.patch(repo, scan)
    assert p.status == "ok"
    assert (repo / "app.py").read_text(encoding="utf-8") == "x = input()\n"
    assert len(p.changes) == 1
    assert p.changes[0].before == "x = eval(input())\n"
    assert p.changes[0].after == "x = input()\n"

    monkeypatch.setattr(tester.config, "ALLOW_DOCKER_TESTS", False)
    monkeypatch.setattr(tester.config, "ALLOW_HOST_TESTS", False)

    async def fake_scan(w):
        return ScanResult(status="ok", findings=[])

    from app.agents import scanner as scanner_mod
    monkeypatch.setattr(scanner_mod, "scan", fake_scan)
    report = await tester.run_tests(repo, p.diff, scan.findings)
    assert all(c.status == "passed" for c in report.checks[:-1])
    assert [c.name for c in report.checks[:-1]] == ["patch integrity", "syntax validation (python)", "security rescan"]
    assert (report.checks[-1].name, report.checks[-1].status) == ("isolated tests", "unavailable")


async def test_multi_iteration_tester_redirects_to_coder_until_repo_clean_and_raises_pr(tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.AUTO_PUBLISH_RELEASED", True)  # fake provider only
    from app.models.schemas import TestReport
    from app.services.orchestrator import Pipeline
    from app.services.proc import run_cmd

    monkeypatch.setattr(config, "MAX_ATTEMPTS", 4)
    finding_a = Finding(id="F1", rule="eval-a", severity="high", file="a.py", line=1, message="eval a")
    finding_b = Finding(id="F2", rule="eval-b", severity="high", file="b.py", line=1, message="eval b")

    class MultiPipe(Pipeline):
        def __init__(self):
            self.patch_calls = []

        async def clone(self, run, dest, token=""):
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "a.py").write_text("eval(x)\n", encoding="utf-8")
            (dest / "b.py").write_text("eval(y)\n", encoding="utf-8")
            for cmd in (
                ["git", "init", "-q"],
                ["git", "add", "."],
                ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
            ):
                await run_cmd(cmd, cwd=dest)

        async def scan(self, workdir):
            return ScanResult(status="ok", findings=[finding_a, finding_b])

        async def patch(self, workdir, scan_res, feedback=None, generate_regression_test=False):
            self.patch_calls.append(([f.file for f in scan_res.findings], feedback))
            if len(self.patch_calls) == 1:
                (workdir / "a.py").write_text("safe(x)\n", encoding="utf-8")
            else:
                (workdir / "b.py").write_text("safe(y)\n", encoding="utf-8")
            _, d = await run_cmd(["git", "diff"], cwd=workdir)
            return Patch(status="ok", diff=d, explanation="Fixed batch")

        async def review(self, scan_res, patch_res, workdir=None):
            return APPROVE

        async def test(self, workdir, patch_diff, baseline_findings=None):
            if "safe(y)" not in (workdir / "b.py").read_text(encoding="utf-8"):
                return TestReport(
                    checks=[CheckResult(name="security rescan", status="failed", exit_code=1, output="b.py still vulnerable")],
                    remaining_findings=[finding_b],
                )
            return TestReport(
                checks=[CheckResult(name=name, status="passed", exit_code=0)
                        for name in ("patch integrity", "security rescan", "pytest")],
                remaining_findings=[],
            )

        async def commit_push(self, work, branch, msg, token, url):
            self.pushed_branch = branch

    class GHMock:
        def __init__(self, t): pass
        async def repo(self, o, r): return {"id": 42, "full_name": "a/b", "default_branch": "main", "permissions": {"push": True}}
        async def branch_sha(self, o, r, b):
            return sha if b == "main" else run_candidate.commit_sha
        async def branch_protection(self, o, r, b): return None
        async def create_pr(self, o, r, head, base, title, body, **proof):
            return {"html_url": "https://github.com/a/b/pull/42"}

    pipe = MultiPipe()
    o = Orchestrator(pipe, GHMock)
    r = o.create(RunCreate(repo_url="https://github.com/a/b", auto_pr=True), "u1", token="tok")
    r.policy["repository_id"] = 42
    run_candidate = r
    sha = None

    orig_head_sha = pipe.head_sha
    async def capture_sha(w):
        nonlocal sha
        sha = await orig_head_sha(w)
        return sha
    pipe.head_sha = capture_sha

    await o._execute(r)
    assert r.attempts == 2
    assert r.verified is True
    assert r.state == RunState.completed
    assert r.pr_url == "https://github.com/a/b/pull/42"
    assert len(pipe.patch_calls) == 2
    assert pipe.patch_calls[1][0] == ["b.py"]
    assert "a.py" in r.files and "b.py" in r.files


