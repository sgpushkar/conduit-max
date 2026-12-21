import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from coordination.admission import Admission, Authority, Denied, Limits, RunScope
from coordination.workspace import Budget, Entry, Sandbox, Snapshot, run_isolated


pytestmark = pytest.mark.asyncio
NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=5)
DEMO = "https://github.com/conduit-demo/vulnerable-fixture"
REPO = "https://github.com/example/fixture"
BUDGET = Budget(max_files=4, max_bytes=32, timeout_seconds=5, max_output_bytes=1024,
                memory_mb=128, cpu_count=1, max_pids=32)
SAFE = Sandbox(available=True, network="none", disposable=True, writable_source=False,
               host_fallback=False, non_root=True, drop_all_caps=True, no_new_privileges=True)


def grant(run_id="run-a", subject="a", identity="guest", access="public", repo=REPO):
    owner = subject if identity == "github" else f"{identity}:{subject}"
    scope = RunScope(run_id=run_id, owner_id=owner, repo_url=repo, ref="main",
                     base_sha="a" * 40, deadline_at=END)
    return Authority(scope=scope, identity=identity, subject_id=subject, access=access, expires_at=END)


def snapshot(scope, *paths):
    return Snapshot(scope=scope, files=tuple(
        Entry(path=p, mode="100644", content=b"fixture") for p in paths or ("src/app.py",)
    ))


@dataclass
class Harness:
    admission: Admission
    grants: dict[str, Authority]
    runner: AsyncMock

    async def run(self, scope=None, tree=None):
        scope = scope or self.grants["run-a"].scope
        return await run_isolated(self.admission, scope, tree or snapshot(scope), self.runner, BUDGET)


@pytest.fixture
def harness():
    grants = {"run-a": grant()}

    async def lookup(run_id):
        return grants.get(run_id)

    runner = AsyncMock()
    runner.inspect.return_value = SAFE
    runner.run.return_value = 7
    return Harness(Admission(lookup, Limits(per_owner=1, total=2), DEMO, lambda: NOW),
                   grants, runner)


@pytest.mark.parametrize("change", [
    {"revoked": True}, {"cancelled": True}, {"expires_at": NOW},
    {"subject_id": "other"}, {"access": "actor"}, {"access": "fixture"},
])
async def test_denied_before_runner(harness, change):
    harness.grants["run-a"] = grant().model_copy(update=change)
    with pytest.raises(Denied):
        await harness.run()
    harness.runner.inspect.assert_not_awaited()
    harness.runner.run.assert_not_awaited()


async def test_missing_or_offline_authority(harness):
    scope = harness.grants.pop("run-a").scope
    with pytest.raises(Denied, match="inactive"):
        await harness.run(scope)
    harness.admission.lookup = AsyncMock(side_effect=ConnectionError("sensitive detail"))
    with pytest.raises(Denied, match="^authority_unavailable$"):
        await harness.run(scope)
    harness.runner.run.assert_not_awaited()


async def test_demo_isolation(harness):
    a = grant(identity="demo", access="fixture", repo=DEMO)
    b = grant("run-b", "b", "demo", "fixture", DEMO)
    harness.grants.update({"run-a": a, "run-b": b})
    assert a.owner_id != b.owner_id
    assert await harness.run(a.scope) == 7
    with pytest.raises(Denied, match="snapshot_mismatch"):
        await harness.run(b.scope, snapshot(a.scope))
    harness.grants["run-a"] = grant(identity="demo", access="fixture")
    with pytest.raises(Denied, match="fixture_only"):
        await harness.run()
    harness.runner.run.assert_awaited_once()


async def test_actor_access_is_bound_to_revision_and_owner(harness):
    auth = grant(identity="github", subject="42", access="actor")
    harness.grants["run-a"] = auth
    for field in ["owner_id", "base_sha", "repo_url", "ref"]:
        with pytest.raises(Denied, match="scope_mismatch"):
            await harness.run(auth.scope.model_copy(update={field: "other"}))
    tree = snapshot(auth.scope)
    assert await harness.run(auth.scope, tree) == 7
    harness.runner.run.assert_awaited_once_with(tree, BUDGET)
    assert tree.model_dump(mode="json")["files"] == [{"path": "src/app.py", "mode": "100644"}]
    with pytest.raises(ValidationError):
        tree.files[0].content = b"changed"


@pytest.mark.parametrize("paths", [
    ("../escape",), ("a/./x",), ("a//b",), ("/etc/file",), ("a/..",),
    (r"dir\file",), ("C:/file",), ("a:stream",), ("a/.GiT/config",),
    ("src/.env",), ("aux.txt",), ("file.",), ("a\x00b",),
    ("a", "A"), ("a", "a/b"), ("a/b", "A"),
])
async def test_path_denial(harness, paths):
    with pytest.raises(Denied, match="unsafe_path|path_collision"):
        await harness.run(tree=snapshot(grant().scope, *paths))
    harness.runner.inspect.assert_not_awaited()
    harness.runner.run.assert_not_awaited()


async def test_snapshot_limits_and_non_regular_entries(harness):
    for mode in ("120000", "160000"):
        with pytest.raises(ValidationError):
            Entry(path="link", mode=mode, content=b"outside")
    with pytest.raises(Denied, match="file_limit"):
        await harness.run(tree=snapshot(grant().scope, "1", "2", "3", "4", "5"))
    big = Entry(path="big", mode="100755", content=b"x" * 33)
    with pytest.raises(Denied, match="byte_limit"):
        await harness.run(tree=Snapshot(scope=grant().scope, files=(big,)))
    harness.runner.run.assert_not_awaited()


@pytest.mark.parametrize("flag", [
    "available", "disposable", "writable_source", "host_fallback",
    "non_root", "drop_all_caps", "no_new_privileges",
])
async def test_unsafe_or_missing_runner_cannot_run(harness, flag):
    harness.runner.inspect.return_value = SAFE.model_copy(update={flag: not getattr(SAFE, flag)})
    with pytest.raises(Denied, match="sandbox"):
        await harness.run()
    harness.runner.run.assert_not_awaited()
    with pytest.raises(ValidationError):
        Sandbox.model_validate({**SAFE.model_dump(), "network": "host"})


@pytest.mark.parametrize("when", ["inspect", "run"])
async def test_revocation_before_dispatch_or_on_return(harness, when):
    async def revoke(*args):
        harness.grants.clear()
        return SAFE if when == "inspect" else 0

    getattr(harness.runner, when).side_effect = revoke
    with pytest.raises(Denied, match="inactive"):
        await harness.run()
    assert harness.runner.run.await_count == int(when == "run")
    with harness.admission.eviction("run-a"):
        pass


async def test_overlapping_runs_and_eviction(harness):
    entered = asyncio.Event()

    async def wait_for_cancel(*args):
        entered.set()
        await asyncio.Event().wait()

    harness.runner.run.side_effect = wait_for_cancel
    task = asyncio.create_task(harness.run())
    try:
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(Denied, match="workspace_busy"):
            with harness.admission.eviction("run-a"):
                pytest.fail("active workspace evicted")
        with pytest.raises(Denied, match="workspace_busy"):
            await harness.run()
        harness.grants["run-b"] = grant("run-b")
        with pytest.raises(Denied, match="quota"):
            await harness.run(harness.grants["run-b"].scope)
        harness.grants["run-c"] = grant("run-c", "c")
        harness.grants["run-d"] = grant("run-d", "d")
        async with harness.admission.lease(harness.grants["run-c"].scope):
            with pytest.raises(Denied, match="quota"):
                await harness.run(harness.grants["run-d"].scope)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    with harness.admission.eviction("run-a"):
        with pytest.raises(Denied, match="workspace_busy"):
            await harness.run()
    harness.runner.run.side_effect = None
    assert await harness.run() == 7


async def test_hung_inspection_times_out_and_releases_lease(harness):
    async def hang():
        await asyncio.Event().wait()

    harness.runner.inspect.side_effect = hang
    harness.grants["run-a"] = grant().model_copy(update={"expires_at": NOW + timedelta(milliseconds=20)})
    with pytest.raises(asyncio.TimeoutError):
        await harness.run()
    harness.runner.run.assert_not_awaited()
    with harness.admission.eviction("run-a"):
        pass


async def test_deadline_before_lookup(harness):
    harness.admission.clock = lambda: END
    harness.admission.lookup = AsyncMock()
    with pytest.raises(Denied, match="expired"):
        await harness.run()
    harness.admission.lookup.assert_not_awaited()


async def test_no_implicit_success(harness):
    harness.runner.run.return_value = False
    with pytest.raises(Denied, match="invalid_exit_code"):
        await harness.run()
