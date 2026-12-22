"""Exercise the real facade with isolated configuration and no external calls."""
import asyncio
import inspect
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import get_args
from unittest.mock import AsyncMock, patch

import pytest


ROOT = Path(__file__).resolve().parents[1]
BASELINE = json.loads((ROOT / "fixtures/legacy.json").read_text(encoding="utf-8"))


@pytest.fixture
def backend(tmp_path, monkeypatch):
    # app.config normally loads orchestr/.env and creates workspaces on import.
    monkeypatch.syspath_prepend(str(ROOT.parent / "orchestr"))
    config = ModuleType("app.config")
    config.WORKSPACE_DIR = tmp_path
    config.WORKSPACE_TTL_HOURS = 24
    config.WORKSPACE_MAX_COUNT = 25
    config.MAX_ATTEMPTS = 2
    config.AUTO_PUBLISH_RELEASED = False
    config.REMOTE_RUNS_RELEASED = False
    config.ALLOW_DOCKER_TESTS = False
    config.STEP_TIMEOUT = 10
    config.TARGET_RECORDS = ""
    config.GITHUB_TOKEN = ""
    config.RUN_RATE_LIMIT_PER_MINUTE = 10
    with patch.dict(sys.modules, {"app.config": config}):
        from app.services import orchestrator
        from app.models import schemas

        yield orchestrator, schemas


def test_facade_contract(backend):
    service, models = backend
    from app.api.runs import Approval

    for method in BASELINE["facade"]:
        assert callable(getattr(service.Orchestrator, method))
    for method, params in BASELINE["pipeline"].items():
        assert list(inspect.signature(getattr(service.Pipeline(), method)).parameters) == params
    assert list(Approval.model_fields) == [*BASELINE["approval_fields"], "commit_sha", "diff_hash", "attempt"]
    assert list(get_args(models.CheckResult.model_fields["status"].annotation)) == BASELINE["check_statuses"]
    assert models.RunCreate(**BASELINE["create"]).model_dump() == {**BASELINE["create"], "target_id": None}


@pytest.mark.parametrize("scenario", ["empty_scan", "rejection"])
def test_scripted_pipeline(backend, scenario):
    service, models = backend
    findings = []
    if scenario == "rejection":
        findings.append(models.Finding(id="F1", rule="fixture", severity="low",
                                       file="example.py", message="Synthetic finding"))
    pipe = AsyncMock(spec=service.Pipeline)
    pipe.head_sha.return_value = "a" * 40
    pipe.scan.return_value = models.ScanResult(status="ok", findings=findings)
    pipe.patch.return_value = models.Patch(status="ok", diff="synthetic")
    pipe.review.return_value = models.Review(status="ok", verdict="rejected")
    orch = service.Orchestrator(pipeline=pipe)
    run = orch.create(models.RunCreate(**BASELINE["create"]), user_id="owner-a")
    asyncio.run(orch._execute(run))
    assert [event.state.value for event in run.history] == BASELINE[scenario]
    assert run.base_sha == "a" * 40 and not run.verified
    assert pipe.patch.await_count == pipe.review.await_count == len(findings)
    pipe.test.assert_not_awaited()
    pipe.commit_push.assert_not_awaited()


@pytest.mark.parametrize("case", ["reverse_failed", "rescan_unavailable"])
def test_block_legacy_false_verification(backend, tmp_path, monkeypatch, case):
    """A1/A2 must fail closed after integration. Keep 899d39e as the original baseline."""
    service, models = backend
    from app.agents import scanner, tester

    from app.services.proc import run_cmd
    source = tmp_path / "example.txt"
    source.write_bytes(b"before\n")
    for args in (["init", "-q"], ["add", "example.txt"],
                 ["-c", "user.name=test", "-c", "user.email=test@invalid", "commit", "-qm", "fixture"]):
        assert asyncio.run(run_cmd(["git", *args], cwd=tmp_path))[0] == 0
    source.write_bytes(b"after\n")
    code, diff = asyncio.run(run_cmd(["git", "diff"], cwd=tmp_path))
    assert code == 0 and diff

    async def command(args, **kwargs):
        if args[:2] == ["git", "apply"]:
            assert "--reverse" in args and "--check" in args
            if case == "reverse_failed":
                return 1, "mismatch"
        return await run_cmd(args, **kwargs)

    status = "unavailable" if case == "rescan_unavailable" else "ok"
    monkeypatch.setattr(tester, "run_cmd", command)
    monkeypatch.setattr(scanner, "scan", AsyncMock(return_value=models.ScanResult(status=status)))
    report = asyncio.run(tester.run_tests(tmp_path, diff))
    review = models.Review(status="ok", verdict="approved")
    if case == "reverse_failed":
        assert report.checks[0].status == "failed" and report.checks[0].exit_code == 1
        scanner.scan.assert_not_awaited()
    else:
        assert [c.status for c in report.checks if c.name == "security rescan"] == ["unavailable"]
    assert service.compute_verdict(review, report) is False
