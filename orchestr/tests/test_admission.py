import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app import config
from app.api import runs
from app.models.schemas import RunCreate, RunState
from app.security.ratelimit import RateLimiter
from app.security.sessions import Session
from app.services.orchestrator import DEMO_URL, Orchestrator
from app.services.store import MemoryStore
from tests.test_store import mk


@pytest.fixture
def admission(monkeypatch):
    store = MemoryStore()
    store.runs = {}
    orch = Orchestrator(store=store, queue=AsyncMock())
    monkeypatch.setattr(runs, "orch", orch)
    monkeypatch.setattr(runs, "run_limiter", RateLimiter(20))
    monkeypatch.setattr(config, "MAX_ACTIVE_RUNS_PER_USER", 1)
    return orch


async def submit(owner, token=""):
    try:
        return await runs.create_run(RunCreate(repo_url=DEMO_URL), Session(user_id=owner, token=token))
    except HTTPException as exc:
        return exc.status_code


async def test_rotating_guest_sessions_share_rate_window(admission, monkeypatch):
    monkeypatch.setattr(runs, "run_limiter", RateLimiter(1))
    first = await submit("analyst_a")
    first.state = RunState.completed
    await admission.store.save(first)
    assert await submit("analyst_b") == 429


@pytest.mark.parametrize("database", [False, True])
async def test_concurrent_aggregate_and_release(admission, tmp_path, database):
    if database:
        admission.store = await mk(tmp_path)
    results = await asyncio.gather(*(submit(f"analyst_{i}") for i in range(5)))
    assert results.count(429) == 4
    assert admission.queue.enqueue_job.await_count == 1
    assert len(admission.runs) == 1
    current = next(r for r in results if r != 429)
    for state in (RunState.failed, RunState.completed, RunState.cancelled):
        current.state = state
        await admission.store.save(current)
        current = await submit("analyst_next")
        assert current != 429
    assert await submit("auth", "fixture") != 429
    assert await submit("auth", "fixture") == 429


async def test_failed_enqueue_releases_capacity(admission):
    admission.queue.enqueue_job.side_effect = RuntimeError("unavailable")
    assert await submit("analyst_a") == 503
    admission.queue.enqueue_job.side_effect = None
    assert await submit("analyst_a") != 429
