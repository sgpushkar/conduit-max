import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.db.models import RunRow
from app.models.schemas import Run, RunState
from app.services.orchestrator import DEMO_URL
from app.worker import execute_run, recover_run
from tests.test_store import mk


async def expire(store, run):
    async with store.sm() as s, s.begin():
        await s.execute(update(RunRow).where(RunRow.id == run.id).values(
            updated_at=datetime.now(timezone.utc) - timedelta(minutes=5)))


async def test_exclusive_recovery_fences_old_worker(tmp_path):
    store = await mk(tmp_path)
    run = Run(repo_url=DEMO_URL, demo=True, state=RunState.scanning)
    await store.save(run)
    assert await store.claim_stale(run.id) is None
    await expire(store, run)
    claims = await asyncio.gather(*(store.claim_stale(run.id) for _ in range(3)))
    assert sum(bool(c) for c in claims) == 1
    run.state = RunState.completed
    with pytest.raises(PermissionError):
        await store.save(run)


async def test_terminal_state_cannot_be_replaced(tmp_path):
    store = await mk(tmp_path)
    run = Run(repo_url=DEMO_URL, state=RunState.cancelled)
    await store.save(run)
    run.state = RunState.completed
    with pytest.raises(PermissionError):
        await store.save(run)
    assert (await store.get(run.id)).state == RunState.cancelled


async def test_durable_cancel(tmp_path):
    store = await mk(tmp_path)
    run = Run(repo_url=DEMO_URL)
    await store.save(run)
    await store.request_cancel(run.id)
    store.redis.k.clear()
    assert await store.is_cancelled(run.id)


@pytest.mark.parametrize("cancelled", [False, True])
async def test_recover_lost_dispatch_once(tmp_path, monkeypatch, cancelled):
    from app import config
    from app.models.schemas import ScanResult
    from app.services.orchestrator import Orchestrator, Pipeline

    class Local(Pipeline):
        async def scan(self, work):
            return ScanResult(status="ok")

    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path / "work")
    store = await mk(tmp_path)
    run = Run(repo_url=DEMO_URL, demo=True)
    assert await store.reserve(run, 1)
    if cancelled:
        await store.request_cancel(run.id)
    await expire(store, run)
    ctx = {"orch": Orchestrator(Local(), store=store)}
    await recover_run(ctx, run.id)
    await execute_run(ctx, run.id)
    saved = await store.get(run.id)
    assert saved.state == (RunState.cancelled if cancelled else RunState.completed)
    assert sum(h.state == RunState.cloning for h in saved.history) == int(not cancelled)
    assert await store.reserve(Run(repo_url=DEMO_URL, demo=True), 1)


@pytest.mark.parametrize("tamper", [False, True])
@pytest.mark.parametrize("checkpointed", [False, True])
async def test_resume_saved_scan_once(tmp_path, monkeypatch, tamper, checkpointed):
    from pathlib import Path
    from app import config
    from app.models.schemas import ScanResult
    from app.services.orchestrator import Orchestrator, Pipeline

    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path / "work")
    store = await mk(tmp_path)
    if checkpointed:
        from coordination.checkpoints import memory
        store.checkpointer = memory()
    run = Run(repo_url=DEMO_URL, demo=True)
    await store.save(run)
    barrier = asyncio.Event()
    save = store.save

    async def pause(row):
        await save(row)
        if row.policy.get("scan_checkpoint") and row.state == RunState.scanning:
            barrier.set()
            await asyncio.Event().wait()

    class Local(Pipeline):
        async def scan(self, work):
            return ScanResult(status="ok")

    monkeypatch.setattr(store, "save", pause)
    first = asyncio.create_task(execute_run({"orch": Orchestrator(Local(), store=store)}, run.id))
    try:
        await asyncio.wait_for(barrier.wait(), 40)
        saved = await store.get(run.id)
        if tamper:
            (Path(saved.local_path) / "untracked").write_text("changed")
        await expire(store, run)
        replacement = Orchestrator(store=store)
        await recover_run({"orch": replacement}, run.id)
        await recover_run({"orch": replacement}, run.id)
        result = await store.get(run.id)
        assert result.state == (RunState.failed if tamper else RunState.completed)
        assert result.policy["generation"] == 1
        assert sum(h.state == RunState.cloning for h in result.history) == 1
    finally:
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)


async def test_durable_snapshot_reconnect_redacts_and_revokes(tmp_path):
    from app.services.events import durable_events

    store = await mk(tmp_path)
    run = Run(repo_url=DEMO_URL, error="password=fictional-value")
    await store.save(run)
    allowed = True

    async def authorize(snapshot):
        return allowed and snapshot.user_id == run.user_id

    first = durable_events(store, run.id, authorize, interval=0)
    event = await anext(first)
    assert "fictional-value" not in event
    cursor = event.splitlines()[0].split(" ")[1]
    await first.aclose()
    resumed = durable_events(store, run.id, authorize, cursor, interval=0)
    assert (await anext(resumed)).startswith(": keepalive")
    run.state = RunState.completed
    await store.save(run)
    assert '"state":"completed"' in await anext(resumed)
    allowed = False
    with pytest.raises(StopAsyncIteration):
        await anext(resumed)
