"""S04 · Reverse-proxy and rate-limit read-only configuration collectors.

Routes ``proxy_config_summary`` and ``rate_limit_policy`` through S02's ``BoundedExecutor``
against restricted reader providers (never arbitrary file reads or ``cat``). Rejects
symlink/unsafe paths flagged by the provider, marks unresolved or unknown proxy includes
as ``Coverage(status="incomplete", reason=...)``, and omits secrets/key paths/raw dumps.
"""

from __future__ import annotations

import json
import re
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
from inspection.policy import (
    ActorContext,
    AgentInput,
    Clock,
    Coverage,
    RequestBindingLedger,
    TargetRecord,
)

_MAX_ROUTES = 50
_MAX_ZONES = 25
_MAX_HEADERS = 25
_SAFE_FORWARDED_HEADERS = frozenset(
    {
        "x-forwarded-for",
        "x-forwarded-proto",
        "x-forwarded-host",
        "x-forwarded-port",
        "x-real-ip",
        "forwarded",
    }
)

_LOCATION_RE = re.compile(r"^\s*location\s+(?:[=~*]+\s+)?([^\s{]+)\s*\{")
_SSL_PROTOCOLS_RE = re.compile(r"^\s*ssl_protocols\s+([^;\r\n]+);")
_PROXY_SET_HEADER_RE = re.compile(r"^\s*proxy_set_header\s+([A-Za-z0-9-]+)\s+")
_INCLUDE_RE = re.compile(r"^\s*include\s+[^;\r\n]+;")
_LIMIT_REQ_ZONE_RE = re.compile(
    r"^\s*limit_req_zone\s+\S+\s+zone=([A-Za-z0-9_.-]+):[^\s;]+\s+rate=([0-9]+[rm]/[sm])"
)
_LIMIT_REQ_RE = re.compile(
    r"^\s*limit_req\s+zone=([A-Za-z0-9_.-]+)(?:\s+burst=([0-9]+))?"
)


def _extract_provider_json(text: str) -> Optional[dict[str, Any]]:
    stripped = text.strip()
    if not stripped.startswith("{"):
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def nginx_forwards(text: str) -> list[dict[str, str]]:
    """Where each route goes, as ``{"route", "to": "host:port"}``. Expects one statement per line."""
    stack: list[str] = []
    upstreams: dict[str, list[str]] = {}
    passes: list[tuple[str, str, str]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.endswith("{"):
            stack.append(line[:-1].strip())
        elif line == "}":
            if stack:
                stack.pop()
        elif stack and stack[-1].startswith("upstream ") and (m := re.match(r"server ([^\s;]+)", line)):
            upstreams.setdefault(stack[-1].split()[1], []).append(m[1])
        elif m := re.match(r"proxy_pass (https?)://([^/\s;]+)", line):
            route = next((block.split()[-1] for block in reversed(stack) if block.startswith("location ")), "/")
            passes.append((route, m[1], m[2]))
    found = []
    for route, scheme, host in passes:
        for to in upstreams.get(host, [host]):
            if not re.search(r":\d+$", to):
                to += ":443" if scheme == "https" else ":80"
            found.append({"route": route, "to": to})
    return found[:_MAX_ROUTES]


def _parse_nginx_proxy_text(text: str) -> dict[str, Any]:
    """Extract allowlisted high-level fields from redacted Nginx-style config text."""
    routes: list[str] = []
    tls_protocols: list[str] = []
    forwarded_headers: list[str] = []
    has_include = False

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        low = line.lower()
        # Explicitly skip secret-bearing directives even if previously scrubbed.
        if low.startswith(("ssl_certificate_key", "auth_basic_user_file")):
            continue
        if _INCLUDE_RE.match(line):
            has_include = True
            continue
        if m := _LOCATION_RE.match(line):
            if len(routes) < _MAX_ROUTES:
                routes.append(m.group(1))
            continue
        if m := _SSL_PROTOCOLS_RE.match(line):
            for tok in m.group(1).split():
                if tok not in tls_protocols:
                    tls_protocols.append(tok)
            continue
        if m := _PROXY_SET_HEADER_RE.match(line):
            hdr = m.group(1)
            if hdr.lower() in _SAFE_FORWARDED_HEADERS and hdr not in forwarded_headers:
                if len(forwarded_headers) < _MAX_HEADERS:
                    forwarded_headers.append(hdr)

    return {
        "software": "nginx",
        "routes": routes,
        "tls_protocols": tls_protocols,
        "forwarded_headers": forwarded_headers,
        "forwards": nginx_forwards(text),
        # Text excerpts cannot prove include directives were expanded.
        "includes_complete": False if has_include else None,
    }


def _parse_nginx_rate_limit_text(text: str) -> dict[str, Any]:
    """Extract rate-limit zones and route bindings from redacted Nginx-style text."""
    zones: list[dict[str, str]] = []
    route_limits: list[dict[str, Any]] = []
    current_route = "global"
    has_include = False

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if _INCLUDE_RE.match(line):
            has_include = True
            continue
        if m := _LOCATION_RE.match(line):
            current_route = m.group(1)
            continue
        if m := _LIMIT_REQ_ZONE_RE.match(line):
            if len(zones) < _MAX_ZONES:
                zones.append({"zone": m.group(1), "rate": m.group(2)})
            continue
        if m := _LIMIT_REQ_RE.match(line):
            if len(route_limits) < _MAX_ROUTES:
                entry: dict[str, Any] = {"route": current_route, "zone": m.group(1)}
                if m.group(2) is not None:
                    entry["burst"] = int(m.group(2))
                route_limits.append(entry)

    scope = "route" if any(r["route"] != "global" for r in route_limits) else ("global" if zones or route_limits else "none")
    return {
        "component": "nginx",
        "zones": zones,
        "route_limits": route_limits,
        "scope": scope,
        "includes_complete": False if has_include else None,
    }


def collect_proxy_config_summary(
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
    """Collect minimized reverse-proxy metadata for ``proxy_config_summary``."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="proxy_config_summary",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(
            exec_result=exec_result, domain="reverse_proxy", tool="proxy_config_reader"
        )

    assert target is not None
    config_path = str(agent_input.operation.args.get("config_path", ""))
    limitations: list[str] = []
    source: Optional[dict[str, Any]] = None
    json_meta: dict[str, Any] = {}

    if exec_result.data_redacted is not None:
        source = dict(exec_result.data_redacted)
    elif exec_result.output_redacted is not None:
        parsed_json = _extract_provider_json(exec_result.output_redacted)
        if parsed_json is not None:
            json_meta = parsed_json
            source = dict(parsed_json)
        elif exec_result.output_redacted.strip().startswith("{"):
            return CollectionResult(
                operation_id="proxy_config_summary",
                domain="reverse_proxy",
                coverage=Coverage(
                    domain="reverse_proxy",
                    tool="proxy_config_reader",
                    status="incomplete",
                    reason="Malformed JSON returned by proxy_config_reader.",
                ),
            )
        elif exec_result.output_redacted.strip():
            source = _parse_nginx_proxy_text(exec_result.output_redacted)
            source["config_path"] = config_path

    if source is None:
        return CollectionResult(
            operation_id="proxy_config_summary",
            domain="reverse_proxy",
            coverage=Coverage(
                domain="reverse_proxy",
                tool="proxy_config_reader",
                status="incomplete",
                reason="Empty reverse-proxy configuration output.",
            ),
        )

    if json_meta.get("is_symlink") is True or json_meta.get("path_safe") is False:
        return CollectionResult(
            operation_id="proxy_config_summary",
            domain="reverse_proxy",
            coverage=Coverage(
                domain="reverse_proxy",
                tool="proxy_config_reader",
                status="incomplete",
                reason="Proxy config path rejected by reader as symlink or unsafe path.",
            ),
        )

    source.setdefault("config_path", config_path)
    if isinstance(source.get("forwarded_headers"), list):
        source["forwarded_headers"] = [
            h
            for h in source["forwarded_headers"]
            if isinstance(h, str) and h.lower() in _SAFE_FORWARDED_HEADERS
        ]

    includes_complete = source.get("includes_complete")
    has_unresolved_meta = bool(json_meta.get("unresolved_includes"))
    if has_unresolved_meta:
        includes_complete = False
        source["includes_complete"] = False

    cov_status: str = "completed"
    cov_reason: Optional[str] = None
    if includes_complete is False:
        limitations.append("proxy_includes_incomplete")
        cov_status = "incomplete"
        cov_reason = "Reverse-proxy config includes are incomplete or unresolved."
    elif includes_complete is not True:
        source["includes_complete"] = None
        limitations.append("proxy_includes_completeness_unknown")
        cov_status = "incomplete"
        cov_reason = "Reverse-proxy include completeness could not be verified."

    if exec_result.redaction_count > 0:
        limitations.append("target_side_redaction_applied")

    allowed = _effective_fields("proxy_config_summary", target)
    facts = _filter_and_scrub_facts(source, allowed)
    lim_tuple = tuple(dict.fromkeys(limitations))
    ev = _make_evidence_ref(
        agent_input=agent_input,
        target_id=target.target_id,
        ref_id="proxy_config_summary",
        captured_at=clock.now(),
        excerpt=(
            f"software={facts.get('software', 'unknown')} path={config_path} "
            f"includes_complete={facts.get('includes_complete')}"
        ),
        limitations=lim_tuple,
    )
    obs = Observation(
        id=f"obs-{agent_input.request_id}-proxy_config_summary",
        target_id=target.target_id,
        domain="reverse_proxy",
        summary=f"Reverse-proxy summary collected for {config_path}.",
        facts=facts,
        evidence_refs=(ev,),
        limitations=lim_tuple,
    )
    if cov_status == "incomplete":
        cov = Coverage(
            domain="reverse_proxy",
            tool="proxy_config_reader",
            status="incomplete",
            inspected_count=1,
            reason=cov_reason,
        )
    else:
        cov = Coverage(
            domain="reverse_proxy",
            tool="proxy_config_reader",
            status="completed",
            inspected_count=1,
        )
    return CollectionResult(
        operation_id="proxy_config_summary",
        domain="reverse_proxy",
        observations=(obs,),
        evidence_refs=(ev,),
        coverage=cov,
    )


def collect_rate_limit_policy(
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
    """Collect minimized rate-limit policy metadata for ``rate_limit_policy``."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="rate_limit_policy",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(
            exec_result=exec_result, domain="rate_limiting", tool="rate_limit_reader"
        )

    assert target is not None
    config_path = str(agent_input.operation.args.get("config_path", ""))
    limitations: list[str] = []
    source: Optional[dict[str, Any]] = None
    json_meta: dict[str, Any] = {}

    if exec_result.data_redacted is not None:
        source = dict(exec_result.data_redacted)
    elif exec_result.output_redacted is not None:
        parsed_json = _extract_provider_json(exec_result.output_redacted)
        if parsed_json is not None:
            json_meta = parsed_json
            source = dict(parsed_json)
        elif exec_result.output_redacted.strip().startswith("{"):
            return CollectionResult(
                operation_id="rate_limit_policy",
                domain="rate_limiting",
                coverage=Coverage(
                    domain="rate_limiting",
                    tool="rate_limit_reader",
                    status="incomplete",
                    reason="Malformed JSON returned by rate_limit_reader.",
                ),
            )
        elif exec_result.output_redacted.strip():
            source = _parse_nginx_rate_limit_text(exec_result.output_redacted)
            source["config_path"] = config_path

    if source is None:
        return CollectionResult(
            operation_id="rate_limit_policy",
            domain="rate_limiting",
            coverage=Coverage(
                domain="rate_limiting",
                tool="rate_limit_reader",
                status="incomplete",
                reason="Empty rate-limit policy output.",
            ),
        )

    if json_meta.get("is_symlink") is True or json_meta.get("path_safe") is False:
        return CollectionResult(
            operation_id="rate_limit_policy",
            domain="rate_limiting",
            coverage=Coverage(
                domain="rate_limiting",
                tool="rate_limit_reader",
                status="incomplete",
                reason="Rate-limit config path rejected by reader as symlink or unsafe path.",
            ),
        )

    source.setdefault("config_path", config_path)
    includes_incomplete = (
        source.get("includes_complete") is False
        or json_meta.get("includes_complete") is False
        or bool(json_meta.get("unresolved_includes"))
    )
    zones = source.get("zones") if isinstance(source.get("zones"), list) else []
    route_limits = source.get("route_limits") if isinstance(source.get("route_limits"), list) else []
    if not zones and not route_limits:
        limitations.append("no_rate_limit_directives_observed_do_not_infer_unprotected")
    if includes_incomplete:
        limitations.append("rate_limit_includes_incomplete")
    if exec_result.redaction_count > 0:
        limitations.append("target_side_redaction_applied")

    allowed = _effective_fields("rate_limit_policy", target)
    facts = _filter_and_scrub_facts(source, allowed)
    lim_tuple = tuple(dict.fromkeys(limitations))
    ev = _make_evidence_ref(
        agent_input=agent_input,
        target_id=target.target_id,
        ref_id="rate_limit_policy",
        captured_at=clock.now(),
        excerpt=(
            f"component={facts.get('component', 'unknown')} path={config_path} "
            f"zones={len(zones)} route_limits={len(route_limits)}"
        ),
        limitations=lim_tuple,
    )
    obs = Observation(
        id=f"obs-{agent_input.request_id}-rate_limit_policy",
        target_id=target.target_id,
        domain="rate_limiting",
        summary=f"Rate-limit configuration summary collected for {config_path}.",
        facts=facts,
        evidence_refs=(ev,),
        limitations=lim_tuple,
    )
    if includes_incomplete:
        cov = Coverage(
            domain="rate_limiting",
            tool="rate_limit_reader",
            status="incomplete",
            inspected_count=1,
            reason="Rate-limit config includes are incomplete or unresolved.",
        )
    else:
        cov = Coverage(
            domain="rate_limiting",
            tool="rate_limit_reader",
            status="completed",
            inspected_count=1,
        )
    return CollectionResult(
        operation_id="rate_limit_policy",
        domain="rate_limiting",
        observations=(obs,),
        evidence_refs=(ev,),
        coverage=cov,
    )
