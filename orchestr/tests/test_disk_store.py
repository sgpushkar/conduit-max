import os
from types import SimpleNamespace

from app import config, main
from app.models.schemas import Run, RunState, ScanResult, Patch
from app.services import team
from app.services.orchestrator import orchestrator
from app.services.store import DiskStore

URL = "https://github.com/example/example"


def run(state, user="123", **over):
    return Run(repo_url=URL, user_id=user, state=state, scan=ScanResult(status="ok"), **over)


async def test_runs_survive_a_restart(tmp_path):
    store = DiskStore(tmp_path / "runs")
    ready = run(RunState.awaiting_approval, verified=True, base_sha="a" * 40, local_path="/work", patch=Patch(status="ok", diff="d\u00e9"))
    ready.artifact_digest = team.digest(ready)
    failed = run(RunState.failed, error="Tests failed")
    for item in (ready, failed):
        await store.save(item)
    again = DiskStore(tmp_path / "runs")
    assert {r.id for r in await again.list_runs("123")} == {ready.id, failed.id}
    assert await again.list_runs("456") == []
    back = await again.get(ready.id)
    assert back == ready and team.digest(back) == ready.artifact_digest
    if os.name == "posix":
        assert (tmp_path / "runs" / f"{ready.id}.json").stat().st_mode & 0o077 == 0


async def test_an_interrupted_run_is_shown_as_failed(tmp_path):
    store = DiskStore(tmp_path)
    assert await store.reserve(waiting := run(RunState.queued), 1)
    for _ in range(2):  # it stays failed, and is only marked once
        back = await DiskStore(tmp_path).get(waiting.id)
        assert back.state == RunState.failed and "restarted" in back.error and len(back.history) == 1
    assert await DiskStore(tmp_path).reserve(run(RunState.queued), 1)  # and does not block new runs


async def test_a_started_delivery_is_not_forgotten(tmp_path):
    store = DiskStore(tmp_path)
    await store.save(ready := run(RunState.awaiting_approval, verified=True))
    assert await store.claim_delivery(ready, "pr", "conduit/x", False)
    again = DiskStore(tmp_path)
    assert not await again.claim_delivery(await again.get(ready.id), "pr", "conduit/x", False)


async def test_guests_are_not_saved_and_a_damaged_file_is_skipped(tmp_path):
    store = DiskStore(tmp_path)
    await store.save(run(RunState.failed, user="analyst_12ab"))
    assert list(tmp_path.iterdir()) == []
    (tmp_path / "bad.json").write_text("{")
    assert DiskStore(tmp_path).runs == {}


async def test_the_folder_setting_turns_it_on(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(config, "USE_QUEUE", False)
    monkeypatch.setattr(orchestrator, "store", orchestrator.store)
    async with main.lifespan(SimpleNamespace()):
        assert isinstance(orchestrator.store, DiskStore)
        assert (await main.runtime())["database"] == "saved on disk"
