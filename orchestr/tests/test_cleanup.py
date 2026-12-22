import os
import stat
import subprocess
import time
from pathlib import Path

import pytest

from app import config
from app.models.schemas import RunCreate, RunState, ScanResult
from app.services.orchestrator import Orchestrator, cleanup_workspaces
from app.services.store import MemoryStore
from tests.test_conduit import APPROVE, Fake, chk
from tests.test_store import mk


def _make_readonly_tree(root: Path) -> Path:
    obj = root / ".git" / "objects" / "ab" / "cdef1234"
    obj.parent.mkdir(parents=True, exist_ok=True)
    obj.write_text("git-object")
    os.chmod(obj, stat.S_IREAD)
    return root


def test_cleanup_removes_readonly_git_objects(tmp_path):
    ws = _make_readonly_tree(tmp_path / "repo_deadbeef")
    old = time.time() - 48 * 3600
    os.utime(ws, (old, old))

    removed = cleanup_workspaces(tmp_path, ttl_hours=1, max_count=10)
    assert removed == 1
    assert not ws.exists()


async def test_execute_failed_run_removes_readonly_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)

    class ReadonlyCloneFake(Fake):
        async def clone(self, run, dest, token=""):
            _make_readonly_tree(dest)

    store = MemoryStore()
    store.runs = {}
    orch = Orchestrator(
        ReadonlyCloneFake(APPROVE, chk("passed"), scan=ScanResult(status="unavailable", note="no semgrep")),
        store=store,
    )
    run = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    await store.save(run)
    await orch._execute(run)

    assert run.state == RunState.failed
    assert not (tmp_path / f"b_{run.id[:8]}").exists()


def test_cleanup_never_follows_symlink_or_junction(tmp_path):
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("do not delete")

    # 1. Symlinked workspace directory (if OS/permissions allow)
    sym_ws = ws_root / "sym_11111111"
    try:
        sym_ws.symlink_to(outside, target_is_directory=True)
    except OSError:
        sym_ws = None

    # 2. Junction on Windows
    junc_ws = ws_root / "junc_22222222"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(junc_ws), str(outside)], check=False, capture_output=True)

    # 3. Normal workspace containing a symlink/junction pointing outside
    normal_ws = ws_root / "norm_33333333"
    normal_ws.mkdir()
    inner_link = normal_ws / "escape"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(inner_link), str(outside)], check=False, capture_output=True)
    else:
        try:
            inner_link.symlink_to(outside, target_is_directory=True)
        except OSError:
            pass

    old = time.time() - 48 * 3600
    os.utime(normal_ws, (old, old))

    cleanup_workspaces(ws_root, ttl_hours=1, max_count=0)
    assert sentinel.exists()
    assert sentinel.read_text() == "do not delete"


def test_cleanup_skips_protected_prefixes_without_penalizing_unprotected(tmp_path):
    now = time.time()
    prot_old = tmp_path / "my_repo_prot0001"
    prot_new = tmp_path / "my_repo_prot0002"
    unprot_new = tmp_path / "my_repo_unpr0001"
    unprot_old = tmp_path / "my_repo_unpr0002"
    for d in (prot_old, prot_new, unprot_new, unprot_old):
        d.mkdir()

    os.utime(prot_new, (now, now))
    os.utime(unprot_new, (now - 60, now - 60))
    os.utime(unprot_old, (now - 120, now - 120))
    os.utime(prot_old, (now - 48 * 3600, now - 48 * 3600))

    removed = cleanup_workspaces(
        tmp_path,
        ttl_hours=24,
        max_count=1,
        protected_prefixes={"prot0001", "prot0002"},
    )
    assert removed == 1
    assert prot_old.exists()
    assert prot_new.exists()
    assert unprot_new.exists()
    assert not unprot_old.exists()


async def test_kept_workspace_survives_a_restarted_api(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(config, "WORKSPACE_TTL_HOURS", 1)
    monkeypatch.setattr(config, "WORKSPACE_MAX_COUNT", 1)

    store = MemoryStore()
    store.runs = {}
    orch = Orchestrator(Fake(APPROVE, chk("passed")), store=store)

    r1 = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    await store.save(r1)
    await orch._execute(r1)
    assert r1.state == RunState.awaiting_approval

    res = await orch.publish(r1, "", action="local")
    assert res["status"] == "saved_locally"
    assert r1.state == RunState.completed

    ws1 = tmp_path / f"b_{r1.id[:8]}"
    assert ws1.exists()
    old = time.time() - 48 * 3600
    os.utime(ws1, (old, old))

    store.runs = {}  # a restarted API has forgotten the kept run
    r2 = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    await store.save(r2)
    await orch._execute(r2)

    assert ws1.exists()
    assert (tmp_path / f"b_{r2.id[:8]}").exists()


async def test_cleanup_on_launch_protects_awaiting_approval_and_active_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(config, "WORKSPACE_TTL_HOURS", 1)
    monkeypatch.setattr(config, "WORKSPACE_MAX_COUNT", 1)

    store = MemoryStore()
    store.runs = {}
    orch = Orchestrator(Fake(APPROVE, chk("passed")), store=store)

    r_wait = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    r_wait.state = RunState.awaiting_approval
    r_active = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    r_active.state = RunState.scanning
    r_done = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u2")
    r_done.state = RunState.completed

    for r in (r_wait, r_active, r_done):
        await store.save(r)
        d = tmp_path / f"b_{r.id[:8]}"
        d.mkdir()
        old = time.time() - 48 * 3600
        os.utime(d, (old, old))

    r_new = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    await store.save(r_new)
    await orch._execute(r_new)

    assert (tmp_path / f"b_{r_wait.id[:8]}").exists()
    assert (tmp_path / f"b_{r_active.id[:8]}").exists()
    assert not (tmp_path / f"b_{r_done.id[:8]}").exists()


@pytest.mark.parametrize("database", [False, True])
async def test_protected_run_ids_memory_and_pg_store(tmp_path, database):
    if database:
        store = await mk(tmp_path)
    else:
        store = MemoryStore()
        store.runs = {}

    orch = Orchestrator(store=store)

    r_active = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    r_active.state = RunState.patching

    r_wait = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    r_wait.state = RunState.awaiting_approval

    r_done = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    r_done.state = RunState.completed

    r_failed = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    r_failed.state = RunState.failed

    r_u2_wait = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u2")
    r_u2_wait.state = RunState.awaiting_approval

    r_u2_done = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u2")
    r_u2_done.state = RunState.cancelled

    for r in (r_active, r_wait, r_done, r_failed, r_u2_wait, r_u2_done):
        await store.save(r)

    protected = set(await store.protected_run_ids())
    assert protected == {r_active.id, r_wait.id, r_u2_wait.id}


async def test_store_query_failure_deletes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(config, "WORKSPACE_TTL_HOURS", 1)

    old_ws = tmp_path / "b_deadbeef"
    old_ws.mkdir()
    old = time.time() - 48 * 3600
    os.utime(old_ws, (old, old))

    store = MemoryStore()
    store.runs = {}

    async def boom():
        raise RuntimeError("db unavailable")

    monkeypatch.setattr(store, "protected_run_ids", boom)

    orch = Orchestrator(Fake(APPROVE, chk("passed")), store=store)
    r = orch.create(RunCreate(repo_url="https://github.com/a/b"), "u1")
    await store.save(r)
    await orch._execute(r)

    assert old_ws.exists()
    assert r.state == RunState.awaiting_approval
