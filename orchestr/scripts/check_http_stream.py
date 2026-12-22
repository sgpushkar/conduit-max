"""Loopback HTTP checks for the disposable check_services stack."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
import multiprocessing
import os
from pathlib import Path
import socket
import tempfile

import httpx
from anyio import fail_after


def _serve(listener, records):
    import uvicorn

    os.environ["CONDUIT_TARGET_RECORDS"] = str(records)
    config = uvicorn.Config("app.main:app", access_log=False, log_level="warning", lifespan="on")
    uvicorn.Server(config).run(sockets=[listener])


@asynccontextmanager
async def _api(records, client):
    # Each Windows event loop needs its own listener after a process crash.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        client.base_url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        process = multiprocessing.get_context("spawn").Process(target=_serve, args=(listener, records))
        process.start()
    try:
        with fail_after(30):
            while process.is_alive():
                try:
                    response = await client.get("/ready", timeout=1)
                    if response.status_code == 200 and response.json()["mode"] == "postgres+redis":
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.15)
            else:
                raise RuntimeError("Disposable API exited during startup")
        yield process
    finally:
        if process.is_alive():
            process.kill()
        await asyncio.to_thread(process.join, 10)
        assert not process.is_alive()
        process.close()


async def _frame(lines):
    with fail_after(10):
        while True:
            line = await anext(lines)
            if line.startswith(":"):
                continue
            if line:
                assert line.startswith("id: ")
                assert await anext(lines) == "event: run"
                data = await anext(lines)
                assert data.startswith("data: ") and await anext(lines) == ""
                return line[4:], json.loads(data[6:])


async def _exercise(orch, records, client, run, sid):
    from app.models.schemas import RunState
    from app.security import sessions

    path = f"/api/runs/{run.id}/events"
    async with _api(records, client) as process:
        async with client.stream("GET", path) as response:
            assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
            lines = response.aiter_lines()
            cursor, initial = await _frame(lines)
            assert initial["state"] == "queued" and initial["local_path"] is None
            process.kill()
            try:
                assert await anext(lines, None) is None
            except (httpx.ReadError, httpx.RemoteProtocolError):
                pass  # A killed HTTP server can reset an incomplete chunked response.

    for state in (RunState.cloning, RunState.scanning):
        orch.transition(run, state)
        await orch.store.save(run)

    async with _api(records, client):
        async with client.stream("GET", path, headers={"Last-Event-ID": cursor}) as response:
            current, snapshot = await _frame(response.aiter_lines())
            assert current != cursor and snapshot["state"] == "scanning"
            assert [e["state"] for e in snapshot["history"]] == ["cloning", "scanning"]

        # A client disconnects, then reconnects without consuming further updates.
        async with client.stream("GET", path, headers={"Last-Event-ID": current}) as slow:
            delayed = slow.aiter_lines()
            assert await anext(delayed) == ": keepalive"
            async with client.stream("GET", path) as peer:
                lines = peer.aiter_lines()
                assert await _frame(lines) == (current, snapshot)
                orch.transition(run, RunState.completed)
                await orch.store.save(run)
                final, completed = await _frame(lines)
                assert completed["state"] == "completed" and final != current
                assert (await client.get("/ready")).status_code == 200
                assert await _frame(delayed) == (final, completed)

                replacement = records.with_suffix(".new")
                replacement.write_text("[]", encoding="utf-8")
                replacement.replace(records)
                with fail_after(6):
                    for reader in (lines, delayed):
                        async for line in reader:
                            assert line in ("", ": keepalive")
        async with client.stream("GET", path) as denied:
            assert denied.status_code == 403
        await sessions.delete_session(sid)
        async with client.stream("GET", path) as expired:
            assert expired.status_code == 401


async def check_http_stream(orch):
    from app.models.schemas import Run
    from app.security import sessions
    from app.services.team import Recording

    if os.environ.get("CONDUIT_DISPOSABLE_CHECK") != "1":
        raise RuntimeError("HTTP checks require disposable services")
    row = Recording.model_validate_json(json.dumps(dict(
        owner="stream-owner", target_id="fixture", revision=1, mode="read_only",
        repo_url="https://github.com/example/example", base_sha="a" * 40,
        expires=(datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        domains=["os_services"], coverage=[], observations=[])))
    run = Run(user_id=row.owner, repo_url=row.repo_url, base_sha=row.base_sha,
              target_id=row.target_id, target_pin=row.pin(), local_path="private-fixture")
    await orch.store.save(run)
    sid, session = sessions.new_session()
    session.user_id, session.token = row.owner, "synthetic-session"
    await sessions.save_session(sid, session)
    try:
        with tempfile.TemporaryDirectory() as directory:
            records = Path(directory) / "targets.json"
            records.write_text("[" + row.model_dump_json() + "]", encoding="utf-8")
            async with httpx.AsyncClient(trust_env=False, timeout=10,
                                         cookies={sessions.COOKIE: sid}) as client:
                await _exercise(orch, records, client, run, sid)
    finally:
        await sessions.delete_session(sid)
    print("Loopback SSE disconnect, API restart, delayed reader and target revocation passed")
