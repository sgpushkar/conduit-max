"""Opt-in disposable Docker service test. Run from orchestr/."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from cryptography.fernet import Fernet

BOUNDARIES = ("scan", "review", "commit", "cancel", "cancel_crash")


async def fixture_worker(mode, boundary):
    from arq.worker import Worker
    from coordination.checkpoints import serializer
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg import AsyncConnection
    from psycopg.rows import dict_row
    from app.worker import WorkerSettings, startup, shutdown
    from app.services.orchestrator import Pipeline
    from app.models.schemas import ScanResult

    class Fixture(Pipeline):
        async def scan(self, work):
            if mode != "interrupt":
                raise AssertionError("Scan unexpectedly repeated")
            return ScanResult(status="ok")

    async def setup(ctx):
        await startup(ctx)
        orch = ctx["orch"]
        # Direct disposable loopback PostgreSQL only. No production credentials.
        dsn = os.environ["MIGRATION_DATABASE_URL"].replace("postgresql+asyncpg:", "postgresql:")
        conn = await AsyncConnection.connect(dsn, autocommit=True, row_factory=dict_row)
        ctx["resources"].push_async_callback(conn.close)
        orch.store.checkpointer = AsyncPostgresSaver(conn, serde=serializer())
        if mode == "interrupt":
            await orch.store.checkpointer.setup()
        if boundary == "scan":
            orch.pipe = Fixture()
        else:
            from tests.test_candidate_restart import Candidate
            orch.pipe = Candidate()
        save = orch.store.save

        async def barrier(run):
            if boundary.startswith("cancel") and mode == "interrupt" and run.state.value == "awaiting_approval":
                # The worker has already checked cancellation outside the save transaction.
                await ctx["redis"].rpush("paused:" + run.id, "ready")
                if not await ctx["redis"].blpop("release:" + run.id, timeout=30):
                    raise TimeoutError("Cancellation barrier timed out")
                if boundary == "cancel_crash":
                    os._exit(71)
            if boundary == "commit" and mode == "interrupt" and run.state.value == "awaiting_approval":
                os._exit(71)  # branch advanced, approval row not yet persisted
            if boundary in ("commit", "cancel", "cancel_crash") and mode == "resume" and orch.pipe.calls:
                raise AssertionError("Candidate generation repeated")
            await save(run)
            marker = "scan" if run.policy.get("scan_checkpoint") else run.policy.get("candidate_checkpoint", {}).get("node")
            if mode == "interrupt" and marker == boundary:
                os._exit(71)  # simulated worker death after database commit
            if mode == "resume" and boundary == "review" and orch.pipe.calls not in ([], ["test"]):
                raise AssertionError("Completed provider stage repeated")
        orch.store.save = barrier

    worker = Worker(WorkerSettings.functions, redis_settings=WorkerSettings.redis_settings,
                    on_startup=setup, on_shutdown=shutdown, handle_signals=False,
                    burst=True, max_burst_jobs=1, max_tries=1, queue_name=f"test-{boundary}-{mode}")
    try:
        await worker.async_run()
    finally:
        # Burst mode has already drained the job. ARQ close otherwise sends
        # SIGUSR1 to its own handler, which is unavailable on Windows.
        if sys.platform == "win32":
            worker._handle_signals = True
        await worker.close()


async def cancel_at_barrier(orch, queue, run):
    import httpx
    from app.main import app
    from app.security import sessions

    assert await queue.blpop("paused:" + run.id, timeout=60)
    try:
        path = f"/api/runs/{run.id}/cancel"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for owner in ("unrelated", run.user_id):
                sid, session = sessions.new_session()
                session.user_id = owner
                await sessions.save_session(sid, session)
                client.cookies.set(sessions.COOKIE, sid)
                assert (await client.post(path)).status_code == 403
                response = await client.post(path, headers={"X-CSRF-Token": session.csrf})
                if owner != run.user_id:
                    assert response.status_code == 404 and not await orch.store.is_cancelled(run.id)
                else:
                    assert response.status_code == 200 and response.json() == {"cancelled": True}
                    assert await orch.store.is_cancelled(run.id)
                await sessions.delete_session(sid)
    finally:
        await queue.rpush("release:" + run.id, "continue")


async def open_stream(run, cursor=""):
    from fastapi import Request
    from app.api.runs import stream_run_events
    from app.security import sessions

    sid, session = sessions.new_session()
    session.user_id = run.user_id
    await sessions.save_session(sid, session)
    request = Request({"type": "http", "headers": [
        (b"cookie", f"{sessions.COOKIE}={sid}".encode()),
        (b"last-event-id", cursor.encode()),
    ]})
    response = await stream_run_events(run.id, request, await sessions.current(request))
    return sid, response.body_iterator


async def process_recovery(orch, queue, boundary):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import update
    from app.db.models import RunRow
    from app.models.schemas import Run, RunState, TERMINAL
    from app.security import sessions
    from app.services.orchestrator import DEMO_URL
    from app.services.events import durable_events

    run = Run(repo_url=DEMO_URL, demo=True, user_id="process-test")
    await orch.store.save(run)

    async def allow(snapshot):
        return snapshot.user_id == run.user_id

    events = durable_events(orch.store, run.id, allow, interval=0)
    assert '"state":"queued"' in await anext(events)
    cancelling = boundary.startswith("cancel")
    if boundary == "cancel_crash":
        # Leave these readers idle through the worker crash and replacement.
        sid, slow = await open_stream(run)
        revoked_sid, revoked = await open_stream(run)
        initial = await anext(slow)
        assert await anext(revoked) == initial and '"state":"queued"' in initial
        await sessions.delete_session(revoked_sid)
    for mode, command, expected in [("interrupt", "execute_run", 0 if boundary == "cancel" else 71),
                                    ("resume", "recover_run", 0)]:
        await queue.enqueue_job(command, run.id, _queue_name=f"test-{boundary}-{mode}")
        worker = asyncio.to_thread(subprocess.run, [sys.executable, "-B", __file__, mode, boundary],
                                   cwd=Path(__file__).resolve().parents[1], timeout=100)
        if cancelling and mode == "interrupt":
            result, _ = await asyncio.gather(worker, cancel_at_barrier(orch, queue, run))
        else:
            result = await worker
        assert result.returncode == expected, result.returncode
        saved = await orch.store.get(run.id)
        if cancelling and (mode == "resume" or boundary == "cancel"):
            assert saved.state == RunState.cancelled and not saved.verified
            assert [h.state for h in saved.history if h.state in TERMINAL | {RunState.awaiting_approval}] == [RunState.cancelled]
            if mode == "interrupt":
                final_history = saved.history
            elif boundary == "cancel":
                assert saved.history == final_history
                assert await anext(events) == ": keepalive\n\n"
                continue
            assert json.loads((await anext(events)).split("data: ")[1])["state"] == "cancelled"
            assert run.id not in await orch.store.stale_ids()
        elif mode == "interrupt":
            if boundary == "scan":
                assert saved.policy["scan_checkpoint"] and saved.state == RunState.scanning
            elif boundary in ("commit", "cancel_crash"):
                from app.services.proc import run_cmd
                intended = saved.policy["local_commit"]
                assert saved.state == RunState.testing and not saved.verified
                assert saved.commit_sha is None
                code, sha = await run_cmd(["git", "rev-parse", "HEAD"], cwd=saved.local_path)
                assert not code and sha.strip() == intended
            else:
                assert saved.policy["candidate_checkpoint"]["node"] == boundary
                assert saved.state == RunState.reviewing and not saved.verified
            assert json.loads((await anext(events)).split("data: ")[1])["state"] == saved.state.value
            async with orch.store.sm() as s, s.begin():
                await s.execute(update(RunRow).where(RunRow.id == run.id).values(
                    updated_at=datetime.now(timezone.utc) - timedelta(minutes=4)))
            assert run.id in await orch.store.stale_ids()
        else:
            expected_state = RunState.completed if boundary == "scan" else RunState.awaiting_approval
            assert saved.state == expected_state, saved.error
            assert sum(h.state == expected_state for h in saved.history) == 1
            assert json.loads((await anext(events)).split("data: ")[1])["state"] == expected_state.value
            if boundary in ("review", "commit"):
                assert saved.verified and saved.commit_sha and saved.commit_sha != saved.base_sha
                assert saved.attempts == len(saved.patch_history) == 1
                if boundary == "commit":
                    assert saved.commit_sha == intended and "local_commit" not in saved.policy
    await events.aclose()
    if boundary == "cancel_crash":
        assert await anext(revoked, None) is None
        final = await anext(slow)
        snapshot = json.loads(final.split("data: ")[1])
        assert snapshot["state"] == "cancelled" and snapshot["local_path"] is None
        assert [entry["state"] for entry in snapshot["history"]] == [entry.state.value for entry in saved.history]
        for frame, expected in ((initial, final), (final, ": keepalive\n\n")):
            cursor = frame.splitlines()[0].removeprefix("id: ")
            reconnect_sid, stream = await open_stream(run, cursor)
            assert await anext(stream) == expected
            await stream.aclose()
            await sessions.delete_session(reconnect_sid)
        await slow.aclose()
        await sessions.delete_session(sid)
        print("Idle reader, revoked session and reconnect cursors passed")
    print("ARQ process and snapshot checks passed for", boundary)


async def exercise():
    from check_http_stream import check_http_stream
    from app.main import app, lifespan, ready
    from app.services.orchestrator import orchestrator
    from app.models.schemas import RunCreate, RunState
    from app.security import sessions
    from app.worker import startup, shutdown, execute_run
    from coordination.claims import Journal
    from coordination.evidence import Scope
    from coordination.events import EventBus
    from tests.test_conduit import Fake, APPROVE, chk

    async with lifespan(app):
        assert (await ready())["mode"] == "postgres+redis"
        queue = orchestrator.queue
        await check_http_stream(orchestrator)
        for boundary in BOUNDARIES:
            await process_recovery(orchestrator, queue, boundary)
        sid, session = sessions.new_session()
        session.user_id = "test"
        await sessions.save_session(sid, session)
        assert (await sessions.load_session(sid)).user_id == "test"
        await queue.delete("session:" + sid)
        assert await sessions.load_session(sid) is None
        sid, pending = sessions.new_session()
        pending.oauth_state, pending.verifier = "state", "verifier"
        await sessions.save_session(sid, pending)
        exchanges = await asyncio.gather(*(sessions.consume_oauth(sid, "state") for _ in range(8)))
        assert sum(bool(result) for result in exchanges) == 1
        marker, verifier = next(result for result in exchanges if result)
        assert verifier == "verifier" and not await sessions.consume_oauth(sid, "state")
        assert await sessions.finish_oauth(sid, marker)
        assert not await sessions.finish_oauth(sid, marker)
        guests = [orchestrator.create(RunCreate(repo_url="https://github.com/example/test"),
                                      f"analyst_{i}", demo=True) for i in range(5)]
        for guest in guests:
            guest.policy["guest"] = True
        results = await asyncio.gather(*(orchestrator.store.reserve(g, 1) for g in guests))
        assert results.count(True) == 1
        winner = guests[results.index(True)]
        winner.state = RunState.cancelled
        await orchestrator.store.save(winner)
        assert await orchestrator.store.reserve(guests[results.index(False)], 1)
        ctx = {"redis": queue}
        await startup(ctx)
        try:
            ctx["orch"].pipe = Fake(APPROVE, chk("passed"))
            run = orchestrator.create(RunCreate(repo_url="https://github.com/example/test"), "test")
            await orchestrator.store.save(run)
            await execute_run(ctx, run.id)
            stored = await orchestrator.store.get(run.id)
            assert stored.state == RunState.awaiting_approval
            await execute_run(ctx, run.id)
            assert (await orchestrator.store.get(run.id)).history == stored.history
            assert not await orchestrator.store.list_runs("other")
            competing = await orchestrator.store.get(run.id)
            claims = await asyncio.gather(*(
                orchestrator.store.claim_delivery(candidate, "pr", "conduit/test", False)
                for candidate in (stored, competing)
            ))
            assert sorted(claims) == [False, True]
            scope = Scope(run_id=run.id, owner_id="test")
            journal = Journal()
            journal.enqueue(scope)

            async def allowed(current):
                return current == scope

            stream = EventBus(journal, queue, 10).stream(scope, allowed)
            try:
                assert (await anext(stream)).seq == 1
                journal.claim(scope, "worker", 30)
                await EventBus(journal, queue).notify(scope, 2)
                assert (await asyncio.wait_for(anext(stream), 3)).seq == 2
            finally:
                await stream.aclose()
                journal.close()
        finally:
            await shutdown(ctx)
    print("Passed migration, pooled persistence, worker replay, session revocation and Redis notification")


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    if len(sys.argv) == 3 and sys.argv[1] in ("interrupt", "resume") and sys.argv[2] in BOUNDARIES:
        if os.environ.get("CONDUIT_DISPOSABLE_CHECK") != "1":
            raise RuntimeError("Fixture workers require a disposable stack")
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(fixture_worker(sys.argv[1], sys.argv[2]))
        return
    name = "conduittest" + secrets.token_hex(6)
    password = secrets.token_hex(24)
    services = {
        "db": dict(image="postgres:16", ports=["127.0.0.1::5432"], tmpfs=["/var/lib/postgresql/data"],
                   environment=dict(POSTGRES_PASSWORD=password, POSTGRES_DB="test"),
                   healthcheck=dict(test=["CMD", "pg_isready", "-U", "postgres"], interval="1s", retries=30)),
        "pool": dict(image="edoburu/pgbouncer", depends_on={"db": {"condition": "service_healthy"}},
                     ports=["127.0.0.1::5432"], environment=dict(DB_HOST="db", DB_USER="postgres",
                     DB_PASSWORD=password, DB_NAME="test", POOL_MODE="transaction", AUTH_TYPE="scram-sha-256")),
        "cache": dict(image="redis:7", ports=["127.0.0.1::6379"], tmpfs=["/data"],
                      command=["redis-server", "--requirepass", password]),
    }
    with tempfile.TemporaryDirectory() as d:
        file = Path(d) / "compose.json"
        file.write_text(json.dumps({"services": services}), encoding="utf-8")

        def compose(*args):
            return subprocess.check_output(["docker", "compose", "-p", name, "-f", str(file), *args],
                                           cwd=d, text=True, timeout=120).strip()
        try:
            compose("up", "-d", "--wait", "--wait-timeout", "60")
            def port(service, number):
                return int(compose("port", service, number).rsplit(":", 1)[1])
            db = "postgresql+asyncpg://postgres:" + password + "@127.0.0.1:"
            os.environ.update(CONDUIT_DISPOSABLE_CHECK="1", CONDUIT_CHECKPOINT_DB="", ENV="dev",
                              LLM_API_KEY="", DATABASE_URL=db + str(port("pool", "5432")) + "/test",
                              MIGRATION_DATABASE_URL=db + str(port("db", "5432")) + "/test",
                              REDIS_URL=f"redis://:{password}@127.0.0.1:{port('cache', '6379')}/0",
                              # A Windows 8.3 TEMP path would make recovery reject the workspace as redirected.
                              WORKSPACE_DIR=str(Path(d).resolve() / "workspace"), CONDUIT_TARGET_RECORDS="",
                              TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                              GITHUB_TOKEN="", GITHUB_CLIENT_ID="", GITHUB_CLIENT_SECRET="",
                              ALLOW_DOCKER_TESTS="false", ALLOW_HOST_TESTS="false")
            subprocess.run([sys.executable, "-B", "-m", "alembic", "upgrade", "head"],
                           check=True, cwd=root, env=dict(os.environ, PYTHONPATH=str(root)))
            asyncio.run(exercise())
        finally:
            compose("down", "--volumes")


if __name__ == "__main__":
    main()
