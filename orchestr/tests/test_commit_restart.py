"""A local fixture commit must be associated with one persisted intent."""
import asyncio
from pathlib import Path

import pytest

from app import config
from app.models.schemas import Run, RunState
from app.services.orchestrator import DEMO_URL, Orchestrator
from app.services.proc import run_cmd
from app.worker import execute_run, recover_run
from coordination.checkpoints import memory
from tests.test_candidate_restart import Candidate
from tests.test_recovery import expire
from tests.test_store import mk


@pytest.mark.parametrize("scenario", ["after", "before", "changed", "other_branch", "amended", "cancel"])
async def test_local_commit_restart(tmp_path, monkeypatch, scenario):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path / "work")
    store = await mk(tmp_path)
    store.checkpointer = memory()
    run = Run(repo_url=DEMO_URL, demo=True, max_attempts=1)
    await store.save(run)
    pipeline = Candidate()
    save = store.save
    barrier = asyncio.Event()

    async def pause(row):
        if row.state == RunState.awaiting_approval and not barrier.is_set():
            barrier.set()
            await asyncio.Event().wait()
        await save(row)
        if scenario == "before" and row.policy.get("local_commit") and not barrier.is_set():
            barrier.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(store, "save", pause)
    task = asyncio.create_task(execute_run({"orch": Orchestrator(pipeline, store=store)}, run.id))
    try:
        await asyncio.wait_for(barrier.wait(), 50)
        pending = await store.get(run.id)
        work = Path(pending.local_path)

        async def git(*args):
            code, output = await run_cmd(["git", *args], cwd=work)
            assert code == 0, output
            return output.strip()

        observed = await git("rev-parse", "HEAD")
        assert not pending.verified
        if scenario == "before":
            assert observed == pending.base_sha
        else:
            assert observed != pending.base_sha
        if scenario == "changed":
            (work / "users.py").write_text("changed")
        elif scenario == "other_branch":
            await git("checkout", "-b", "unrelated")
        elif scenario == "amended":
            await git("-c", "user.name=fixture", "-c", "user.email=test@example.invalid",
                      "commit", "--amend", "-m", "different message")
        elif scenario == "cancel":
            await store.request_cancel(run.id)
        old_head = await git("rev-parse", "HEAD")
        await expire(store, run)
        ctx = {"orch": Orchestrator(pipeline, store=store)}
        await recover_run(ctx, run.id)
        await recover_run(ctx, run.id)
        current = await store.get(run.id)
        assert pipeline.calls == ["scan", "patch", "review", "test"]
        head = await git("rev-parse", "HEAD")
        if scenario in ("before", "after"):
            assert current.state == RunState.awaiting_approval, current.error
            assert current.verified and current.commit_sha == head == pending.policy["local_commit"]
            assert await git("rev-parse", "HEAD^") == current.base_sha
            assert await git("rev-list", "--count", current.base_sha + "..HEAD") == "1"
            assert not await git("status", "--porcelain")
            assert sum(h.state == RunState.awaiting_approval for h in current.history) == 1
        else:
            assert current.state == (RunState.cancelled if scenario == "cancel" else RunState.failed)
            assert not current.verified and head == old_head
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
