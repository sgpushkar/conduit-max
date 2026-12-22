"""Local ReportBundle projection. No execution, delivery or approval methods."""
import json
from datetime import datetime, timezone
from hashlib import sha256

from pydantic import Field

from .claims import Event
from .contracts import Id, Record
from .delivery import Proof, bundle_digest
from .evidence import Scope
from .projections import project, project_candidate
from .proposal_gate import HostAdvice, accepted, validate_advice
from .repository_port import Baseline, RepositoryPort
from .review_gate import Gate
from .state import Frame
from .target_port import Reply
from .verdict import evaluate


class Records(Record):
    scope: Scope
    frame: Frame
    baseline: Baseline
    history: tuple[Event, ...]
    replies: tuple[Reply, ...] = ()
    host_findings: dict[Id, tuple[Id, ...]] = Field(default_factory=dict)
    advice: tuple[HostAdvice, ...] = ()
    gates: tuple[Gate, ...] = ()
    proofs: tuple[Proof, ...] = ()


def _assemble(data: Records, patch: bytes):
    f, scope, base = data.frame, data.scope, data.baseline
    if sha256(base.model_dump_json().encode()).hexdigest() != f.baseline_pin:
        raise ValueError("baseline changed")
    sast = base.sast(f)
    refs = accepted(scope, f, data.replies)
    host = data.host_findings
    if set(host).intersection(base.finding_ids):
        raise ValueError("ambiguous finding")
    proposals = validate_advice(data.advice, host, refs)
    digest = bundle_digest(patch, proposals)
    if (bool(patch) != bool(f.digest) or (patch and (not base.finding_ids or digest != f.digest))
            or (not patch and (data.proofs or data.gates))):
        raise ValueError("artifact mismatch")
    if any(e.run_id != scope.run_id or e.seq != n for n, e in enumerate(data.history, 1)):
        raise ValueError("history gap")
    gates = {g.plan.finding_id: g for g in data.gates}
    proofs = {p.plan.finding_id: p for p in data.proofs}
    if (len(gates) != len(data.gates) or len(proofs) != len(data.proofs)
            or not (gates.keys() | proofs.keys()) <= set(base.finding_ids)):
        raise ValueError("ambiguous proof")
    pinned = (set(gates) == set(base.finding_ids) and RepositoryPort.pin(gates, sast) == f.review_pin
              and len({g.plan.candidate_tree for g in data.gates}) == 1)
    def key(item):
        return scope.opaque_id("finding", item)

    outcomes, checks, reviews, evidence = {}, {}, {}, {}
    sources = dict(refs)
    for finding in base.finding_ids:
        k = key(finding)
        outcomes[k] = "unresolved"
        gate, proof = gates.get(finding), proofs.get(finding)
        if gate:
            reviews[k] = gate.model.verdict
        if not proof:
            continue
        if (proof.plan.run_id != scope.run_id or proof.candidate.finding_id != finding
                or proof.candidate.artifact_digest != digest or proof.attempt != f.attempt):
            raise ValueError("foreign proof")
        for check in proof.candidate.checks:
            for ref in check.evidence_refs:
                if sources.setdefault(ref.id, ref) != ref:
                    raise ValueError("conflicting evidence")
        snapshot = project_candidate(scope, proof.candidate, len(data.history))
        checks[k] = project(snapshot, "sse")["checks"]
        for ref in snapshot.evidence:
            if evidence.setdefault(ref.id, ref) != ref:
                raise ValueError("conflicting evidence")
        if (pinned and gate and gate.permits(f, scope.run_id, sast) and gate.matches(proof, sast)
                and proof.results.patch_bytes == len(patch)
                and evaluate(proof.plan, proof.candidate, proof.results).outcome == "verified"):
            outcomes[k] = "fixed_verified"
    advice = []
    for p in proposals:
        row = p.model_dump(mode="json", exclude={"id", "finding_ids", "evidence_refs"})
        row.update(id=scope.opaque_id("proposal", p.id), finding_ids=[key(i) for i in p.finding_ids],
                   evidence_refs=[scope.opaque_id("evidence", r.id) for r in p.evidence_refs],
                   status="proposed", artifact_digest=digest)
        advice.append(row)
    proposed = {i for p in proposals for i in p.finding_ids}
    outcomes.update({key(i): "proposed" if i in proposed else "unresolved" for i in host})
    count = sum(status == "fixed_verified" for status in outcomes.values())
    gaps = [c.status for c in base.coverage if c.status != "completed"]
    limitations = [f.gap or "observation_only"] if f.target_pin else []
    if not data.history:
        limitations.append("history_unavailable")
    return {
        "schema_version": f.version, "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": scope.opaque_id("report", scope.run_id),
        "application_security": {
            "findings": [key(i) for i in base.finding_ids],
            "coverage": [{"domain": c.domain if c.domain == "sast" else "other", "status": c.status,
                          "tool": scope.opaque_id("tool", c.tool), "expected_count": c.expected_count,
                          "inspected_count": c.inspected_count,
                          "reason": "details_withheld" if c.reason else None}
                         for c in base.coverage],
            "evidence_refs": [e.model_dump(mode="json") for e in evidence.values()], "limitations": gaps},
        "infrastructure_security": {
            "findings": [{"id": key(i), "evidence_refs": [scope.opaque_id("evidence", r) for r in ids]}
                         for i, ids in host.items()],
            "coverage": [{"domain": "os_services", "tool": "inspector",
                          "status": "incomplete", "reason": limitations[0]}]
                        if f.target_pin else [],
            "evidence_refs": [scope.opaque_id("evidence", i) for i in refs], "limitations": limitations},
        "remediation": {"attempt": f.attempt, "base_sha": f.base,
                        "artifact_digest": digest if proposals or patch else None,
                        "proposals": advice, "reviews": reviews, "checks": checks, "outcomes": outcomes},
        "execution_history": [e.model_dump(mode="json", exclude={"run_id"}) for e in data.history],
        "executive_summary": {"verified": count, "findings": len(outcomes), "risk": "unassessed",
                              "gaps": len(gaps + limitations),
                              "verification": "none" if not count else
                              "partial" if count < len(outcomes) else "verified"}}


async def export(scope: Scope, load, authorize, *, markdown=False):
    """Trusted loader returns records and exact protected bytes for this owner only."""
    if await authorize(scope) is not True:
        raise PermissionError("report denied")
    records, patch = await load(scope)
    if records.scope != scope or await authorize(scope) is not True:
        raise PermissionError("report denied")
    body = json.dumps(_assemble(records, patch), ensure_ascii=True, indent=2, allow_nan=False)
    if markdown:
        # An indented code block prevents interpretation of arbitrary report strings.
        return "# CONDUIT\n\n" + "\n".join("    " + line for line in body.splitlines())
    return body
