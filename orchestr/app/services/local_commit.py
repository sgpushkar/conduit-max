"""Prepare a fixture commit object before making its branch visible at that object."""
import re

from app.services.proc import run_cmd


def _oid(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value):
        raise ValueError("Invalid object identity")
    return value


async def _git(work, *args):
    code, output = await run_cmd(["git", "--no-replace-objects", "--literal-pathspecs",
                                  "-c", "core.hooksPath=", *args], cwd=work, timeout=30)
    if code or len(output) >= 5_000_000:
        raise ValueError("Cannot establish local candidate state")
    return output


async def prepare(work, run, branch, paths, message):
    """Stage only prevalidated literal paths. Never reset an existing branch."""
    base = _oid(run.base_sha)
    if not paths or (await _git(work, "rev-parse", "HEAD")).strip() != base:
        raise ValueError("Candidate base changed")
    await _git(work, "checkout", "-b", branch, base)
    await _git(work, "add", "--", *paths)
    if await _git(work, "diff", "--cached", "--no-ext-diff", base, "--") != run.patch.diff:
        raise ValueError("Staged candidate changed")
    tree = _oid((await _git(work, "write-tree")).strip())
    commit = await _git(work, "-c", "user.name=CONDUIT", "-c", "user.email=conduit@users.noreply.github.com",
                        "commit-tree", tree, "-p", base, "-m", message)
    return _oid(commit.strip())


async def finish(work, run, branch, store):
    """Advance only the intended branch, once, from the recorded parent."""
    commit = _oid(run.policy["local_commit"])
    base = _oid(run.base_sha)
    ref = "refs/heads/" + branch
    if (await _git(work, "symbolic-ref", "HEAD")).strip() != ref:
        raise ValueError("Unexpected candidate branch")
    head = (await _git(work, "rev-parse", ref)).strip()
    if head not in (base, commit) or (await _git(work, "show", "-s", "--format=%P", commit)).strip() != base:
        raise ValueError("Unexpected candidate history")
    if await _git(work, "diff", "--no-ext-diff", base, commit, "--") != run.patch.diff:
        raise ValueError("Candidate diff changed")
    await _git(work, "diff", "--cached", "--quiet", "--no-ext-diff", commit, "--")
    await _git(work, "diff", "--quiet", "--no-ext-diff", "--")
    if await _git(work, "ls-files", "--others", "-z"):
        raise ValueError("Unexpected workspace files")
    if not await store.heartbeat(run):
        raise PermissionError("Superseded worker")
    if await store.is_cancelled(run.id):
        from app.services.team import RunCancelled
        raise RunCancelled()
    if head == base:
        await _git(work, "update-ref", ref, commit, base)
    if ((await _git(work, "symbolic-ref", "HEAD")).strip() != ref
            or (await _git(work, "rev-parse", "HEAD")).strip() != commit
            or await _git(work, "status", "--porcelain", "--ignored")):
        raise ValueError("Local commit could not be confirmed")
    return commit
