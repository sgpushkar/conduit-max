from app.models.schemas import Run, TERMINAL


class MemoryStore:
    """Default when no DB/Redis is configured. Persists runs across orchestrator instances."""
    _shared_runs: dict[str, Run] = {}
    _shared_cancel: set[str] = set()

    def __init__(self):
        self.runs = self._shared_runs
        self._cancel = self._shared_cancel

    async def save(self, run: Run):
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
