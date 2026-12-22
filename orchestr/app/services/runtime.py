"""Small, time-limited observations. Never expose Docker info or host details."""
import asyncio
import json
import time

from app import config
from app.services.proc import run_cmd

KEY = "conduit:worker:runtime"


async def sandbox_status():
    if not config.ALLOW_DOCKER_TESTS:
        return "disabled"
    code, output = await run_cmd(["docker", "version", "--format", "{{.Server.Version}}"], timeout=4)
    return "engine reachable" if code == 0 and output.strip() else "unavailable"


async def observe(redis):
    while True:
        try:
            sandbox = await sandbox_status()
            await redis.set(KEY, json.dumps({"at": time.time(), "sandbox": sandbox}), ex=120)
        except Exception:
            pass  # a missed observation must expire
        await asyncio.sleep(15)


async def capabilities(pool):
    if pool is None:
        return {"worker": "in process", "sandbox": await sandbox_status(), "queue": "local"}
    try:
        raw = await asyncio.wait_for(pool.get(KEY), timeout=2)
        if not raw:
            return {"worker": "unknown", "sandbox": "unknown", "queue": "connected"}
        record = json.loads(raw)
        age = time.time() - record["at"]
        if not 0 <= age <= 45:
            return {"worker": "stale", "sandbox": "unknown", "queue": "connected"}
        value = record["sandbox"]
        return {"worker": "online", "queue": "connected",
                "sandbox": value if value in ("engine reachable", "disabled", "unavailable") else "unknown"}
    except Exception:
        return {"worker": "unknown", "sandbox": "unknown", "queue": "unavailable"}
