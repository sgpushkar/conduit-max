"""Delivery policy tests with synthetic proofs and no outbound GitHub effects."""
import asyncio
import os
import subprocess
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from coordination.admission import Admission, Authority, Denied, Limits, RunScope
from coordination.contracts import Candidate, Check, Coverage, EvidenceRef, Review
from coordination.delivery import Access, Approval, Conflict, Delivery, Proof, ProposalContent, Reviewed, bundle_digest
from coordination.evidence import Scope, seal_patch
from coordination.verdict import Execution, Requirements, Results


NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=30)
PATCH = b"--- a/file\n+++ b/file\n@@ -1 +1 @@\n-before\n+after\n"
SCOPE = RunScope(owner_id="42", run_id="run-a", repo_url="https://github.com/example/fixture",
                 ref="main", base_sha="base", deadline_at=END)
IDS = ("integrity", "rescan", "pytest")


def proof(digest):
    binding = dict(schema_version="1.0.0", run_id="run-a", artifact_digest=digest)
    plan = Requirements(**binding, finding_id="f1", base_sha="base", base_tree="original",
                        candidate_tree="edited", started_at=NOW, ruleset_id="rules",
                        expected_files=1, suites=("pytest",))
    checks = []
    for key in IDS:
        ref = EvidenceRef(id=key, source_agent="tester", source_type="test_output", ref_id=key,
                          captured_at=NOW, excerpt_redacted="fixture", limitations=(),
                          base_sha="base", artifact_digest=digest)
        checks.append(Check(id=key, finding_ids=("f1",), proposal_ids=(), artifact_digest=digest,
                            required=True, applicable=True, status="passed", evidence_refs=(ref,)))
    review = Review(artifact_digest=digest, finding_ids=("f1",), verdict="approved",
                    issues=(), summary_redacted="fixture")
    candidate = Candidate(**binding, finding_id="f1", required_check_ids=IDS,
                          review=review, checks=tuple(checks))
    results = Results(**binding, tested_tree="edited", patch_bytes=len(PATCH), finished_at=NOW,
                      executions=tuple(Execution(check_id=k, evidence_id=k, exit_code=0,
                                                 tests_run=1) for k in IDS),
                      rescan=Coverage(domain="sast", tool="fixture", status="completed",
                                      ruleset_id="rules", expected_count=1, inspected_count=1),
                      remaining_findings=())
    return Proof(attempt=1, plan=plan, candidate=candidate, results=results)


class Harness:
    def __init__(self, demo=False):
        scope = SCOPE.model_copy(update={"owner_id": "demo:42"}) if demo else SCOPE
        self.owner = Scope(run_id=scope.run_id, owner_id=scope.owner_id)
        self.auth = Authority(scope=scope, subject_id="42", identity="demo" if demo else "github",
                              access="fixture" if demo else "actor", expires_at=END)
        self.lookup = AsyncMock(side_effect=lambda _: self.auth)
        admission = Admission(self.lookup, Limits(per_owner=1, total=1), scope.repo_url, lambda: NOW)
        cipher = Fernet(Fernet.generate_key())
        self.encrypt = lambda s: cipher.encrypt(s.encode()).decode()
        self.sealed = seal_patch(self.owner, PATCH, END, self.encrypt)
        digest = bundle_digest(PATCH, ())
        self.reviewed = Reviewed(scope=scope, attempt=1, artifact=self.sealed.ref, digest=digest,
                                 tree="edited", expires_at=END, finding_ids=("f1",), proposals=())
        self.proofs = (proof(digest),)
        self.access = Access(actor_id=scope.owner_id, current=self.reviewed, pending=True,
                             push_allowed=True, credential_owner=scope.owner_id,
                             default_branch="main", remote_base="base")
        self.port = AsyncMock()
        self.port.access.side_effect = lambda *_: self.access
        self.port.reconstruct.return_value = "edited"
        self.port.ensure_effect.side_effect = lambda step, *_: f"receipt-{step}"
        self.gate = Delivery(admission, self.port, lambda s: cipher.decrypt(s.encode()).decode())

    async def submit(self, route="approve", action="pr", **changes):
        payload = dict(confirm=True, action=action, commit_sha="base", attempt=1,
                       diff_hash=self.reviewed.digest, branch="conduit/fix" if action in ("pr", "branch") else None)
        payload.update(changes)
        return await self.gate.approve(route, Approval(**payload), self.reviewed, self.sealed, self.proofs)

    @property
    def effects(self):
        return [call.args[0] for call in self.port.ensure_effect.await_args_list]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["approve", "approval"])
@pytest.mark.parametrize("case", ["hash", "base", "attempt", "tree", "artifact", "proposal",
                                  "expired", "remote_base", "proof", "missing", "unverified"])
async def test_conflict_before_writes(route, case):
    h = Harness()
    args = {}
    if case == "hash":
        args["diff_hash"] = "0" * 64
    elif case == "attempt":
        args["attempt"] = 2
    elif case == "base":
        args["commit_sha"] = "another"
    elif case == "tree":
        h.port.reconstruct.return_value = "extra-file"
    elif case == "remote_base":
        h.access = h.access.model_copy(update={"remote_base": "moved"})
    elif case == "proof":
        h.proofs = (h.proofs[0].model_copy(update={"attempt": 2}),)
    elif case == "missing":
        h.proofs = ()
    elif case == "unverified":
        h.proofs = (proof("0" * 64),)
    else:
        if case == "expired":
            update = {"expires_at": NOW}
        elif case == "artifact":
            h.sealed = seal_patch(h.owner, PATCH + b"\n", END, h.encrypt)
            update = {"artifact": h.sealed.ref}
        else:
            proposal = ProposalContent(
                id="p", kind="host_instruction", finding_ids=("f1",),
                evidence_refs=h.proofs[0].candidate.checks[0].evidence_refs,
                component="proxy", change_redacted="example", pre_checks=("inspect",),
                impact="example", risk="low", rollback=("restore",), manual_verification=("review",))
            other = proposal.model_copy(update={"id": "q"})
            assert bundle_digest(PATCH, (proposal, other)) != bundle_digest(PATCH, (other, proposal))
            update = {"proposals": (proposal,)}
        h.reviewed = h.reviewed.model_copy(update=update)
        h.access = h.access.model_copy(update={"current": h.reviewed})
    with pytest.raises(Conflict):
        await h.submit(route, **args)
    assert not h.effects


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [{"confirm": False}, {"confirm": 1}, {"branch": "main"},
                                 {"branch": "conduit/../x"}, {"branch": "conduit/.hidden"},
                                 {"branch": "conduit/x.lock"}, {"token": "forbidden"}])
async def test_invalid_requests(bad):
    h = Harness()
    with pytest.raises(ValidationError):
        await h.submit(**bad)
    assert not h.effects


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"actor_id": "foreign"}, {"credential_owner": "other"},
                                    {"push_allowed": False}, {"default_branch": "conduit/fix"}])
async def test_no_credential_fallback(change):
    h = Harness()
    h.access = h.access.model_copy(update=change)
    with pytest.raises(PermissionError):
        await h.submit()
    assert not h.effects


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["local", "discard"])
async def test_demo_local_only(action):
    h = Harness(demo=True)
    with pytest.raises(PermissionError):
        await h.submit()
    h.port.access.assert_not_awaited()
    await h.submit(action=action)
    assert h.effects == [action]
    assert all(not call.args[1] for call in h.port.access.await_args_list)


@pytest.mark.asyncio
async def test_concurrent_approvals_and_destination_change():
    h = Harness()
    a, b = await asyncio.gather(h.submit(), h.submit("approval"))
    assert a == b == {"push": "receipt-push", "pr": "receipt-pr"}
    assert h.effects == ["push", "pr"]
    h.port.reconstruct.assert_awaited_with(SCOPE, PATCH)
    with pytest.raises(Conflict):
        await h.submit(branch="conduit/other")
    with pytest.raises(Conflict):
        await h.submit(action="discard")


@pytest.mark.asyncio
async def test_pr_retry_never_repushes():
    h = Harness()
    h.port.ensure_effect.side_effect = ["branch-receipt", TimeoutError(), "pr-receipt"]
    with pytest.raises(TimeoutError):
        await h.submit()
    assert await h.submit() == {"push": "branch-receipt", "pr": "pr-receipt"}
    assert h.effects == ["push", "pr", "pr"]


@pytest.mark.asyncio
async def test_revocation_between_effects():
    h = Harness()

    async def push(*_):
        h.auth = h.auth.model_copy(update={"revoked": True})
        return "branch"

    h.port.ensure_effect.side_effect = push
    with pytest.raises(Denied):
        await h.submit()
    assert h.effects == ["push"]


@pytest.mark.asyncio
async def test_branch_only():
    h = Harness()
    await h.submit(action="branch")
    assert h.effects == ["push"]


@pytest.mark.asyncio
async def test_rebuild_from_pinned_git_index(tmp_path):
    """Exercise the adapter contract on local, synthetic Git objects only."""
    h = Harness()
    env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "TEMP", "TMP") if key in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args, data=None):
        return subprocess.check_output(["git", *args], cwd=tmp_path, env=env, input=data).decode().strip()

    git("init", "-q")

    def tree(contents):
        blob = git("hash-object", "-w", "--stdin", data=contents)
        return git("mktree", data=f"100644 blob {blob}\tfile\n".encode())

    trees = {"base": tree(b"before\n"), "edited": tree(b"after\n")}
    (tmp_path / "file").write_bytes(b"unreviewed worktree change")

    async def reconstruct(scope, patch):
        git("read-tree", trees[scope.base_sha])
        git("apply", "--cached", "-", data=patch)
        return "edited" if git("write-tree") == trees["edited"] else "mismatch"

    h.port.reconstruct.side_effect = reconstruct
    await h.submit(action="local")
    assert h.effects == ["local"]
    assert (tmp_path / "file").read_bytes() == b"unreviewed worktree change"
