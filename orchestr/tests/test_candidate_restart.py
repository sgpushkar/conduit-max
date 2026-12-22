"""Interrupt between graph nodes with a real fixture checkout and no provider calls."""
import asyncio
from pathlib import Path

import pytest

from app import config
from app.models.schemas import Finding, Patch, Review, Run, RunState, ScanResult
from app.services.orchestrator import DEMO_URL, Orchestrator, Pipeline
from app.services.proc import run_cmd
from app.worker import execute_run, recover_run
from coordination.checkpoints import memory
from tests.test_conduit import chk
from tests.test_recovery import expire
from tests.test_store import mk


class Candidate(Pipeline):
    def __init__(self):
        self.calls = []

    async def scan(self, work):
        self.calls.append("scan")
        return ScanResult(status="ok", findings=[
            Finding(id="fixture", file="users.py", line=1, severity="low", rule="fixture", message="fixture")])

    async def patch(self, work, scan, feedback, generate=False):
        self.calls.append("patch")
        path = work / "users.py"
        path.write_bytes(path.read_bytes() + b"\n# local fixture\n")
        code, diff = await run_cmd(["git", "diff", "--no-ext-diff"], cwd=work)
        assert code == 0
        return Patch(status="ok", diff=diff)

    async def review(self, scan, patch, work=None):
        self.calls.append("review")
        return Review(status="ok", verdict="approved")

    async def test(self, work, diff, findings=None):
        self.calls.append("test")
        return chk("passed")


@pytest.mark.parametrize("stage,saver,scenario", [
    ("patch", True, ""), ("review", True, ""), ("test", True, ""),
    ("review", False, ""), ("patch", True, "file"), ("review", True, "record"),
    ("patch", True, "graph_saved"), ("patch", True, "retry"),
    ("test", True, "cancel"), ("review", True, "in_flight"),
    ("test", True, "verdict"),
])
async def test_candidate_restart(tmp_path, monkeypatch, stage, saver, scenario):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path / "work")
    store = await mk(tmp_path)
    if saver:
        store.checkpointer = memory()
    limit = 2 if scenario == "retry" else 1
    run = Run(repo_url=DEMO_URL, demo=True, max_attempts=limit)
    await store.save(run)
    pipeline = Candidate()
    if scenario == "retry":
        async def review_again(scan, patch, work=None):
            pipeline.calls.append("review")
            verdict = "changes_requested" if pipeline.calls.count("review") == 1 else "approved"
            return Review(status="ok", verdict=verdict, summary="fixture")
        pipeline.review = review_again
    save = store.save
    barrier = asyncio.Event()
    next_state = {"patch": RunState.reviewing, "review": RunState.testing,
                  "test": RunState.awaiting_approval}[stage]

    async def pause(row):
        if not barrier.is_set() and row.attempts == limit and row.state == next_state and scenario != "in_flight":
            barrier.set()
            await asyncio.Event().wait()
        await save(row)
        checkpoint = row.policy.get("candidate_checkpoint", {}).get("node")
        if not barrier.is_set() and row.attempts == limit and (
            (scenario == "in_flight" and row.state == next_state)
            or (scenario not in ("graph_saved", "in_flight") and checkpoint == stage)
        ):
            barrier.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(store, "save", pause)
    first = asyncio.create_task(execute_run({"orch": Orchestrator(pipeline, store=store)}, run.id))
    try:
        await asyncio.wait_for(barrier.wait(), 45)
        saved = await store.get(run.id)
        assert not saved.verified
        if scenario == "file":
            (Path(saved.local_path) / "users.py").write_text("changed")
        if scenario == "record":
            saved.review.summary = "changed"
            await save(saved)
        if scenario == "verdict":
            saved.verified = True
            await save(saved)
        if scenario == "cancel":
            await store.request_cancel(run.id)
        await expire(store, run)
        ctx = {"orch": Orchestrator(pipeline, store=store)}
        calls = pipeline.calls.copy()
        await recover_run(ctx, run.id)
        await recover_run(ctx, run.id)
        current = await store.get(run.id)
        if scenario in ("file", "record", "in_flight", "cancel", "verdict"):
            expected = RunState.cancelled if scenario == "cancel" else RunState.failed
            assert current.state == expected and not current.verified
            assert pipeline.calls == calls
            return
        assert current.state == RunState.awaiting_approval, current.error
        assert current.verified and current.commit_sha != current.base_sha
        assert current.attempts == len(current.patch_history) == limit
        assert pipeline.calls == ["scan"] + ["patch", "review"] * limit + ["test"]
    finally:
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
