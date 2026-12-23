import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from app.models.schemas import Run, RunState, StageEvent, TERMINAL


class MemoryStore:
    """Default when no DB/Redis is configured. Persists runs across orchestrator instances."""
    _shared_runs: dict[str, Run] = {}
    _shared_cancel: set[str] = set()
    _admission = Lock()

    def __init__(self):
        self.runs = self._shared_runs
        self._cancel = self._shared_cancel

    async def save(self, run: Run):
        self.runs[run.id] = run

    async def reserve(self, run, limit):
        with self._admission:
            active = sum(1 for r in self.runs.values()
                         if r.state not in TERMINAL and r.state != RunState.awaiting_approval
                         and (r.user_id == run.user_id or
                              (run.policy.get("guest") and r.policy.get("guest"))))
            if active >= limit or run.id in self.runs:
                return False
            self.runs[run.id] = run
            return True

    async def fail_queued(self, run):
        with self._admission:
            if self.runs[run.id].state == RunState.queued:
                self.runs[run.id] = run

    async def claim_delivery(self, run: Run, action: str, branch: str, automatic: bool) -> bool:
        current = self.runs.get(run.id)
        if (not current or current.user_id != run.user_id or current.state.value != "awaiting_approval"
                or current.artifact_digest != run.artifact_digest or current.attempts != run.attempts
                or current.policy.get("delivery_intent") or (automatic and not current.policy.get("auto_pr"))
                or run.id in self._cancel):
            return False
        current.policy["delivery_intent"] = {"action": action, "branch": branch}
        run.policy = current.policy
        return True

    async def get(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)

    async def list_runs(self, user_id: str, limit: int = 30) -> list[Run]:
        rows = [r for r in self.runs.values() if r.user_id == user_id]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return rows[:limit]

    async def count_active(self, user_id: str) -> int:
        return sum(1 for r in self.runs.values() if r.user_id == user_id and r.state not in TERMINAL)

    async def is_cancelled(self, run_id: str) -> bool:
        return run_id in self._cancel

    async def request_cancel(self, run_id: str):
        self._cancel.add(run_id)

    async def protected_run_ids(self) -> list[str]:
        return [r.id for r in self.runs.values() if r.state not in TERMINAL]


class DiskStore(MemoryStore):
    """Also writes the runs of GitHub users to a folder, so a restart keeps them. One process only."""

    def __init__(self, folder: Path):
        self.runs, self._cancel, self.folder = {}, set(), folder
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in folder.glob("*.json"):
            try:
                run = Run.model_validate_json(path.read_bytes())
            except (OSError, ValueError):
                logging.getLogger(__name__).warning("Skipped an unreadable saved run: %s", path.name)
                continue
            self.runs[run.id] = run
            if run.state not in TERMINAL and run.state != RunState.awaiting_approval:
                run.state, run.verified, run.partial = RunState.failed, False, False
                run.error = "CONDUIT restarted before this run finished"
                run.history.append(StageEvent(state=run.state, at=datetime.now(timezone.utc), note=run.error))
                self._write(run)

    def _write(self, run: Run):
        if not run.user_id.isdigit():  # guest and demo ids are random: nobody can sign in to them again
            return
        path = self.folder / f"{run.id}.json"
        new = path.with_suffix(".new")  # a crash while writing must not damage the saved run
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            file.write(run.model_dump_json())
        os.replace(new, path)

    async def save(self, run):
        await super().save(run)
        self._write(run)

    async def reserve(self, run, limit):
        reserved = await super().reserve(run, limit)
        if reserved:
            self._write(run)
        return reserved

    async def claim_delivery(self, run, action, branch, automatic):
        claimed = await super().claim_delivery(run, action, branch, automatic)
        if claimed:
            self._write(run)
        return claimed
