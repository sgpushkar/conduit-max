"""Adapters at the existing Run boundary. No live host transport."""
import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, TypedDict

from langgraph.graph import StateGraph, START, END
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, AwareDatetime

from coordination.delivery import ProposalContent, bundle_digest
from coordination.evidence import Scope
from inspection.analyzer import analyze_infrastructure
from inspection.host import Observation
from inspection.policy import Coverage, EvidenceRef, InspectionDomain, RepoContext
from inspection.proposals import build_proposal_from_finding
from inspection.redactor import redact_text
from repository_analysis.adapter import run_inventory
from repository_analysis import snapshot

from app import config
from app.models.schemas import Run
from app.services.proc import run_cmd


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

    def pin(self):
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


def records(owner: str):
    if not config.TARGET_RECORDS or not owner or owner == "demo" or owner.startswith("analyst_"):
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


def selected(run: Run) -> Recording:
    row = records(run.user_id).get(run.target_id)
    if (not row or row.pin() != run.target_pin or row.repo_url != run.repo_url
            or row.base_sha != run.base_sha or run.demo):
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
    result = analyze_infrastructure(target_id=row.target_id, repo_context=context,
                                    observations=row.observations, coverage=row.coverage,
                                    allowed_domains=row.domains)
    # Store only minimal result fields. Never persist raw facts or follow-up arguments.
    owner = Scope(owner_id=run.user_id, run_id=run.id)
    findings = [dict(id=owner.opaque_id("infra", item.id), rule=clean(item.rule),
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
                limitations=["Recorded observations only"] +
                            (["Additional evidence required"] if result.needs_more_evidence or result.gaps else []))


class Intake(TypedDict):
    stage: str


async def intake(run: Run, work, pipeline, store):
    """Keep credentials, raw observations and mutable workspaces out of graph channels."""
    context = None

    async def guard():
        if await store.is_cancelled(run.id):
            raise asyncio.CancelledError
        if run.target_id:
            selected(run)

    async def analyze(_):
        nonlocal context
        await guard()
        try:
            env = await inventory(run, work)
            if env and env.repo_context:
                context = RepoContext.model_validate(env.repo_context.model_dump())
                run.inventory = {"status": env.status, "languages": list(context.languages),
                                 "manifest_count": len(context.manifests), "test_roots": len(context.test_roots)}
        except (OSError, ValueError):
            context = None
        return {"stage": "scan"}

    async def scan(_):
        await guard()
        run.scan = await pipeline.scan(work)
        await guard()
        return {"stage": "inspect" if run.target_id and run.scan.status == "ok" else "done"}

    async def inspect(_):
        await guard()
        if context is None:
            raise ValueError("repository context unavailable")
        result = correlate(run, selected(run), context)
        await guard()
        run.infrastructure = result
        return {"stage": "done"}

    graph = StateGraph(Intake)
    graph.add_node("inventory", analyze)
    graph.add_node("scan", scan)
    graph.add_node("inspect", inspect)
    graph.add_edge(START, "inventory")
    graph.add_edge("inventory", "scan")
    graph.add_conditional_edges("scan", lambda s: s["stage"], {"inspect": "inspect", "done": END})
    graph.add_edge("inspect", END)
    await asyncio.wait_for(graph.compile().ainvoke({"stage": "inventory"}, {"recursion_limit": 5}),
                           config.STEP_TIMEOUT + 35)


def digest(run):
    if not run.patch or not run.patch.diff.strip():
        return None
    proposals = tuple(ProposalContent.model_validate_json(json.dumps({
        k: v for k, v in p.items() if k not in {"status", "artifact_digest"}
    })) for p in (run.infrastructure or {}).get("proposals", []))
    return bundle_digest(run.patch.diff.encode(), proposals)
