"""Path-policy regression cases. Git uses an inert temporary worktree only."""
import os
from unittest.mock import AsyncMock
import pytest

from app.agents.scanner import parse_semgrep
from app.agents import coder
from app.models.schemas import Finding
from app.services.orchestrator import Pipeline
from app.services.proc import run_cmd


async def repository(root):
    (root / "src").mkdir()
    for name in ("src/one.txt", "two.txt", "space name.txt"):
        (root / name).write_bytes(b"before\n")
    for args in (["init", "-q"], ["add", "."],
                 ["-c", "user.name=fixture", "-c", "user.email=test@invalid", "commit", "-qm", "base"]):
        code, message = await run_cmd(["git", *args], cwd=root)
        assert code == 0, (args, message)
    (root / "local.txt").write_bytes(b"before\n")


def block(name):
    return f"FILE: {name}\n<<<<<<< SEARCH\nbefore\n=======\nafter\n>>>>>>> REPLACE\n"


def patch(name):
    return f"--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-before\n+after\n"


async def test_exact_names_only(tmp_path):
    await repository(tmp_path)
    from app.services.patches import manifest
    files = await manifest(tmp_path)
    for name in ("local.txt", ".git/config", "one.txt", "src/../two.txt", "./two.txt",
                 "src//one.txt", "SRC/one.txt", "src\\one.txt", str(tmp_path / "two.txt")):
        with pytest.raises((ValueError, OSError)):
            files.path(name)
    assert coder._safe_target_path(tmp_path, "one.txt") is None
    assert coder._safe_target_path(tmp_path, "src/one.txt") == tmp_path / "src/one.txt"


async def test_no_partial_block_write(tmp_path):
    await repository(tmp_path)
    assert not coder.apply_search_replace_blocks(tmp_path, block("two.txt") + block("local.txt"))
    assert (tmp_path / "two.txt").read_bytes() == (tmp_path / "local.txt").read_bytes() == b"before\n"


async def test_link_alias_rejected(tmp_path):
    await repository(tmp_path)
    os.link(tmp_path / "two.txt", tmp_path / "alias")
    assert not coder.apply_search_replace_blocks(tmp_path, block("two.txt"))
    assert (tmp_path / "alias").read_bytes() == b"before\n"


async def test_apply_denies_untracked_and_preserves_scratch(tmp_path):
    await repository(tmp_path)
    marker = tmp_path / ".conduit.patch"
    marker.write_bytes(b"untouched")
    pipe = Pipeline()
    assert not await pipe.apply(tmp_path, patch("local.txt"))
    assert not await pipe.apply(tmp_path, patch("two.txt") + patch("local.txt"))
    assert (tmp_path / "two.txt").read_bytes() == b"before\n"
    assert await pipe.apply(tmp_path, patch("src/one.txt"))
    assert marker.read_bytes() == b"untouched"


async def test_finding_scope_and_context(tmp_path, monkeypatch):
    await repository(tmp_path)
    model = AsyncMock(return_value=block("two.txt"))
    monkeypatch.setattr(coder.llm, "complete", model)
    def finding(name):
        return Finding(id="f", rule="fixture", message="example", severity="low", file=name)
    assert not (await coder._patch_batch(tmp_path, [finding("local.txt")]))[0]
    model.assert_not_awaited()
    assert not (await coder._patch_batch(tmp_path, [finding("src/one.txt")]))[0]
    model.return_value = patch("two.txt")
    assert not (await coder._patch_batch(tmp_path, [finding("src/one.txt")]))[0]
    assert (tmp_path / "two.txt").read_bytes() == b"before\n"


async def test_linked_ancestor_denied(tmp_path):
    from app.services.patches import manifest
    await repository(tmp_path)
    original = tmp_path / "src"
    moved = tmp_path / "moved"
    original.rename(moved)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(moved), str(original))
    else:
        original.symlink_to(moved, target_is_directory=True)
    files = await manifest(tmp_path)
    with pytest.raises(ValueError):
        files.path("src/one.txt")
    assert not await Pipeline().apply(tmp_path, patch("src/one.txt"))
    assert (moved / "one.txt").read_bytes() == b"before\n"


async def test_restore_only_tracked_edits(tmp_path):
    from app.services.patches import restore
    await repository(tmp_path)
    path = tmp_path / "space name.txt"
    path.write_bytes(b"first\n")
    code, checkpoint = await run_cmd(["git", "diff"], cwd=tmp_path)
    assert not code and checkpoint
    path.write_bytes(b"second\n")
    assert not await restore(tmp_path, patch("local.txt"))
    assert path.read_bytes() == b"second\n"
    assert await restore(tmp_path, checkpoint)
    assert path.read_bytes() == b"first\n"
    assert (tmp_path / "local.txt").read_bytes() == b"before\n"


async def test_refuse_path_disagreement_and_metadata(tmp_path):
    from app.services.patches import manifest
    await repository(tmp_path)
    files = await manifest(tmp_path)
    for diff in (patch("two.txt").replace("b/two.txt", "b/src/one.txt"),
                 "diff --git a/two.txt b/two.txt\n" + patch("src/one.txt"),
                 "diff --git a/two.txt b/two.txt\nold mode 100644\nnew mode 100755\n",
                 patch(".git/config"), patch("src/../two.txt"), patch("two.txt") + patch("local.txt")):
        with pytest.raises(ValueError):
            files.targets(diff)


def test_semgrep_windows_paths_match_tracked_names():
    """Semgrep on Windows reports backslashes; Git tracks forward slashes."""
    raw = '{"results":[{"check_id":"r","path":".github\\\\workflows\\\\ci.yml","start":{"line":7},"extra":{}}]}'
    assert parse_semgrep(raw)[0].file == ".github/workflows/ci.yml"
