from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app import config
from app.api import agent, auth, repos, runs
from app.services import coderun
from app.services.orchestrator import orchestrator
from app.services.runtime import capabilities
from app.security.sessions import set_session_redis

@asynccontextmanager
async def lifespan(_):
    pool = engine = None
    if config.USE_QUEUE:
        from arq import create_pool
        from arq.connections import RedisSettings
        from sqlalchemy import text
        from app.db.store import PgStore, make_engine, make_sessionmaker
        from app.security import crypto
        crypto.encrypt("check")  # fail fast without TOKEN_ENCRYPTION_KEY
        engine = make_engine(config.DATABASE_URL)
        pool = await create_pool(RedisSettings.from_dsn(config.REDIS_URL))
        set_session_redis(pool)
        runs.run_limiter.set_redis(pool)
        orchestrator.store, orchestrator.queue = PgStore(make_sessionmaker(engine), pool), pool
        app.state.ping = lambda: _ping(engine, pool, text)
    elif config.RUNS_DIR:
        from app.services.store import DiskStore
        orchestrator.store = DiskStore(Path(config.RUNS_DIR))
    try:
        yield
    finally:
        set_session_redis(None)
        runs.run_limiter.set_redis(None)
        if pool: await pool.aclose()
        if engine: await engine.dispose()


async def _ping(engine, pool, text):
    async with engine.connect() as c:
        await c.execute(text("SELECT 1"))
    await pool.ping()


app = FastAPI(title="CONDUIT orchestr", version="0.2.0", lifespan=lifespan)
app.state.fixture_channel = agent.Channel()
app.include_router(agent.router)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-CSRF-Token"], allow_credentials=True)
app.include_router(auth.router)
app.include_router(repos.router)
app.include_router(runs.router)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/runtime")
async def runtime():
    if not config.USE_QUEUE:
        return {"worker": "in process", "queue": "local", "database": "saved on disk" if config.RUNS_DIR else "memory",
                "sandbox": "two layers" if coderun.ENABLED else "unprobed" if config.ALLOW_DOCKER_TESTS else "disabled"}
    observations = await capabilities(orchestrator.queue)
    try:
        await app.state.ping()
        database = "connected"
    except Exception:
        database = "unknown"
    return {**observations, "database": database}


@app.get("/ready")
async def ready():
    if not config.USE_QUEUE:
        return {"status": "ok", "mode": "memory"}
    try:
        await app.state.ping()
    except Exception:
        raise HTTPException(503, "Database or Redis unavailable")
    return {"status": "ok", "mode": "postgres+redis"}


class UiFiles(StaticFiles):
    """Make browsers ask for a newer page, or they keep showing the old UI after a rebuild."""
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


if config.UI_DIR.is_dir():  # last, so every API route wins
    app.mount("/", UiFiles(directory=config.UI_DIR, html=True))
