"""Y09 local compatibility harness for production-shaped inputs and real-tool projections.

Adapts production-shaped inputs and sanitized recorded Semgrep JSON into
Y01-Y08 public interfaces without importing production modules, executing live
scanners, or modifying shared contracts.
"""
import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime

from . import adapter, rescan, semgrep_adapter
from .inventory import _unique_object
from .snapshot import Budget, Id, Model, Request, Scope, Snapshot

LEGACY_SEV = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}


class ProductionInput(Model):
    """Production-shaped input projection (does not import orchestr/)."""

    run_id: Id
    request_id: Id
    actor_id: Id = "local"
    repo_id: Id
    ref: Id = "refs/heads/main"
    base_sha: Id
    root: Path
    approved_paths: tuple[str, ...]
    allowed: bool = True
    deadline_at: AwareDatetime
    expires_at: AwareDatetime
    cancellation_requested: bool = False
    target_id: Id | None = None
    max_findings: int = 20
    ruleset_id: str = "rules-a"
    ruleset_revision: str = "rev-1"
    advisory_revision: str = "fixture-1"
    artifact_digest: str | None = None


class RealSemgrepProjection(Model):
    """Sanitized projection of real Semgrep JSON for Y03 validate_record."""

    recording: dict[str, object]
    tool_version: str | None = None
    skipped_files: tuple[str, ...] = ()
    skipped_rules: tuple[str, ...] = ()
    unknown_severities: tuple[str, ...] = ()
    had_errors: bool = False


class BlockerStatus(Model):
    scenario_id: Literal["C2", "C4"]
    status: Literal["blocked"] = "blocked"
    missing_prerequisites: tuple[str, ...]
    responsible_owners: tuple[str, ...]


class CompatibilityReport(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    inventory_envelope: adapter.InventoryEnvelope
    scan_envelope: adapter.ScanEnvelope
    legacy_scan_result: adapter.LegacyScanResultProjection
    rescan_result: rescan.RescanResult | None = None
    c2_blocker: BlockerStatus
    c4_blocker: BlockerStatus


def project_production_request(prod: ProductionInput) -> tuple[Request, Snapshot]:
    """Project production-shaped input into validated Y01 Request and Snapshot."""
    scope = Scope(
        run_id=prod.run_id,
        request_id=prod.request_id,
        actor_id=prod.actor_id,
        repo_id=prod.repo_id,
        base_sha=prod.base_sha,
    )
    req = Request(
        schema_version="1.0.0",
        scope=scope,
        deadline_at=prod.deadline_at,
        cancellation_requested=prod.cancellation_requested,
    )
    snap = Snapshot(
        scope=scope,
        root=prod.root,
        approved_paths=prod.approved_paths,
        allowed=prod.allowed,
        expires_at=prod.expires_at,
        budget=Budget(max_files=100, max_file_bytes=65536, max_total_bytes=1048576, max_depth=8),
    )
    return req, snap


def legacy_parse_semgrep_projection(raw: str) -> list[semgrep_adapter.Finding]:
    """Pure-Python projection matching orchestr/app/agents/scanner.py::parse_semgrep."""
    start = raw.find("{")
    end = raw.rfind("}")
    data = json.loads(raw[start:end + 1]) if (start != -1 and end != -1) else json.loads(raw)
    out: list[semgrep_adapter.Finding] = []
    for i, r in enumerate(data.get("results", [])):
        x = r.get("extra", {})
        sev = LEGACY_SEV.get(x.get("severity", ""), "info")
        out.append(
            semgrep_adapter.Finding(
                id=f"F{i + 1}",
                rule=r.get("check_id", "unknown"),
                severity=sev,
                file=r.get("path", ""),
                line=r.get("start", {}).get("line", 0),
            )
        )
    return out


def adapt_real_semgrep_output(
    raw_json: str | None,
    *,
    scope: Scope,
    available: bool = True,
    outcome: Literal["exited", "timeout", "cancelled", "unavailable", "failed"] = "exited",
    exit_code: int | None = 0,
    truncated: bool = False,
    ruleset_id: str = "rules-a",
    checked_rules: tuple[str, ...] = ("demo.one", "demo.two"),
    expected_version: str = "fixture-1",
    execution_diagnostics: list[object] | None = None,
) -> RealSemgrepProjection:
    """Adapt sanitized real Semgrep CLI JSON into a Y03 Recording without hiding gaps."""
    if not available or outcome in {"unavailable", "cancelled"}:
        return RealSemgrepProjection(
            recording={
                "scope": scope.model_dump(),
                "available": False if outcome == "unavailable" else available,
                "outcome": outcome,
                "exit_code": None,
                "truncated": False,
                "payload": None,
                "ruleset_id": None,
                "checked_rules": None,
                "version": None,
                "diagnostics": None,
            }
        )

    if raw_json is None:
        return RealSemgrepProjection(
            recording={
                "scope": scope.model_dump(),
                "available": available,
                "outcome": outcome,
                "exit_code": exit_code,
                "truncated": truncated,
                "payload": None,
                "ruleset_id": ruleset_id,
                "checked_rules": list(checked_rules),
                "version": expected_version,
                "diagnostics": list(execution_diagnostics or []),
            }
        )

    try:
        data = json.loads(raw_json, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        return RealSemgrepProjection(
            recording={
                "scope": scope.model_dump(),
                "available": available,
                "outcome": outcome,
                "exit_code": exit_code,
                "truncated": truncated,
                "payload": raw_json,
                "ruleset_id": ruleset_id,
                "checked_rules": list(checked_rules),
                "version": expected_version,
                "diagnostics": list(execution_diagnostics or []),
            }
        )

    if not isinstance(data, dict):
        return RealSemgrepProjection(
            recording={
                "scope": scope.model_dump(),
                "available": available,
                "outcome": outcome,
                "exit_code": exit_code,
                "truncated": truncated,
                "payload": raw_json,
                "ruleset_id": ruleset_id,
                "checked_rules": list(checked_rules),
                "version": expected_version,
                "diagnostics": list(execution_diagnostics or []),
            }
        )

    raw_version = data.get("version")
    tool_version = raw_version if isinstance(raw_version, str) else None
    raw_errors = data.get("errors")
    had_errors = isinstance(raw_errors, (list, tuple)) and len(raw_errors) > 0
    paths_obj = data.get("paths")
    scanned: list[str] = []
    skipped_files: list[str] = []
    if isinstance(paths_obj, dict):
        if isinstance(paths_obj.get("scanned"), (list, tuple)):
            scanned = [str(p) for p in paths_obj["scanned"]]
        if isinstance(paths_obj.get("skipped"), (list, tuple)):
            skipped_files = [str(p.get("path", p) if isinstance(p, dict) else p) for p in paths_obj["skipped"]]

    skipped_rules_raw = data.get("skipped_rules")
    skipped_rules = tuple(str(r) for r in skipped_rules_raw) if isinstance(skipped_rules_raw, (list, tuple)) else ()

    sanitized_results: list[dict] = []
    unknown_sevs: list[str] = []
    raw_results = data.get("results")
    if isinstance(raw_results, (list, tuple)):
        for r in raw_results:
            if not isinstance(r, dict):
                sanitized_results.append({})
                continue
            extra = r.get("extra") if isinstance(r.get("extra"), dict) else {}
            sev = extra.get("severity")
            if sev not in LEGACY_SEV:
                unknown_sevs.append(str(sev))
            start = r.get("start") if isinstance(r.get("start"), dict) else {}
            sanitized_results.append({
                "check_id": r.get("check_id"),
                "path": r.get("path"),
                "start": {"line": start.get("line")},
                "extra": {
                    "severity": sev,
                    "message": extra.get("message", ""),
                    "lines": extra.get("lines"),
                },
            })

    diags = list(execution_diagnostics or [])
    if skipped_files:
        diags.append("skipped_files_present")
    if skipped_rules:
        diags.append("skipped_rules_present")

    normalized_payload = json.dumps({
        "results": sanitized_results,
        "errors": list(raw_errors) if isinstance(raw_errors, (list, tuple)) else [],
        "paths": {"scanned": scanned},
    })

    return RealSemgrepProjection(
        recording={
            "scope": scope.model_dump(),
            "available": available,
            "outcome": outcome,
            "exit_code": exit_code,
            "truncated": truncated,
            "payload": normalized_payload,
            "ruleset_id": ruleset_id,
            "checked_rules": list(checked_rules),
            "version": tool_version or expected_version,
            "diagnostics": diags,
        },
        tool_version=tool_version,
        skipped_files=tuple(skipped_files),
        skipped_rules=skipped_rules,
        unknown_severities=tuple(unknown_sevs),
        had_errors=had_errors,
    )


def c2_blocker() -> BlockerStatus:
    return BlockerStatus(
        scenario_id="C2",
        missing_prerequisites=(
            "Soham infrastructure inspection adapter (read_only target-a observation)",
            "Runtime broker authorization and target-a disconnect simulation",
        ),
        responsible_owners=("Soham", "Pushkar"),
    )


def c4_blocker() -> BlockerStatus:
    return BlockerStatus(
        scenario_id="C4",
        missing_prerequisites=(
            "Pushkar event-bus sequence replay and gap reconciliation (seq 2, omit 3, late 4)",
            "Authoritative terminal cancellation state persistence",
        ),
        responsible_owners=("Pushkar",),
    )


def run_compatibility_pipeline(
    prod: ProductionInput,
    outputs: list[object],
    *,
    ports: adapter.RepositoryAnalysisPorts | None = None,
    baseline_snapshot: rescan.ScanSnapshot | None = None,
    rescan_policy: rescan.RescanPolicy | None = None,
    declarations: str = "{}",
    now: Callable[[], datetime] | None = None,
) -> CompatibilityReport:
    """Run the full Y01-Y07 compatibility projection without touching production code."""
    clock = now or (lambda: datetime.now(timezone.utc))
    ts = clock()
    use_ports = ports or adapter.RepositoryAnalysisPorts()
    req, snap = project_production_request(prod)

    inv_env = use_ports.invoke_inventory(
        req, snap, prod.ref, declarations, now=lambda: ts, target_id=prod.target_id,
    )
    assert inv_env.inventory is not None and inv_env.context_result is not None

    scan_env = use_ports.invoke_scan(
        req, inv_env.inventory, inv_env.context_result, outputs,
        max_findings=prod.max_findings, now=ts, artifact_digest=prod.artifact_digest,
        ruleset_id=prod.ruleset_id, advisory_revision=prod.advisory_revision,
    )
    legacy = adapter.to_legacy_scan_result(scan_env)

    rescan_out = None
    if rescan_policy is not None and scan_env.aggregate_result is not None:
        cand_snap = rescan.ScanSnapshot(
            repo_id=prod.repo_id,
            snapshot_id=prod.base_sha,
            ref=prod.ref,
            aggregate=scan_env.aggregate_result,
            ruleset_id=prod.ruleset_id,
            ruleset_revision=prod.ruleset_revision,
            advisory_revision=prod.advisory_revision,
            advisory_freshness="current",
            artifact_digest=prod.artifact_digest,
        )
        rescan_out = use_ports.invoke_rescan(baseline_snapshot, cand_snap, rescan_policy, now=ts)

    return CompatibilityReport(
        inventory_envelope=inv_env,
        scan_envelope=scan_env,
        legacy_scan_result=legacy,
        rescan_result=rescan_out,
        c2_blocker=c2_blocker(),
        c4_blocker=c4_blocker(),
    )
