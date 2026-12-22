"""arq worker: `arq app.worker.WorkerSettings` (from orchestr/)."""
import asyncio
import os
import time
from contextlib import AsyncExitStack, suppress

from arq import cron
from arq.connections import RedisSettings
from app import config
from app.db.store import PgStore, make_engine, make_sessionmaker
from app.models.schemas import RunState
from app.security import crypto
from app.services.orchestrator import Orchestrator
from app.services.runtime import observe


async def startup(ctx):
    from coordination.checkpoints import Database, postgres
    async with AsyncExitStack() as stack:
        ctx["engine"] = make_engine(config.DATABASE_URL)
        stack.push_async_callback(ctx["engine"].dispose)
        store = PgStore(make_sessionmaker(ctx["engine"]), ctx["redis"])
        checkpoint_db = os.getenv("CONDUIT_CHECKPOINT_DB")
        if checkpoint_db:
            database = Database.model_validate_json(checkpoint_db)
            store.checkpointer = await stack.enter_async_context(
                postgres(database, os.environ["CONDUIT_CHECKPOINT_PASSWORD"]))
        elif config.PRODUCTION:
            raise RuntimeError("Production worker requires a checkpoint database")
        ctx["orch"] = Orchestrator(store=store)
        ctx["resources"] = stack.pop_all()
    ctx["observer"] = asyncio.create_task(observe(ctx["redis"]))


async def shutdown(ctx):
    ctx["observer"].cancel()
    with suppress(asyncio.CancelledError):
        await ctx["observer"]
    await ctx["resources"].aclose()


async def execute_run(ctx, run_id: str, enc_token: str = ""):
    orch = ctx["orch"]
    run = await orch.store.get(run_id)
    if not run or run.state != RunState.queued:
        return  # idempotent: never re-run a run that already started

    orch.transition(run, RunState.cloning)
    if not await orch.store.claim_clone(run):
        return
    run.policy["worker_deadline"] = time.time() + 3500
    await _owned(orch, run, enc_token)


async def _owned(orch, run, enc_token="", *, resume=False):
    owner = asyncio.current_task()

    async def pulse():
        while True:
            await asyncio.sleep(20)
            try:
                if await orch.store.heartbeat(run) and not await orch.store.is_cancelled(run.id):
                    continue
            except Exception:
                pass
            owner.cancel()
            return

    pulse_task = asyncio.create_task(pulse())
    try:
        if enc_token:
            orch._tokens[run.id] = crypto.decrypt(enc_token)
        await orch._execute(run, resume=resume)
    finally:
        pulse_task.cancel()
        with suppress(asyncio.CancelledError):
            await pulse_task
        orch._tokens.pop(run.id, None)


async def recover_run(ctx, run_id):
    orch = ctx["orch"]
    run = await orch.store.claim_stale(run_id)
    if not run:
        return
    if await orch.store.is_cancelled(run.id):
        return await orch._fail(run, "cancelled", RunState.cancelled)
    if (run.policy["generation"] > 2 or not run.demo or run.target_id
            or run.policy.get("worker_deadline", float("inf")) <= time.time()):
        return await orch._fail(run, "Recovery requires a new run")
    if run.state == RunState.queued:
        orch.transition(run, RunState.cloning)
        if not await orch.store.claim_clone(run):
            return
        run.policy["worker_deadline"] = time.time() + 3500
        return await _owned(orch, run)
    if ((run.state == RunState.scanning and run.policy.get("scan_checkpoint"))
            or (run.state in {RunState.patching, RunState.reviewing, RunState.testing}
                and run.policy.get("candidate_checkpoint"))):
        return await _owned(orch, run, resume=True)
    await orch._fail(run, "No safe recovery checkpoint. Start a new run.")


async def sweep(ctx):
    for run_id in await ctx["orch"].store.stale_ids():
        await ctx["redis"].enqueue_job("recover_run", run_id,
                                       _job_id=f"recover:{run_id}", _expires=180)



class WorkerSettings:
    functions = [execute_run, recover_run]
    keep_result = 0
    cron_jobs = [cron(sweep, second={0, 30}, run_at_startup=True)]
    on_startup, on_shutdown = startup, shutdown
    redis_settings = RedisSettings.from_dsn(config.REDIS_URL or "redis://localhost:6379/0")
    max_jobs = config.WORKER_CONCURRENCY
    max_tries = 1       # jobs have side effects; no blind retries
    job_timeout = 3600
