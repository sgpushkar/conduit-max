"""S04 · Filtered container inventory collector (provider projection only).

No Docker CLI, Podman CLI, Docker group, raw daemon socket, or direct HTTP client is
permitted here. All data must arrive via S02's ``BoundedExecutor`` calling the restricted
``container_inventory_provider``. Missing providers yield explicit ``unavailable`` coverage.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any, Optional

from inspection.executor import BoundedExecutor
from inspection.host import (
    CollectionResult,
    Observation,
    _effective_fields,
    _execute_checked,
    _failure_collection,
    _filter_and_scrub_facts,
    _make_evidence_ref,
)
from inspection.network import classify_address
from inspection.policy import (
    ActorContext,
    AgentInput,
    Clock,
    Coverage,
    RequestBindingLedger,
    TargetRecord,
)

_MAX_CONTAINERS = 50
_SAFE_PORT_PROTOCOLS = frozenset({"tcp", "udp"})


def _sanitize_published_ports(raw_ports: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_ports, list):
        return []
    sanitized: list[dict[str, Any]] = []
    for entry in raw_ports:
        if not isinstance(entry, dict):
            continue
        c_port = entry.get("container_port")
        h_port = entry.get("host_port")
        proto = str(entry.get("protocol", "tcp")).lower()
        if proto not in _SAFE_PORT_PROTOCOLS:
            continue
        if not isinstance(c_port, int) or isinstance(c_port, bool) or not (1 <= c_port <= 65535):
            continue
        item: dict[str, Any] = {"container_port": c_port, "protocol": proto}
        if isinstance(h_port, int) and not isinstance(h_port, bool) and 1 <= h_port <= 65535:
            item["host_port"] = h_port
        host_ip = entry.get("host_ip")
        if isinstance(host_ip, str) and host_ip.strip():
            _, bind_class, _ = classify_address(host_ip, unspecified_label="wildcard")
            item["bind_class"] = bind_class
        elif isinstance(entry.get("bind_class"), str):
            item["bind_class"] = entry["bind_class"]
        sanitized.append(item)
    return sanitized


def _sanitize_mount_targets(raw_entry: Mapping[str, Any]) -> tuple[list[str], bool]:
    """Keep container destination paths only; drop host source paths and options."""
    dropped_sources = False
    targets: list[str] = []

    if isinstance(raw_entry.get("mount_targets"), list):
        for val in raw_entry["mount_targets"]:
            if isinstance(val, str) and val.strip():
                targets.append(val.strip())
    elif isinstance(raw_entry.get("mounts"), list):
        for m in raw_entry["mounts"]:
            if isinstance(m, dict):
                if "source" in m or "Source" in m:
                    dropped_sources = True
                dest = m.get("target") or m.get("destination") or m.get("Destination")
                if isinstance(dest, str) and dest.strip():
                    targets.append(dest.strip())
    return targets, dropped_sources


def _parse_container_records(
    raw_text: Optional[str],
    data_redacted: Optional[dict[str, Any]],
) -> tuple[Optional[list[dict[str, Any]]], Optional[str]]:
    if data_redacted is not None:
        return [dict(data_redacted)], None
    if raw_text is None or not raw_text.strip():
        return None, "Empty container provider output."
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        return None, "Malformed JSON returned by container_inventory_provider."
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)], None
    if isinstance(parsed, dict) and isinstance(parsed.get("containers"), list):
        return [item for item in parsed["containers"] if isinstance(item, dict)], None
    return None, "Expected container array or {'containers': [...]} payload."


def collect_container_inventory(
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
    """Collect filtered container metadata through the restricted provider only."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="container_inventory",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(
            exec_result=exec_result,
            domain="containers",
            tool="container_inventory_provider",
        )

    records, parse_err = _parse_container_records(
        exec_result.output_redacted, exec_result.data_redacted
    )
    if parse_err is not None or records is None:
        return CollectionResult(
            operation_id="container_inventory",
            domain="containers",
            coverage=Coverage(
                domain="containers",
                tool="container_inventory_provider",
                status="incomplete",
                reason=parse_err or "Invalid container provider payload.",
            ),
        )

    assert target is not None
    allowed = _effective_fields("container_inventory", target)
    include_stopped = bool(agent_input.operation.args.get("include_stopped", False))
    requested_ids = frozenset(agent_input.operation.args.get("container_ids") or ())

    observations: list[Observation] = []
    evidence_refs = []
    truncated = False

    for idx, entry in enumerate(records):
        container_id = str(entry.get("container_id", "")).strip()
        if not container_id:
            continue
        if requested_ids and container_id not in requested_ids:
            continue
        state = str(entry.get("state", "unknown")).lower()
        if not include_stopped and state != "running":
            continue
        if len(observations) >= _MAX_CONTAINERS:
            truncated = True
            break

        lims: list[str] = ["restricted_provider_projection_only"]
        user_raw = entry.get("user")
        user_val = user_raw.strip() if isinstance(user_raw, str) and user_raw.strip() else None
        if user_val is None:
            lims.append("container_user_unknown")

        mount_targets, dropped_sources = _sanitize_mount_targets(entry)
        if dropped_sources:
            lims.append("host_mount_sources_omitted")
        if exec_result.redaction_count > 0:
            lims.append("target_side_redaction_applied")

        raw_item: dict[str, Any] = {
            "container_id": container_id,
            "image_ref": entry.get("image_ref"),
            "state": state,
            "user": user_val,
            "privileged": entry.get("privileged") if isinstance(entry.get("privileged"), bool) else None,
            "cap_add": [c for c in entry.get("cap_add", []) if isinstance(c, str)]
            if isinstance(entry.get("cap_add"), list)
            else [],
            "published_ports": _sanitize_published_ports(entry.get("published_ports")),
            "mount_targets": mount_targets,
            "security_opt": [s for s in entry.get("security_opt", []) if isinstance(s, str)]
            if isinstance(entry.get("security_opt"), list)
            else [],
            "network_mode": entry.get("network_mode")
            if isinstance(entry.get("network_mode"), str)
            else None,
        }
        facts = _filter_and_scrub_facts(raw_item, allowed)
        lim_tuple = tuple(dict.fromkeys(lims))
        ev = _make_evidence_ref(
            agent_input=agent_input,
            target_id=target.target_id,
            ref_id=f"container-{idx}",
            captured_at=clock.now(),
            excerpt=(
                f"container={container_id[:12]} state={state} "
                f"privileged={facts.get('privileged')} user={user_val or 'unknown'}"
            ),
            limitations=lim_tuple,
        )
        observations.append(
            Observation(
                id=f"obs-{agent_input.request_id}-container-{idx}",
                target_id=target.target_id,
                domain="containers",
                summary=f"Container {container_id[:12]} metadata collected (state={state}).",
                facts=facts,
                evidence_refs=(ev,),
                limitations=lim_tuple,
            )
        )
        evidence_refs.append(ev)

    if truncated:
        cov = Coverage(
            domain="containers",
            tool="container_inventory_provider",
            status="incomplete",
            inspected_count=len(observations),
            reason=f"Container inventory exceeded {_MAX_CONTAINERS}-entry observation cap.",
        )
    else:
        cov = Coverage(
            domain="containers",
            tool="container_inventory_provider",
            status="completed",
            inspected_count=len(observations),
        )
    return CollectionResult(
        operation_id="container_inventory",
        domain="containers",
        observations=tuple(observations),
        evidence_refs=tuple(evidence_refs),
        coverage=cov,
    )
