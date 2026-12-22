from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app.db.models import RunRow
from app.models.schemas import Run, RunState, TERMINAL


def make_engine(url: str):
    if url.startswith("postgresql"):
        # PgBouncer transaction mode: no server-side prepared statements
        return create_async_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5,
                                   connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0})
    return create_async_engine(url)


def make_sessionmaker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


class PgStore:
    def __init__(self, sm, redis):
        self.sm, self.redis = sm, redis

    async def reserve(self, run, limit):
        # The queued row is the reservation. Terminal writes release it atomically.
        async with self.sm() as s, s.begin():
            dialect = s.get_bind().dialect.name
            if dialect == "postgresql":
                await s.execute(text("SET TRANSACTION ISOLATION LEVEL READ COMMITTED"))
                await s.execute(text("SELECT pg_advisory_xact_lock(77580321)"))
            elif dialect == "sqlite":
                await s.execute(text("BEGIN IMMEDIATE"))
            else:
                raise RuntimeError("Unsupported admission store")
            scope = RunRow.user_id == run.user_id
            if run.policy.get("guest"):
                scope = scope | RunRow.data["policy"]["guest"].as_boolean().is_(True)
            inactive = [state.value for state in TERMINAL | {RunState.awaiting_approval}]
            count = await s.scalar(select(func.count()).select_from(RunRow).where(
                scope, RunRow.state.not_in(inactive)))
            if count >= limit:
                return False
            s.add(RunRow(id=run.id, user_id=run.user_id, state=run.state.value,
                         data=run.model_dump(mode="json")))
            return True

    async def fail_queued(self, run):
        async with self.sm() as s, s.begin():
            await s.execute(update(RunRow).where(
                RunRow.id == run.id, RunRow.user_id == run.user_id,
                RunRow.state == RunState.queued.value,
            ).values(state=run.state.value, data=run.model_dump(mode="json")))

    async def stale_ids(self):
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=120)
        inactive = [state.value for state in TERMINAL | {RunState.awaiting_approval}]
        async with self.sm() as s:
            return (await s.scalars(select(RunRow.id).where(
                RunRow.updated_at < cutoff, RunRow.state.not_in(inactive)
            ).order_by(RunRow.updated_at).limit(32))).all()

    async def claim_stale(self, run_id):
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=120)
        async with self.sm() as s, s.begin():
            row = await s.get(RunRow, run_id, with_for_update=True)
            if not row or RunState(row.state) in TERMINAL | {RunState.awaiting_approval}:
                return None
            run = Run.model_validate(row.data)
            if run.policy.get("delivery_intent"):
                return None
            run.policy["generation"] = run.policy.get("generation", 0) + 1
            result = await s.execute(update(RunRow).where(
                RunRow.id == run_id, RunRow.updated_at < cutoff, RunRow.state == row.state,
            ).values(data=run.model_dump(mode="json"), updated_at=func.now())
                .execution_options(synchronize_session=False))
            return run if result.rowcount == 1 else None

    async def heartbeat(self, run):
        async with self.sm() as s, s.begin():
            row = await s.get(RunRow, run.id, with_for_update=True)
            if (not row or row.data.get("policy", {}).get("generation", 0)
                    != run.policy.get("generation", 0)):
                return False
            row.updated_at = datetime.now(timezone.utc)
            return True

    async def save(self, run: Run):
        async with self.sm() as s, s.begin():
            row = await s.get(RunRow, run.id, with_for_update=True)
            if row:
                if row.user_id != run.user_id:
                    raise PermissionError("run owner changed")
                policy = row.data.get("policy", {})
                if policy.get("generation", 0) != run.policy.get("generation", 0):
                    raise PermissionError("Superseded worker")
                if RunState(row.state) in TERMINAL and row.state != run.state.value:
                    raise PermissionError("Terminal outcome already recorded")
                if policy.get("cancel_requested"):
                    run.policy["cancel_requested"] = True
                    if run.state != RunState.cancelled:
                        from app.services.team import RunCancelled
                        raise RunCancelled()
                pending = row.data.get("policy", {}).get("delivery_intent")
                if pending and not run.policy.get("delivery_intent"):
                    raise PermissionError("stale delivery state")
                if not row.data.get("policy", {}).get("auto_pr", False):
                    run.policy["auto_pr"] = False
                    if ("automation revoked by user" in row.data.get("policy", {}).get("actions", [])
                            and "automation revoked by user" not in run.policy["actions"]):
                        run.policy["actions"].append("automation revoked by user")
                row.state, row.data = run.state.value, run.model_dump(mode="json")
            else:
                s.add(RunRow(id=run.id, user_id=run.user_id, state=run.state.value, data=run.model_dump(mode="json")))

    async def claim_clone(self, run: Run) -> bool:
        """Only one worker can move a queued row to the first persisted stage."""
        if run.state != RunState.cloning:
            raise ValueError("expected cloning transition")
        async with self.sm() as s, s.begin():
            current = await s.get(RunRow, run.id, with_for_update=True)
            if not current or current.user_id != run.user_id or current.state != RunState.queued.value:
                return False
            saved = Run.model_validate(current.data)
            if saved.policy.get("generation", 0) != run.policy.get("generation", 0):
                return False
            run.policy = saved.policy
            result = await s.execute(update(RunRow).where(
                RunRow.id == run.id, RunRow.user_id == run.user_id, RunRow.state == RunState.queued.value,
            ).values(state=run.state.value, data=run.model_dump(mode="json")))
            return result.rowcount == 1

    async def revoke(self, run_id, owner):
        async with self.sm() as s, s.begin():
            row = await s.get(RunRow, run_id, with_for_update=True)
            if not row or row.user_id != owner:
                raise PermissionError("unknown run")
            run = Run.model_validate(row.data)
            run.policy["auto_pr"] = False
            run.policy["actions"].append("automation revoked by user")
            row.data = run.model_dump(mode="json")
            return run.policy

    async def claim_delivery(self, run: Run, action: str, branch: str, automatic: bool) -> bool:
        async with self.sm() as s, s.begin():
            row = await s.get(RunRow, run.id, with_for_update=True)
            if not row or row.user_id != run.user_id or row.state != RunState.awaiting_approval.value:
                return False
            current = Run.model_validate(row.data)
            if (current.artifact_digest != run.artifact_digest or current.attempts != run.attempts
                    or current.policy.get("delivery_intent") or (automatic and not current.policy.get("auto_pr"))):
                return False
            current.policy["delivery_intent"] = {"action": action, "branch": branch}
            row.data = current.model_dump(mode="json")
            run.policy = current.policy
            return True

    async def get(self, run_id: str):
        async with self.sm() as s:
            row = await s.get(RunRow, run_id)
            return Run.model_validate(row.data) if row else None

    async def list_runs(self, user_id: str, limit: int = 30) -> list[Run]:
        async with self.sm() as s:
            q = select(RunRow).where(RunRow.user_id == user_id).order_by(RunRow.created_at.desc()).limit(limit)
            rows = (await s.execute(q)).scalars().all()
            return [Run.model_validate(r.data) for r in rows]

    async def count_active(self, user_id: str) -> int:
        terminal_vals = [t.value for t in TERMINAL]
        async with self.sm() as s:
            q = select(func.count()).select_from(RunRow).where(
                RunRow.user_id == user_id,
                RunRow.state.not_in(terminal_vals),
            )
            return int((await s.execute(q)).scalar_one() or 0)

    async def is_cancelled(self, run_id: str) -> bool:
        async with self.sm() as s:
            row = await s.get(RunRow, run_id)
            if row and row.data.get("policy", {}).get("cancel_requested"):
                return True
        return bool(await self.redis.exists(f"cancel:{run_id}"))

    async def request_cancel(self, run_id: str):
        async with self.sm() as s, s.begin():
            row = await s.get(RunRow, run_id, with_for_update=True)
            if not row or RunState(row.state) in TERMINAL | {RunState.awaiting_approval}:
                return False
            run = Run.model_validate(row.data)
            run.policy["cancel_requested"] = True
            row.data = run.model_dump(mode="json")
        return True

    async def protected_run_ids(self) -> list[str]:
        async with self.sm() as s:
            q = select(RunRow.id).where(RunRow.state.not_in([t.value for t in TERMINAL]))
            return list((await s.scalars(q)).all())
