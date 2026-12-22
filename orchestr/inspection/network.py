"""S03 · Network interface, listener binding, and firewall summary collectors.

Preserves loopback, private, wildcard, link-local, public, and IPv6/IPv4-mapped context,
separates unknown socket owners from absent evidence, filters listeners locally against
``allowed_ports``, and emits ``Coverage(status="unavailable", reason=...)`` when firewall
access is restricted — never returning empty rules as evidence of safety or exposure.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Callable, Mapping
from typing import Any, Literal, Optional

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
from inspection.policy import (
    ActorContext,
    AgentInput,
    Clock,
    Coverage,
    RequestBindingLedger,
    TargetRecord,
)

_MAX_FIREWALL_RULES = 25
_OWNER_RE = re.compile(r'users:\(\("([^"]+)"')
_PERMISSION_DENIED_MARKERS = (
    "operation not permitted",
    "permission denied",
    "you must be root",
    "netlink: error: operation not permitted",
    "eperm",
    "eacces",
)

AddressClass = Literal[
    "loopback",
    "private",
    "wildcard",
    "unspecified",
    "link_local",
    "multicast",
    "reserved",
    "public",
    "unknown",
]


def classify_address(
    raw_address: str,
    *,
    unspecified_label: Literal["wildcard", "unspecified"] = "unspecified",
) -> tuple[Optional[Literal["ipv4", "ipv6"]], AddressClass, tuple[str, ...]]:
    """Classify IPv4/IPv6 addresses (including IPv4-mapped IPv6 and zone IDs)."""
    cleaned = raw_address.strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    if cleaned == "*":
        return None, unspecified_label, ("wildcard_address_family_unspecified",)

    limitations: list[str] = []
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
        limitations.append("ipv6_zone_id_stripped")

    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return None, "unknown", ("unparseable_address",)

    family: Literal["ipv4", "ipv6"] = "ipv6" if isinstance(addr, ipaddress.IPv6Address) else "ipv4"
    target = addr
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        target = addr.ipv4_mapped
        limitations.append("ipv4_mapped_ipv6")

    if target.is_unspecified:
        cls: AddressClass = unspecified_label
    elif target.is_loopback:
        cls = "loopback"
    elif target.is_link_local:
        cls = "link_local"
    elif target.is_multicast:
        cls = "multicast"
    elif target.is_private:
        cls = "private"
    elif target.is_reserved:
        cls = "reserved"
    elif target.is_global:
        cls = "public"
    else:
        cls = "unknown"

    return family, cls, tuple(limitations)


def _split_endpoint(local_addr_port: str) -> tuple[str, Optional[int]]:
    """Split ``ss`` local endpoint tokens (IPv4, bracketed/bare IPv6, or ``*``) into (addr, port)."""
    token = local_addr_port.strip()
    if ":" not in token:
        return token, None
    if token.startswith("[") and "]:" in token:
        host, port_str = token[1:].rsplit("]:", 1)
    else:
        host, port_str = token.rsplit(":", 1)
    try:
        port = int(port_str)
    except ValueError:
        return host, None
    if not (1 <= port <= 65535):
        return host, None
    return host, port


def collect_network_interfaces(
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
    """Parse ``ip -j addr show`` output into minimized interface address observations."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="network_interfaces",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(exec_result=exec_result, domain="network_ports", tool="ip")

    raw_text = exec_result.output_redacted or ""
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        return CollectionResult(
            operation_id="network_interfaces",
            domain="network_ports",
            coverage=Coverage(
                domain="network_ports",
                tool="ip",
                status="incomplete",
                reason="Malformed ip -j addr show JSON output.",
            ),
        )
    if not isinstance(payload, list):
        return CollectionResult(
            operation_id="network_interfaces",
            domain="network_ports",
            coverage=Coverage(
                domain="network_ports",
                tool="ip",
                status="incomplete",
                reason="Expected JSON array from ip -j addr show.",
            ),
        )

    assert target is not None
    allowed = _effective_fields("network_interfaces", target)
    observations: list[Observation] = []
    evidence_refs = []
    obs_idx = 0

    for iface in payload:
        if not isinstance(iface, dict):
            continue
        name = str(iface.get("ifname", "unknown"))
        state = str(iface.get("operstate", "UNKNOWN")).lower()
        addr_info = iface.get("addr_info")
        if not isinstance(addr_info, list):
            continue
        for entry in addr_info:
            if not isinstance(entry, dict):
                continue
            local = str(entry.get("local", ""))
            raw_family = entry.get("family")
            family, addr_class, addr_lims = classify_address(local, unspecified_label="unspecified")
            if family is None:
                if raw_family == "inet":
                    family = "ipv4"
                elif raw_family == "inet6":
                    family = "ipv6"
            scope = str(entry.get("scope", "unknown"))
            raw_item = {
                "name": name,
                "family": family,
                "address_class": addr_class,
                "scope": scope,
                "state": state,
            }
            facts = _filter_and_scrub_facts(raw_item, allowed)
            lims = list(addr_lims)
            if exec_result.redaction_count > 0:
                lims.append("target_side_redaction_applied")
            lim_tuple = tuple(dict.fromkeys(lims))
            ev = _make_evidence_ref(
                agent_input=agent_input,
                target_id=target.target_id,
                ref_id=f"iface-{obs_idx}",
                captured_at=clock.now(),
                excerpt=f"{name} {family or 'unknown'} {addr_class} scope={scope} state={state}",
                limitations=lim_tuple,
            )
            observations.append(
                Observation(
                    id=f"obs-{agent_input.request_id}-iface-{obs_idx}",
                    target_id=target.target_id,
                    domain="network_ports",
                    summary=f"Interface {name} carries {family or 'unknown'} {addr_class} address ({scope}).",
                    facts=facts,
                    evidence_refs=(ev,),
                    limitations=lim_tuple,
                )
            )
            evidence_refs.append(ev)
            obs_idx += 1

    return CollectionResult(
        operation_id="network_interfaces",
        domain="network_ports",
        observations=tuple(observations),
        evidence_refs=tuple(evidence_refs),
        coverage=Coverage(
            domain="network_ports",
            tool="ip",
            status="completed",
            inspected_count=len(observations),
        ),
    )


def collect_listening_ports(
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
    """Parse ``ss -tulpn`` output, retaining bind context and separating unknown owners."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="listening_ports",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(exec_result=exec_result, domain="network_ports", tool="ss")

    assert target is not None
    allowed_fields = _effective_fields("listening_ports", target)
    scopes = (agent_input.policy.scope, target.scope)
    requested_port = agent_input.operation.args.get("port")
    raw_text = exec_result.output_redacted or ""

    observations: list[Observation] = []
    evidence_refs = []
    filtered_out_of_scope = 0
    obs_idx = 0

    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("Netid"):
            continue
        parts = stripped.split()
        if len(parts) < 5:
            continue
        proto = parts[0].lower()
        if proto not in ("tcp", "udp"):
            continue
        state = parts[1].upper()
        if proto == "tcp" and state != "LISTEN":
            continue
        if proto == "udp" and state not in ("UNCONN", "LISTEN"):
            continue

        bind_address, port = _split_endpoint(parts[4])
        if port is None:
            continue

        if not all(scope.permits_port(port) for scope in scopes):
            filtered_out_of_scope += 1
            continue
        if requested_port is not None and port != requested_port:
            continue

        family, bind_class, addr_lims = classify_address(bind_address, unspecified_label="wildcard")
        owner_match = _OWNER_RE.search(stripped)
        owner_name = owner_match.group(1) if owner_match else None

        lims = list(addr_lims)
        if owner_name is None:
            lims.append("owner_unknown_unprivileged")
        if family == "ipv6":
            lims.append("ipv6_listener")
        if exec_result.redaction_count > 0:
            lims.append("target_side_redaction_applied")
        lim_tuple = tuple(dict.fromkeys(lims))

        raw_item: dict[str, Any] = {
            "protocol": proto,
            "bind_address": bind_address,
            "bind_class": bind_class,
            "port": port,
            "owner_name": owner_name,
        }
        facts = _filter_and_scrub_facts(raw_item, allowed_fields)
        owner_label = owner_name if owner_name is not None else "unknown"
        family_label = family or "unspecified"
        ev = _make_evidence_ref(
            agent_input=agent_input,
            target_id=target.target_id,
            ref_id=f"port-{obs_idx}",
            captured_at=clock.now(),
            excerpt=f"{proto} {bind_address}:{port} class={bind_class} owner={owner_label}",
            limitations=lim_tuple,
        )
        observations.append(
            Observation(
                id=f"obs-{agent_input.request_id}-port-{obs_idx}",
                target_id=target.target_id,
                domain="network_ports",
                summary=(
                    f"Listening {proto.upper()} socket on {bind_address}:{port} "
                    f"({family_label}, {bind_class}, owner={owner_label})."
                ),
                facts=facts,
                evidence_refs=(ev,),
                limitations=lim_tuple,
            )
        )
        evidence_refs.append(ev)
        obs_idx += 1

    cov_reason: Optional[str] = None
    if any(not scope.all_ports and not scope.allowed_ports for scope in scopes):
        cov_status: Literal["completed", "incomplete"] = "incomplete"
        cov_reason = "No ports allowed in policy scope; listener visibility withheld."
    elif filtered_out_of_scope > 0:
        cov_status = "completed"
        cov_reason = f"{filtered_out_of_scope} listener(s) excluded by allowed_ports scope filter."
    else:
        cov_status = "completed"

    return CollectionResult(
        operation_id="listening_ports",
        domain="network_ports",
        observations=tuple(observations),
        evidence_refs=tuple(evidence_refs),
        coverage=Coverage(
            domain="network_ports",
            tool="ss",
            status=cov_status,
            inspected_count=len(observations),
            reason=cov_reason,
        ),
    )


def _is_permission_denied(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _PERMISSION_DENIED_MARKERS)


def _summarize_nft_rule(rule: Mapping[str, Any]) -> Optional[str]:
    exprs = rule.get("expr")
    if not isinstance(exprs, list):
        return None
    parts: list[str] = []
    for expr in exprs:
        if not isinstance(expr, dict):
            continue
        if "match" in expr and isinstance(expr["match"], dict):
            match_obj = expr["match"]
            left = match_obj.get("left")
            right = match_obj.get("right")
            if isinstance(left, dict) and "payload" in left and isinstance(left["payload"], dict):
                pl = left["payload"]
                parts.append(f"{pl.get('protocol', '?')}.{pl.get('field', '?')}={right}")
            elif isinstance(left, dict) and "ct" in left and isinstance(left["ct"], dict):
                parts.append(f"ct.{left['ct'].get('key', '?')}={right}")
        elif "accept" in expr:
            parts.append("accept")
        elif "drop" in expr:
            parts.append("drop")
        elif "reject" in expr:
            parts.append("reject")
    return " ".join(parts) if parts else None


def collect_firewall_summary(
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
    """Parse unprivileged ``nft -j list ruleset`` output; restricted access yields ``unavailable``."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="firewall_summary",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        combined_err = " ".join(
            part
            for part in (
                exec_result.stderr_redacted or "",
                exec_result.error.message_redacted if exec_result.error else "",
            )
            if part
        )
        if exec_result.status == "failed" and _is_permission_denied(combined_err):
            return _failure_collection(
                exec_result=exec_result,
                domain="network_ports",
                tool="nft",
                override_status="unavailable",
                override_reason="Firewall ruleset unavailable under unprivileged read-only access.",
            )
        return _failure_collection(exec_result=exec_result, domain="network_ports", tool="nft")

    raw_text = exec_result.output_redacted or ""
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        return CollectionResult(
            operation_id="firewall_summary",
            domain="network_ports",
            coverage=Coverage(
                domain="network_ports",
                tool="nft",
                status="incomplete",
                reason="Malformed nft -j list ruleset JSON output.",
            ),
        )
    entries = payload.get("nftables") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return CollectionResult(
            operation_id="firewall_summary",
            domain="network_ports",
            coverage=Coverage(
                domain="network_ports",
                tool="nft",
                status="incomplete",
                reason="Expected nftables list in nft JSON output.",
            ),
        )

    assert target is not None
    default_inbound_policy: Optional[str] = None
    rules_summary: list[str] = []
    truncated = False
    limitations: list[str] = ["host_firewall_only_cloud_firewall_unknown"]

    for item in entries:
        if not isinstance(item, dict):
            continue
        if "chain" in item and isinstance(item["chain"], dict):
            chain = item["chain"]
            if chain.get("type") == "filter" and chain.get("hook") == "input":
                pol = chain.get("policy")
                if isinstance(pol, str) and pol in ("accept", "drop", "reject"):
                    default_inbound_policy = pol
        elif "rule" in item and isinstance(item["rule"], dict):
            summary = _summarize_nft_rule(item["rule"])
            if summary:
                if len(rules_summary) >= _MAX_FIREWALL_RULES:
                    truncated = True
                    continue
                rules_summary.append(summary)

    if default_inbound_policy is None:
        limitations.append("input_chain_policy_absent")
    if not rules_summary:
        limitations.append("no_parsed_nft_rules_do_not_infer_exposure")
    if truncated:
        limitations.append("firewall_rules_summary_truncated")
    if exec_result.redaction_count > 0:
        limitations.append("target_side_redaction_applied")

    raw_item: dict[str, Any] = {
        "backend": "nftables",
        "default_inbound_policy": default_inbound_policy,
        "rules_summary": rules_summary,
    }
    allowed = _effective_fields("firewall_summary", target)
    facts = _filter_and_scrub_facts(raw_item, allowed)
    lim_tuple = tuple(dict.fromkeys(limitations))
    ev = _make_evidence_ref(
        agent_input=agent_input,
        target_id=target.target_id,
        ref_id="firewall_summary",
        captured_at=clock.now(),
        excerpt=(
            f"backend=nftables input_policy={default_inbound_policy or 'unknown'} "
            f"rules={len(rules_summary)}"
        ),
        limitations=lim_tuple,
    )
    obs = Observation(
        id=f"obs-{agent_input.request_id}-firewall_summary",
        target_id=target.target_id,
        domain="network_ports",
        summary=(
            f"Host firewall summary collected (nftables, "
            f"input policy={default_inbound_policy or 'unknown'})."
        ),
        facts=facts,
        evidence_refs=(ev,),
        limitations=lim_tuple,
    )
    if truncated:
        cov = Coverage(
            domain="network_ports",
            tool="nft",
            status="incomplete",
            inspected_count=len(rules_summary),
            reason=f"Firewall rules summary capped at {_MAX_FIREWALL_RULES} entries.",
        )
    else:
        cov = Coverage(
            domain="network_ports",
            tool="nft",
            status="completed",
            inspected_count=len(rules_summary),
        )
    return CollectionResult(
        operation_id="firewall_summary",
        domain="network_ports",
        observations=(obs,),
        evidence_refs=(ev,),
        coverage=cov,
    )
