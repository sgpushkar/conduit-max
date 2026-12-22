"""S03 · Host and service read-only inventory collectors.

Routes approved OS/service operations (``os_info``, ``services_list``, ``service_metadata``)
through S02's ``BoundedExecutor`` and returns Contract 1.0.0 ``Observation``,
``EvidenceRef``, and ``Coverage`` records with allowlist-only facts and explicit gaps.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict

from inspection.executor import (
    BoundedExecutor,
    ExecutionResult,
    ExecutionStatus,
)
from inspection.policy import (
    OPERATION_REGISTRY,
    ActorContext,
    AgentError,
    AgentInput,
    Clock,
    Coverage,
    EvidenceRef,
    InspectionDomain,
    NonEmptyStr,
    RequestBindingLedger,
    TargetRecord,
)
from inspection.redactor import redact_error_message, redact_text, redact_value

_MAX_EXCERPT_LEN = 240
_MAX_SERVICES = 100
_UNIT_LINE_RE = re.compile(
    r"^(?P<unit>[A-Za-z0-9_.@-]+\.service)\s+(?P<load>\S+)\s+(?P<active>\S+)\s+(?P<sub>\S+)(?:\s+(?P<desc>.*))?$"
)


class Observation(BaseModel):
    """Contract 1.0.0 Observation with allowlisted facts only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: NonEmptyStr
    target_id: NonEmptyStr
    domain: InspectionDomain
    summary: NonEmptyStr
    facts: dict[str, Any]
    evidence_refs: tuple[EvidenceRef, ...]
    limitations: tuple[NonEmptyStr, ...] = ()


class CollectionResult(BaseModel):
    """Outcome of one bounded read-only collection step (no capabilities on wire)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    operation_id: NonEmptyStr
    domain: InspectionDomain
    observations: tuple[Observation, ...] = ()
    evidence_refs: tuple[EvidenceRef, ...] = ()
    coverage: Coverage
    errors: tuple[AgentError, ...] = ()

    def to_contract_dict(self) -> dict[str, Any]:
        """Serialize omitting optional absent fields per Contract 1.0.0."""
        return self.model_dump(mode="json", exclude_none=True)


def _exec_status_to_coverage(
    status: ExecutionStatus,
) -> Literal["incomplete", "unavailable", "failed", "skipped"]:
    if status == "unavailable":
        return "unavailable"
    if status in ("timeout", "output_limit_exceeded", "cancelled"):
        return "incomplete"
    if status == "denied":
        return "skipped"
    return "failed"


def _make_evidence_ref(
    *,
    agent_input: AgentInput,
    target_id: str,
    ref_id: str,
    captured_at: datetime,
    excerpt: str,
    limitations: tuple[str, ...] = (),
) -> EvidenceRef:
    scrubbed, _ = redact_text(excerpt)
    excerpt_clean = scrubbed.replace("\r", " ").replace("\n", " ").strip()[:_MAX_EXCERPT_LEN]
    return EvidenceRef(
        id=f"ev-{agent_input.request_id}-{ref_id}",
        source_agent=agent_input.agent_id,
        source_type="command_output",
        ref_id=ref_id,
        captured_at=captured_at,
        excerpt_redacted=excerpt_clean,
        limitations=limitations,
        target_id=target_id,
        base_sha=agent_input.repo_context.base_sha,
    )


def _effective_fields(operation_id: str, target: Optional[TargetRecord]) -> frozenset[str]:
    spec = OPERATION_REGISTRY.get(operation_id)
    if spec is None or target is None:
        return frozenset()
    return spec.allowed_fields & target.allowed_fields.get(spec.domain, frozenset())


def _filter_and_scrub_facts(
    raw_facts: Mapping[str, Any],
    allowed: frozenset[str],
) -> dict[str, Any]:
    kept = {key: val for key, val in raw_facts.items() if key in allowed}
    scrubbed, _ = redact_value(kept)
    return scrubbed


def _failure_collection(
    *,
    exec_result: ExecutionResult,
    domain: InspectionDomain,
    tool: str,
    override_status: Optional[Literal["incomplete", "unavailable", "failed", "skipped"]] = None,
    override_reason: Optional[str] = None,
) -> CollectionResult:
    cov_status = override_status or _exec_status_to_coverage(exec_result.status)
    reason_raw = override_reason or (
        exec_result.error.message_redacted if exec_result.error else f"Collection status: {exec_result.status}"
    )
    reason = redact_error_message(reason_raw, fallback="Read-only collection did not complete.")
    errors = (exec_result.error,) if exec_result.error is not None else ()
    return CollectionResult(
        operation_id=exec_result.operation_id,
        domain=domain,
        observations=(),
        evidence_refs=(),
        coverage=Coverage(domain=domain, tool=tool, status=cov_status, reason=reason),
        errors=errors,
    )


def _execute_checked(
    executor: BoundedExecutor,
    agent_input: AgentInput,
    target: Optional[TargetRecord],
    actor: ActorContext,
    clock: Clock,
    *,
    expected_op_id: str,
    ledger: Optional[RequestBindingLedger],
    ambient_env: Optional[Mapping[str, str]],
    cancellation_check: Optional[Callable[[], bool]],
) -> ExecutionResult:
    if agent_input.operation.id != expected_op_id:
        return ExecutionResult(
            status="denied",
            request_id=agent_input.request_id,
            run_id=agent_input.run_id,
            target_id=agent_input.target_id,
            operation_id=agent_input.operation.id,
            error=AgentError(
                code="operation_collector_mismatch",
                message_redacted=f"Collector expects operation '{expected_op_id}'.",
                retryable=False,
                agent_id=agent_input.agent_id,
                request_id=agent_input.request_id,
            ),
        )
    return executor.execute(
        agent_input,
        target,
        actor,
        clock,
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )


def _parse_os_info(text: str) -> tuple[dict[str, Any], list[str], bool]:
    """Parse ``uname -s -r -m`` output (or optional JSON object containing OS fields)."""
    stripped = text.strip()
    if not stripped:
        return {}, ["empty_os_output"], False

    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            return {}, ["malformed_os_json"], False
        if not isinstance(obj, dict):
            return {}, ["malformed_os_json"], False
        facts: dict[str, Any] = {}
        for key in ("os_id", "version_id", "kernel_release", "architecture"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                facts[key] = val.strip()
        if not facts:
            return {}, ["no_recognized_os_fields"], False
        limitations = [] if "version_id" in facts else ["os_release_version_unavailable"]
        return facts, limitations, True

    parts = stripped.split()
    if len(parts) < 3:
        return {}, ["malformed_uname_output"], False
    return (
        {"os_id": parts[0].lower(), "kernel_release": parts[1], "architecture": parts[2]},
        ["os_release_version_unavailable"],
        True,
    )


def collect_os_info(
    executor: BoundedExecutor,
    agent_input: AgentInput,
    target: Optional[TargetRecord],
    actor: ActorContext,
    clock: Clock,
    *,
    ledger: Optional[RequestBindingLedger] = None,
    ambient_env: Optional[Mapping[str, str]] = None,
    cancellation_check: Optional[Callable[[], bool]] = None,
) -> CollectionResult:
    """Collect minimized OS metadata for ``os_info``."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="os_info",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(exec_result=exec_result, domain="os_services", tool="uname")

    raw_text = exec_result.output_redacted or ""
    parsed, limitations, ok = _parse_os_info(raw_text)
    if not ok:
        return CollectionResult(
            operation_id="os_info",
            domain="os_services",
            coverage=Coverage(
                domain="os_services",
                tool="uname",
                status="incomplete",
                reason="Unable to parse OS metadata output.",
            ),
        )

    assert target is not None
    allowed = _effective_fields("os_info", target)
    facts = _filter_and_scrub_facts(parsed, allowed)
    if exec_result.redaction_count > 0:
        limitations.append("target_side_redaction_applied")
    lim_tuple = tuple(dict.fromkeys(limitations))
    ev = _make_evidence_ref(
        agent_input=agent_input,
        target_id=target.target_id,
        ref_id="os_info",
        captured_at=clock.now(),
        excerpt=raw_text,
        limitations=lim_tuple,
    )
    obs = Observation(
        id=f"obs-{agent_input.request_id}-os_info",
        target_id=target.target_id,
        domain="os_services",
        summary=f"Host OS metadata captured ({facts.get('os_id', 'unknown')}).",
        facts=facts,
        evidence_refs=(ev,),
        limitations=lim_tuple,
    )
    return CollectionResult(
        operation_id="os_info",
        domain="os_services",
        observations=(obs,),
        evidence_refs=(ev,),
        coverage=Coverage(domain="os_services", tool="uname", status="completed", inspected_count=1),
    )


def collect_services_list(
    executor: BoundedExecutor,
    agent_input: AgentInput,
    target: Optional[TargetRecord],
    actor: ActorContext,
    clock: Clock,
    *,
    ledger: Optional[RequestBindingLedger] = None,
    ambient_env: Optional[Mapping[str, str]] = None,
    cancellation_check: Optional[Callable[[], bool]] = None,
) -> CollectionResult:
    """Collect read-only systemd service list records for ``services_list``."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="services_list",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(exec_result=exec_result, domain="os_services", tool="systemctl")

    assert target is not None
    allowed = _effective_fields("services_list", target)
    requested_state = agent_input.operation.args.get("state")
    raw_text = exec_result.output_redacted or ""
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    observations: list[Observation] = []
    evidence_refs: list[EvidenceRef] = []
    truncated = False

    for idx, line in enumerate(lines):
        match = _UNIT_LINE_RE.match(line)
        if not match:
            continue
        active_state = match.group("active")
        if requested_state is not None and active_state != requested_state:
            continue
        if len(observations) >= _MAX_SERVICES:
            truncated = True
            break
        raw_item = {
            "unit": match.group("unit"),
            "active_state": active_state,
            "sub_state": match.group("sub"),
            "description": (match.group("desc") or "").strip(),
        }
        facts = _filter_and_scrub_facts(raw_item, allowed)
        lims: list[str] = []
        if exec_result.redaction_count > 0:
            lims.append("target_side_redaction_applied")
        lim_tuple = tuple(lims)
        ev = _make_evidence_ref(
            agent_input=agent_input,
            target_id=target.target_id,
            ref_id=f"svc-{idx}",
            captured_at=clock.now(),
            excerpt=f"{raw_item['unit']} {active_state} {raw_item['sub_state']}",
            limitations=lim_tuple,
        )
        observations.append(
            Observation(
                id=f"obs-{agent_input.request_id}-svc-{idx}",
                target_id=target.target_id,
                domain="os_services",
                summary=f"Service {raw_item['unit']} is {active_state}/{raw_item['sub_state']}.",
                facts=facts,
                evidence_refs=(ev,),
                limitations=lim_tuple,
            )
        )
        evidence_refs.append(ev)

    if truncated:
        return CollectionResult(
            operation_id="services_list",
            domain="os_services",
            observations=tuple(observations),
            evidence_refs=tuple(evidence_refs),
            coverage=Coverage(
                domain="os_services",
                tool="systemctl",
                status="incomplete",
                inspected_count=len(observations),
                reason=f"Service list exceeded {_MAX_SERVICES}-entry observation cap.",
            ),
        )

    return CollectionResult(
        operation_id="services_list",
        domain="os_services",
        observations=tuple(observations),
        evidence_refs=tuple(evidence_refs),
        coverage=Coverage(
            domain="os_services",
            tool="systemctl",
            status="completed",
            inspected_count=len(observations),
        ),
    )


def collect_service_metadata(
    executor: BoundedExecutor,
    agent_input: AgentInput,
    target: Optional[TargetRecord],
    actor: ActorContext,
    clock: Clock,
    *,
    ledger: Optional[RequestBindingLedger] = None,
    ambient_env: Optional[Mapping[str, str]] = None,
    cancellation_check: Optional[Callable[[], bool]] = None,
) -> CollectionResult:
    """Collect allowlisted systemd identity/hardening properties for ``service_metadata``."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="service_metadata",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(exec_result=exec_result, domain="os_services", tool="systemctl")

    assert target is not None
    raw_text = exec_result.output_redacted or ""
    props: dict[str, str] = {}
    for line in raw_text.splitlines():
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        props[key.strip()] = val.strip()

    unit = props.get("Id") or str(agent_input.operation.args.get("unit", ""))
    if not unit:
        return CollectionResult(
            operation_id="service_metadata",
            domain="os_services",
            coverage=Coverage(
                domain="os_services",
                tool="systemctl",
                status="incomplete",
                reason="Missing systemd unit identifier in metadata output.",
            ),
        )

    limitations: list[str] = []
    user_val = props.get("User") or None
    if user_val is None:
        limitations.append("service_user_unknown")
    group_val = props.get("Group") or None
    if group_val is None:
        limitations.append("service_group_unknown")

    no_new_priv_raw = props.get("NoNewPrivileges")
    if no_new_priv_raw == "yes":
        no_new_priv: Optional[bool] = True
    elif no_new_priv_raw == "no":
        no_new_priv = False
    else:
        no_new_priv = None

    raw_item: dict[str, Any] = {
        "unit": unit,
        "user": user_val,
        "group": group_val,
        "no_new_privileges": no_new_priv,
        "protect_system": props.get("ProtectSystem") or None,
        "capability_bounding_set": props.get("CapabilityBoundingSet") or None,
    }
    allowed = _effective_fields("service_metadata", target)
    facts = _filter_and_scrub_facts(raw_item, allowed)
    if exec_result.redaction_count > 0:
        limitations.append("target_side_redaction_applied")
    lim_tuple = tuple(dict.fromkeys(limitations))

    excerpt = f"Id={unit} User={user_val if user_val is not None else 'unknown'}"
    ev = _make_evidence_ref(
        agent_input=agent_input,
        target_id=target.target_id,
        ref_id="service_metadata",
        captured_at=clock.now(),
        excerpt=excerpt,
        limitations=lim_tuple,
    )
    obs = Observation(
        id=f"obs-{agent_input.request_id}-service_metadata",
        target_id=target.target_id,
        domain="os_services",
        summary=f"Service metadata collected for {unit}.",
        facts=facts,
        evidence_refs=(ev,),
        limitations=lim_tuple,
    )
    return CollectionResult(
        operation_id="service_metadata",
        domain="os_services",
        observations=(obs,),
        evidence_refs=(ev,),
        coverage=Coverage(domain="os_services", tool="systemctl", status="completed", inspected_count=1),
    )


def load_linux_fixture(path: Optional[Path] = None) -> dict[str, Any]:
    """Load synthetic Linux records from ``fixtures/linux.json``."""
    fixture_path = path or (Path(__file__).resolve().parent.parent / "fixtures" / "inspection" / "linux.json")
    return json.loads(fixture_path.read_text(encoding="utf-8"))
