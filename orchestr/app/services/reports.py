"""Map stored runs to the console contract without exporting workspace data."""
from datetime import datetime, timezone
from collections import Counter
import re

from coordination.evidence import Scope
from coordination.projections import Snapshot, read_history
from app.models.schemas import Run
from app.services.team import clean, digest


def bundle(run: Run):
    owner = Scope(owner_id=run.user_id, run_id=run.id)
    snapshot, = read_history([(owner, run.model_dump(mode="json"))], Run.model_validate)
    if not isinstance(snapshot, Snapshot):
        raise ValueError("unreadable history")
    base = run.base_sha if re.fullmatch("[a-f0-9]{40}([a-f0-9]{24})?", run.base_sha) else ""
    findings = []
    for view, raw in zip(snapshot.findings, run.scan.findings if run.scan else ()):
        findings.append(dict(id=view.id, layer="code", rule=clean(raw.rule), category="scanner",
                             title=clean(raw.rule), description="Scanner observation", severity=view.severity,
                             confidence="low", status="observed", source_agent="scanner",
                             affected_resource=dict(kind="file", locator=clean(raw.file), line=view.line),
                             evidence_refs=[], impact="Unassessed", remediation_direction="Review evidence"))
    coverage = []
    status = run.inventory.get("status")
    coverage.append(dict(domain="repository", tool="inventory",
                         status="completed" if status == "completed" else "incomplete",
                         reason=None if status == "completed" else "Inventory incomplete or unavailable"))
    coverage.append(dict(domain="sast", tool="semgrep",
                         status="incomplete" if run.scan and run.scan.status == "ok" else "unavailable",
                         reason="Per-file coverage is unavailable"))
    infra = run.infrastructure or {}
    host = [dict(**item, layer="infrastructure", category="infrastructure", title=title,
                 source_agent="infra_analyzer", description="Recorded observation",
                 affected_resource=dict(kind="target", locator=run.target_id))
            for item, title in (({"impact": "See evidence", "remediation_direction": "Manual review only",  # older runs
                                  **{k: v for k, v in f.items() if k != "title"}}, f.get("title", f["rule"]))
                                for f in infra.get("findings", []))]
    host_refs = {r["id"]: r for finding in host for r in finding["evidence_refs"]}
    ids = [f["id"] for f in findings]
    artifact = digest(run)
    checks = [dict(id=c.id, status=c.status, required=True, applicable=True, evidence_refs=[],
                   reason=c.reason or "Legacy check", finding_ids=[], proposal_ids=[],
                   artifact_digest=artifact or "") for c in snapshot.checks]
    reviews = []
    if run.review and run.review.verdict and run.review.status == "ok" and artifact:
        reviews.append(dict(artifact_digest=artifact, finding_ids=ids, verdict=run.review.verdict,
                            issues=[], summary_redacted="Recorded review"))
    combined = findings + host
    outcomes = [dict(finding_id=item["id"], status="unresolved", evidence_refs=item["evidence_refs"],
                     reason="No bound per-finding verification") for item in combined]
    severity = Counter(f["severity"] for f in combined)
    statuses = Counter(f["status"] for f in combined)
    ordered = ("critical", "high", "medium", "low", "info")
    history = []
    for seq, event in enumerate(run.history, 1):
        state = "scanning_app" if event.state.value == "scanning" else event.state.value
        history.append(dict(seq=seq, run_id=run.id, schema_version="1.0.0", at=event.at.isoformat(),
                            state=state, type="transition", evidence_refs=[], summary_redacted=state))
    return dict(schema_version="1.0.0", run_id=run.id, generated_at=datetime.now(timezone.utc).isoformat(),
                scope=dict(repo_id=owner.opaque_id("repo", run.repo_url), base_sha=base,
                           mode="code_and_infra" if run.target_id else "code_only",
                           **({"target_id": run.target_id} if run.target_id else {})),
                application_security=dict(findings=findings, coverage=coverage, evidence_refs=[],
                                          limitations=["Legacy evidence withheld"]),
                infrastructure_security=dict(findings=host, evidence_refs=list(host_refs.values()),
                    coverage=infra.get("coverage", []), limitations=infra.get("limitations", [])),
                remediation=dict(proposals=infra.get("proposals", []), reviews=reviews, checks=checks, outcomes=outcomes),
                execution_history=history,
                executive_summary=dict(overall_risk=next((k for k in ordered if severity[k]), "unknown"),
                    counts_by_severity={k: severity[k] for k in ordered},
                    counts_by_status={k: statuses[k] for k in ("observed", "suspected", "confirmed",
                                                             "unresolved", "fixed_verified")},
                    coverage_gaps=[c["domain"] for c in coverage + infra.get("coverage", [])
                                   if c["status"] != "completed"],
                    missing_evidence_warnings=["Legacy checks cannot verify individual findings"] if ids else []))
