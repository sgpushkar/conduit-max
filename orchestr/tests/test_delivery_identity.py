from unittest.mock import AsyncMock

import pytest

from app.models.schemas import Patch, Run
from app.services import team
from app.services.github import GitHub, GitHubError

URL = "https://github.com/example/repo"
BASE = "a" * 40
HEAD = "b" * 40


def test_approval_identity():
    run = Run(repo_url=URL, base_sha=BASE, attempts=1, policy={"repository_id": 42},
              patch=Patch(status="ok", diff="reviewed"))
    original = team.digest(run)
    for updates in ({"repo_url": URL + "2"}, {"base_sha": HEAD}, {"commit_sha": HEAD}, {"attempts": 2},
                    {"policy": {"repository_id": 43}}, {"ref": "other"}):
        assert team.digest(run.model_copy(update=updates)) != original


def response():
    return {"state": "open", "html_url": URL + "/pull/9", "number": 9,
            "head": {"repo": {"id": 42}, "sha": HEAD, "ref": "conduit/test"},
            "base": {"repo": {"id": 42}, "sha": BASE, "ref": "main"}}


@pytest.mark.parametrize("field", ["base", "head", "fork", "url", "closed", "duplicate"])
async def test_reject_ambiguous_result(field):
    gh = GitHub()
    pr = response()
    if field in ("base", "head"):
        pr[field]["sha"] = "c" * 40
    if field == "fork":
        pr["head"]["repo"]["id"] = 43
    if field == "url":
        pr["html_url"] = "https://example.invalid/"
    if field == "closed":
        pr["state"] = "closed"
    gh._req = AsyncMock(side_effect=[GitHubError(422, "exists"), [pr, pr] if field == "duplicate" else [pr]])
    with pytest.raises(GitHubError):
        await gh.create_pr("example", "repo", "conduit/test", "main", "title", "body",
                           repository_id=42, base_sha=BASE, candidate=HEAD)


async def test_interrupted_post_reconciles_with_one_read():
    gh = GitHub()
    gh._req = AsyncMock(side_effect=[GitHubError(502, "unknown"), [response()]])
    result = await gh.create_pr("example", "repo", "conduit/test", "main", "title", "body",
                                repository_id=42, base_sha=BASE, candidate=HEAD)
    assert result == response()
    assert [call.args[0] for call in gh._req.await_args_list] == ["POST", "GET"]


async def test_missing_or_changed_repository_blocks_push():
    from tests.test_v2 import orch, verified_run
    from app.services.orchestrator import PolicyError

    controller = orch()
    run = await verified_run(controller)
    for policy in ({"repository_id": 41}, {}):
        run.policy = policy
        run.artifact_digest = team.digest(run)
        with pytest.raises(PolicyError) as rejected:
            await controller.publish(run, "fixture")
        assert rejected.value.status == 409
    assert not controller.pipe.pushed
