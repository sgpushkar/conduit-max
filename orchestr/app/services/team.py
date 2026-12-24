"""Adapters at the existing Run boundary. No live host transport."""
import asyncio
import hashlib
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, TypedDict

from langgraph.graph import END
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, AwareDatetime

from coordination.delivery import ProposalContent, bundle_digest
from coordination.builder import compile_steps
from coordination.evidence import Scope
from inspection.analyzer import analyze_infrastructure
from inspection.collect import FixedClock, ReplayRunner, SampleRunner, collect
from inspection.host import Observation
from inspection.policy import Coverage, EvidenceRef, InspectionDomain, PortInt, RepoContext
from inspection.proposals import build_proposal_from_finding
from inspection.redactor import redact_text
from repository_analysis.adapter import run_inventory
from repository_analysis import snapshot

from app import config
from app.models.schemas import Run
from app.services.events import event_bus
from app.services.proc import run_cmd


class RunCancelled(Exception):
    """A persisted user request, distinct from cancellation of a graph task."""


class Recording(BaseModel):
    """Operator-provisioned, time-limited permission to use a scoped observation set."""
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    owner: str = Field(min_length=1)
    repo_url: str
    base_sha: str = Field(pattern=r"^[a-f0-9]{40}([a-f0-9]{24})?$")
    target_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    revision: int = Field(ge=1)
    mode: Literal["read_only"]
    expires: AwareDatetime
    domains: tuple[InspectionDomain, ...] = Field(min_length=1, max_length=6)
    observations: tuple[Observation, ...] = Field(max_length=64)
    coverage: tuple[Coverage, ...] = Field(max_length=32)
    expected_ports: tuple[PortInt, ...] = ()

    def pin(self):
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


def records(owner: str):
    if not config.TARGET_RECORDS or not owner or owner == "demo" or owner.startswith(("demo:", "analyst_")):
        return {}
    try:
        with Path(config.TARGET_RECORDS).open("rb") as stream:
            raw = stream.read(1048577)
        if len(raw) > 1048576:
            raise ValueError
        rows = TypeAdapter(list[Recording]).validate_json(raw)
        active = {}
        for row in rows:
            if row.owner != owner or row.expires <= datetime.now(timezone.utc):
                continue
            if row.target_id in active:
                raise ValueError
            active[row.target_id] = row
        return active
    except (OSError, ValueError):
        raise PermissionError("target records unavailable") from None


SAMPLE = "sample-server"  # made-up facts for the bundled fixture, so every agent can be shown


class ServerCheck:
    """One server_check.sh file. It fits any repository; a run ties it to its own repository and commit."""
    repo_url = None

    def __init__(self, target_id: str, check: ReplayRunner):
        self.target_id, self.check = target_id, check

    def pin(self):
        return self.check.digest

    def bind(self, run: Run) -> Recording:
        return Recording.model_validate_json(json.dumps(collect(
            owner=run.user_id, target_id=self.target_id, repo_url=run.repo_url, base_sha=run.base_sha,
            expected_ports=self.check.expected_ports, units=self.check.units, runner=self.check,
            config_path=self.check.config_path,
            clock=FixedClock(self.check.taken_at))))

    def deployment(self, run: Run) -> dict:
        """Is the scanned repository on this server? Only as true as the file the server's owner made."""
        if not self.check.deployed:
            return dict(status="unknown")
        repo, commit = self.check.deployed
        scanned = run.repo_url.rstrip("/").removesuffix(".git").lower()
        status = ("other_repo" if scanned != f"https://github.com/{repo}".lower()
                  else "same" if commit == run.base_sha else "other_version")
        return dict(status=status, repo=repo, commit=commit)


def server_checks(owner: str) -> dict[str, ServerCheck | str]:
    """Server name to its check, or to the reason it cannot be used."""
    if not owner or owner != config.OWNER_ID:
        return {}
    found, now = {}, datetime.now(timezone.utc)
    for path in sorted(config.SERVER_CHECKS.glob("*.txt"))[:50]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", path.stem) or path.stem == SAMPLE:
            continue
        try:
            found[path.stem] = ServerCheck(path.stem, ReplayRunner.load(path, now=now))
        except OSError:
            found[path.stem] = "the file cannot be read"
        except ValueError as error:
            found[path.stem] = str(error)
    return found


def servers(owner: str) -> dict[str, Recording | ServerCheck]:
    checks = {name: check for name, check in server_checks(owner).items() if isinstance(check, ServerCheck)}
    return {**checks, **records(owner)}


def is_sample(run: Run) -> bool:
    return run.demo and run.target_id == SAMPLE


def sample(run: Run) -> Recording:
    return Recording.model_validate_json(json.dumps(collect(
        owner=run.user_id, target_id=SAMPLE, repo_url=run.repo_url, base_sha=run.base_sha,
        expected_ports=(8000,), units=("app.service",), runner=SampleRunner())))


def selected(run: Run) -> Recording | ServerCheck:
    if is_sample(run):
        return sample(run)
    row = servers(run.user_id).get(run.target_id)
    if (not row or row.pin() != run.target_pin or row.repo_url not in (None, run.repo_url)
            or (isinstance(row, Recording) and row.base_sha != run.base_sha) or run.demo):
        raise PermissionError("target permission changed")
    return row


def clean(value: str):
    from coordination.evidence import mask_excerpt
    return redact_text(mask_excerpt(value[:65536]))[0][:300]


async def inventory(run, work):
    code, names = await run_cmd(["git", "ls-files", "-z"], cwd=work, timeout=15)
    if code != 0 or len(names) >= 5_000_000 or not names.endswith("\x00"):
        return None
    paths = tuple(names[:-1].split("\x00"))
    if len(paths) > 10000 or any("\ufffd" in path for path in paths):
        return None
    scope = snapshot.Scope(run_id=run.id, actor_id=run.user_id, repo_id=run.id,
                           request_id=run.id + "-inventory", base_sha=run.base_sha)
    end = datetime.now(timezone.utc) + timedelta(seconds=15)
    request = snapshot.Request(schema_version="1.0.0", scope=scope, deadline_at=end,
                               cancellation_requested=False)
    tree = snapshot.Snapshot(scope=scope, root=work.resolve(), approved_paths=paths,
                             allowed=True, expires_at=end, budget=snapshot.Budget(
                                 max_files=10000, max_file_bytes=1048576, max_total_bytes=33554432, max_depth=32))
    return await asyncio.to_thread(run_inventory, request, tree, run.ref or "HEAD")


def correlate(run, row, context):
    ids = set()
    for obs in row.observations:
        if obs.target_id != row.target_id or obs.domain not in row.domains or not obs.evidence_refs:
            raise PermissionError("unbound observation")
        for ref in obs.evidence_refs:
            if (ref.target_id != row.target_id or ref.source_agent != "inspector"
                    or ref.base_sha != run.base_sha or ref.id in ids
                    or ref.captured_at > datetime.now(timezone.utc)):
                raise PermissionError("unbound evidence")
            ids.add(ref.id)
    if any(c.domain not in row.domains for c in row.coverage):
        raise PermissionError("foreign coverage")
    context = context.model_copy(update={"declared_ports": tuple({*context.declared_ports, *row.expected_ports})})
    result = analyze_infrastructure(target_id=row.target_id, repo_context=context,
                                    observations=row.observations, coverage=row.coverage,
                                    allowed_domains=row.domains)
    # Store only minimal result fields. Never persist raw facts or follow-up arguments.
    owner = Scope(owner_id=run.user_id, run_id=run.id)
    findings = [dict(id=owner.opaque_id("infra", item.id), rule=clean(item.rule), title=clean(item.title),
                               impact=clean(item.impact), remediation_direction=clean(item.remediation_direction),
                               severity=item.severity, confidence=item.confidence, status=item.status,
                               evidence_refs=[dict(id=owner.opaque_id("evidence", r.id),
                                   source_agent="inspector", source_type="recorded",
                                   ref_id=owner.opaque_id("request", r.ref_id),
                                   captured_at=r.captured_at.isoformat(), excerpt_redacted="[WITHHELD]",
                                   limitations=[], target_id=row.target_id) for r in item.evidence_refs])
                          for item in result.findings]
    proposals = []
    for source, item in zip(result.findings, findings):
        if source.status != "confirmed":
            continue
        safe = source.model_copy(update={"id": item["id"], "evidence_refs": tuple(
            EvidenceRef.model_validate_json(json.dumps(ref)) for ref in item["evidence_refs"])})
        proposal = build_proposal_from_finding(
            safe, proposal_id=owner.opaque_id("advice", source.id), component=source.category,
            change_text=clean(source.remediation_direction), impact=clean(source.impact),
            risk="Manual review required. A change may interrupt service.",
            pre_checks=("Back up the current configuration and verify SSH and control channel access.",),
            rollback=("Restore the saved configuration via the independent management channel.",),
            manual_verification=("Confirm service health and administrator access, then repeat the authorized check.",))
        proposals.append(proposal.to_contract_dict())
    return dict(findings=findings, proposals=proposals,
                coverage=[dict(domain=c.domain, tool="recorded", status=c.status,
                               reason="Recorded coverage gap" if c.status != "completed" else None)
                          for c in result.coverage],
                limitations=(["Sample server: made-up data, not a real machine"] if is_sample(run) else []) +
                            ["Recorded observations only"] +
                            [f"Not recorded: {r.operation.id}. {clean(r.reason)}" for r in result.inspection_requests] +
                            (["Additional evidence required"] if result.needs_more_evidence or result.gaps else []))


# Reading a recorded server takes milliseconds. Each server agent waits this long so people can see its turn.
SERVER_AGENT_PAUSE = 1.0


class Workflow(TypedDict):
    stage: str
    attempt: int


async def _scan_binding(run, work):
    from app.services.sandbox import identity
    _, fingerprint = await identity(work)
    fields = [run.id, run.user_id, run.repo_url, run.base_sha, run.ref, run.target_pin,
              run.max_attempts, run.attempts, fingerprint, run.scan.model_dump(mode="json")]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


_BOUNDARIES = {
    "patch": ("patching", "review"),
    "review": ("reviewing", "test"),
    "test": ("testing", END),
}


async def _candidate_binding(run, work, node):
    from app.services.sandbox import identity, prepared_identity
    prepared = run.policy.get("local_commit")
    if prepared:
        _, fingerprint = await prepared_identity(work, prepared)
    else:
        _, fingerprint = await identity(work)
    # No source or model output is copied into graph state or the policy.
    payload = [node, fingerprint, run.policy.get("last_good_attempt"),
               run.policy.get("worker_deadline"), run.model_dump(mode="json", exclude={"policy"})]
    if prepared:
        payload.append(prepared)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


async def save_candidate(run, work, store, node):
    if not (run.demo and hasattr(store, "claim_stale") and (work / ".git").is_dir()):
        return
    run.policy["candidate_checkpoint"] = {
        "node": node, "binding": await _candidate_binding(run, work, node),
    }
    await store.save(run)


async def resume_boundary(run, work, pipeline):
    from app.services.orchestrator import DEMO_URL
    from app.services.patches import candidate_paths
    prepared = run.policy.get("local_commit")
    if (not run.demo or run.repo_url != DEMO_URL or run.target_id
            or not run.scan or run.scan.status != "ok" or run.policy.get("delivery_intent")
            or run.local_path != str(work.resolve()) or work.absolute() != work.resolve()
            or not run.base_sha or await pipeline.head_sha(work) not in (run.base_sha, prepared)):
        raise ValueError("Recovery identity changed")
    checkpoint = run.policy.get("candidate_checkpoint")
    if checkpoint:
        node = checkpoint["node"]
        state, stage = _BOUNDARIES[node]
        if (run.state.value != state or (prepared and node != "test")
                or not 1 <= run.attempts <= run.max_attempts
                or not run.patch or run.patch.status != "ok" or not run.artifact_digest
                or digest(run) != run.artifact_digest
                or checkpoint["binding"] != await _candidate_binding(run, work, node)
                or (not prepared and not await candidate_paths(work, run.patch.diff))):
            raise ValueError("Invalid candidate checkpoint")
        code, output = await run_cmd(["git", "ls-files", "--others", "-z"], cwd=work)
        if code or output:
            raise ValueError("Unexpected recovery files")
        return node, stage
    if (prepared or run.state.value != "scanning" or run.attempts
            or run.policy.get("scan_checkpoint") != await _scan_binding(run, work)):
        raise ValueError("Cannot validate scan checkpoint")
    code, output = await run_cmd(["git", "status", "--porcelain", "--ignored"], cwd=work)
    if code or output:
        raise ValueError("Recovery workspace changed")
    return "scan", "patch" if run.scan.findings else END


def say(run, who, text):
    """One line for `docker logs`. File names and errors come from the repository: no secrets or control characters."""
    line = "".join(c if " " <= c <= "~" else "?" for c in clean(text))
    print(f"[run {run.id[:8]}] {who:<15} {line}", flush=True)


AGENTS = dict(clone="Workspace", inventory="Repo Analyzer", scan="Scanner", inspect="Infra Analyzer",
              patch="Coder", review="Reviewer", test="Tester")


def _starting(run, name):
    return dict(clone=f"copying {run.repo_url}", inventory="reading the project's languages and files",
                scan="searching the code for problems",
                inspect=f"checking what the Inspector read from server {run.target_id}",
                patch=f"writing a fix, attempt {run.attempts + 1} of {run.max_attempts}",
                review="checking the fix independently",
                test="applying the fix, running tests without internet, then scanning again")[name]


def _finished(run, name):
    if name == "clone":
        return f"copied commit {run.base_sha[:7]}"
    if name == "inventory":
        return f"{run.inventory.get('status')}: {', '.join(run.inventory.get('languages') or []) or 'no languages listed'}"
    if name == "scan":
        levels = Counter(f.severity for f in run.scan.findings)
        return (f"{len(run.scan.findings)} problem(s) found" + "".join(f", {n} {level}" for level, n in levels.items())
                if run.scan.status == "ok" else f"scan {run.scan.status}")
    if name == "inspect":
        return f"{len(run.infrastructure['findings'])} server problem(s) found"
    if name == "patch":
        return (f"changed {len(run.files)} file(s): {', '.join(run.files[:6])}" if run.patch.status == "ok"
                else f"no usable fix ({run.patch.status})")
    if name == "review":
        return f"verdict: {run.review.verdict}" if run.review.status == "ok" else f"review {run.review.status}"
    return (", ".join(f"{c.name} {c.status}" for c in run.tests.checks)
            + f"; {len(run.tests.remaining_findings)} problem(s) left")


async def execute(run: Run, work, pipeline, store, *, clone, patch, review, test, resume=False):
    """Keep credentials, raw observations and mutable workspaces out of graph channels."""
    context = None

    async def guard():
        if await store.is_cancelled(run.id):
            raise RunCancelled()
        if run.target_id and not is_sample(run):
            selected(run)

    async def analyze():
        nonlocal context
        try:
            env = await inventory(run, work)
            if env:
                if env.repo_context:
                    context = RepoContext.model_validate(env.repo_context.model_dump())
                    run.inventory = {"status": env.status, "languages": list(context.languages),
                                     "manifest_count": len(context.manifests), "test_roots": len(context.test_roots)}
                else:
                    run.inventory = {"status": env.status}
        except (OSError, ValueError):
            context = None
        if run.inventory.get("status") == "pending":
            run.inventory = {"status": "unavailable"}
        # Publish now: the scan is slow and the board would otherwise finish both agents at once.
        await store.save(run)
        event_bus.publish(run)
        return "scan"

    async def scan():
        run.scan = await pipeline.scan(work)
        if run.scan.status != "ok":
            return END
        if run.target_id:
            return "inspect"
        if run.demo and hasattr(store, "claim_stale") and (work / ".git").is_dir():
            run.policy["scan_checkpoint"] = await _scan_binding(run, work)
            await store.save(run)
        return "patch" if run.scan.findings else END

    async def show():
        await store.save(run)
        event_bus.publish(run)
        await asyncio.sleep(SERVER_AGENT_PAUSE)
        await guard()

    async def inspect():
        if context is None:
            raise ValueError("repository context unavailable")
        row = selected(run)
        await show()  # the scan is done and the Inspector has started
        result = correlate(run, row.bind(run) if isinstance(row, ServerCheck) else row, context)
        if isinstance(row, ServerCheck):
            result["deployment"] = row.deployment(run)
        run.infrastructure = {"coverage": result["coverage"]}  # no findings yet: the Infra Analyzer is working
        await show()
        run.infrastructure = result
        return "patch" if run.scan.findings else END

    def guarded(name, action):
        async def invoke(state: Workflow):
            if state["stage"] != name or state["attempt"] != run.attempts:
                raise ValueError("stale graph transition")
            if name == "clone":
                if await store.is_cancelled(run.id):
                    raise RunCancelled()
            else:
                await guard()
            if name == "patch" and run.attempts >= run.max_attempts:
                raise ValueError("attempt limit")
            began = time.monotonic()
            say(run, AGENTS[name], _starting(run, name))
            stage = await action()
            say(run, AGENTS[name], f"done in {time.monotonic() - began:.0f}s, {_finished(run, name)}")
            await guard()
            return {"stage": stage or END, "attempt": run.attempts}
        return invoke

    actions = dict(clone=clone, inventory=analyze, scan=scan, inspect=inspect,
                   patch=patch, review=review, test=test)
    saver = getattr(store, "checkpointer", None)
    graph = compile_steps(Workflow, {k: guarded(k, fn) for k, fn in actions.items()},
                          lambda s: s["stage"], saver=saver)
    deadline = run.policy.get("worker_deadline")
    remaining = min(3500, deadline - datetime.now(timezone.utc).timestamp()) if deadline else 3500

    async def invoke_graph():
        initial = {"stage": "clone", "attempt": run.attempts if resume else 0}
        if saver is None:
            return await graph.ainvoke(initial)
        scope = Scope(run_id=run.id, owner_id=run.user_id)
        thread = scope.opaque_id("orchestr-v1", run.target_pin or "repository")
        options = {"configurable": {"thread_id": thread}}
        saved = await graph.aget_state(options)
        if not resume:
            if saved.values:
                raise PermissionError("Graph already initialized")
            return await graph.ainvoke(initial, options, durability="sync")
        await guard()
        node, stage = await resume_boundary(run, work, pipeline)
        # The run row may commit just before the graph writes its next stage.
        # The patch node increments the attempt before invoking the model.
        before = run.attempts - int(node == "patch")
        expected = {"stage": stage, "attempt": run.attempts}
        if saved.next == (node,) and saved.values == {"stage": node, "attempt": before}:
            await graph.aupdate_state(options, expected, as_node=node)
            saved = await graph.aget_state(options)
        if (saved.values != expected
                or saved.next != (() if stage == END else (stage,))):
            raise PermissionError("Graph checkpoint does not match the saved run")
        if saved.next:
            await graph.ainvoke(None, options, durability="sync")

    await asyncio.wait_for(invoke_graph(), timeout=remaining)


def digest(run):
    if not run.patch or not run.patch.diff.strip():
        return None
    proposals = tuple(ProposalContent.model_validate_json(json.dumps({
        k: v for k, v in p.items() if k not in {"status", "artifact_digest"}
    })) for p in (run.infrastructure or {}).get("proposals", []))
    bundle = bundle_digest(run.patch.diff.encode(), proposals)
    if "repository_id" not in run.policy:
        return bundle  # local artifacts and historical reports
    scope = ["github-v1", run.id, run.user_id, run.repo_url, run.policy["repository_id"],
             run.ref, run.base_sha, run.commit_sha, run.attempts, run.target_pin, bundle]
    return hashlib.sha256(json.dumps(scope, separators=(",", ":")).encode()).hexdigest()
