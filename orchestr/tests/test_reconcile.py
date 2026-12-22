from unittest.mock import AsyncMock

import pytest

from app.models.schemas import Run, RunState, Patch
from app.services import team
from app.services.github import GitHub
from app.services.orchestrator import Orchestrator, PolicyError
from tests.test_delivery_identity import URL, HEAD, BASE, response
from tests.test_store import mk


@pytest.mark.parametrize("mode", ["branch", "pr", "unknown", "changed", "cancelled", "missing"])
async def test_restart_reconciliation_is_read_only(tmp_path, mode):
    store = await mk(tmp_path)
    run = Run(repo_url=URL, user_id="fixture", base_sha=BASE, commit_sha=HEAD, ref="main",
              state=RunState.awaiting_approval, verified=True, attempts=1,
              patch=Patch(status="ok", diff="reviewed"),
              policy={"actions": [], "repository_id": 42, "auto_pr": False})
    run.artifact_digest = team.digest(run)
    await store.save(run)
    if mode != "missing":
        assert await store.claim_delivery(run, "branch" if mode == "branch" else "pr", "conduit/test", False)
    if mode == "cancelled":
        await store.redis.set("cancel:" + run.id, "1")
    provider = GitHub()
    provider._req = AsyncMock(side_effect=[
        {"full_name": "example/repo", "id": 42, "permissions": {"push": True}},
        {"commit": {"sha": BASE}},
        {"commit": {"sha": BASE if mode == "changed" else HEAD}},
        [] if mode == "unknown" else [response()],
    ])
    orch = Orchestrator(gh=lambda token: provider, store=store)
    snapshot = await store.get(run.id)
    if mode in ("branch", "pr"):
        await orch.reconcile(snapshot, "fixture")
        saved = await store.get(run.id)
        assert saved.state == RunState.completed
        assert saved.pr_url == (response()["html_url"] if mode == "pr" else None)
        with pytest.raises(PolicyError):
            await orch.reconcile(saved, "fixture")
        assert provider._req.await_count == (3 if mode == "branch" else 4)
    else:
        with pytest.raises(PolicyError):
            await orch.reconcile(snapshot, "fixture")
        assert (await store.get(run.id)).state == RunState.awaiting_approval
    assert all(call.args[0] == "GET" for call in provider._req.await_args_list)
