"""S07 · Deterministic six-domain infrastructure correlation engine.

Correlates read-only observations across ``network_ports``, ``os_services``,
``reverse_proxy``, ``rate_limiting``, ``dns_domain``, and ``containers`` against
declared repository intent (``RepoContext``). Findings begin ``observed`` and promote
to ``suspected`` or ``confirmed`` only under explicit evidence rules with valid scoped
``evidence_refs``. Silence, missing coverage, restricted access, or incomplete includes
never imply exposure or safety.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from inspection.host import Observation
from inspection.policy import (
    OPERATION_REGISTRY,
    AgentId,
    Coverage,
    EvidenceRef,
    InspectionDomain,
    NonEmptyStr,
    Operation,
    RepoContext,
)

FindingSeverity = Literal["critical", "high", "medium", "low", "info"]
FindingConfidence = Literal["high", "medium", "low"]
FindingStatus = Literal["observed", "suspected", "confirmed", "unresolved", "fixed_verified"]

ALL_DOMAINS: tuple[InspectionDomain, ...] = (
    "os_services",
    "network_ports",
    "reverse_proxy",
    "rate_limiting",
    "dns_domain",
    "containers",
)
_WEAK_TLS_PROTOCOLS = frozenset({"sslv2", "sslv3", "tlsv1", "tlsv1.0", "tlsv1.1"})
_INTERNAL_ROUTE_MARKERS = ("/internal", "/metrics", "/debug", "/admin/debug")
_SENSITIVE_ROUTE_MARKERS = ("/auth", "/login", "/api/runs", "/admin")
_DANGEROUS_CAPS = frozenset({"ALL", "SYS_ADMIN", "NET_ADMIN", "SYS_PTRACE", "DAC_OVERRIDE"})
_SENSITIVE_MOUNTS = frozenset({"/var/run/docker.sock", "/etc", "/", "/proc", "/sys"})


# What an attacker could do through a port that is open to outside connections.
# Reports mask any line where the word for a login secret is followed by a space, so keep a comma after it here.
_SSH_RISK = (
    "Attackers constantly scan for SSH and try to log in. If they guess a weak password, or steal a key, "
    "they could control the whole server."
)
_DATABASE_RISK = "With a weak or missing login, attackers could read, change or delete your data."
_REMOTE_RISK = "Attackers could guess the login and take control of the machine."
_PORT_RISKS: dict[int, tuple[str, str]] = {
    21: ("FTP", "FTP sends logins and files unencrypted, so attackers could read or replace them."),
    23: ("Telnet", "Telnet sends everything unencrypted, so attackers could capture a login and control the server."),
    25: ("mail (SMTP)", "If it relays mail for anyone, attackers could send spam from your server."),
    445: ("Windows file sharing (SMB)", "Attackers could read shared files, and ransomware often spreads this way."),
    2375: ("the Docker API", "It has no login by default, so attackers could start containers and control the whole server."),
    3306: ("MySQL", _DATABASE_RISK),
    3389: ("Remote Desktop", _REMOTE_RISK),
    5432: ("PostgreSQL", _DATABASE_RISK),
    5900: ("VNC remote desktop", _REMOTE_RISK),
    6379: ("Redis", "Redis often has no login, so attackers could read or delete its data and sometimes take over the server."),
    9200: ("Elasticsearch", _DATABASE_RISK),
    11211: ("Memcached", "It has no login by default, so attackers could read cached data or use it to flood other sites."),
    27017: ("MongoDB", _DATABASE_RISK),
}


def _port_risk(port: int, is_ssh: bool) -> str:
    if is_ssh:
        return _SSH_RISK
    if port in _PORT_RISKS:
        service, risk = _PORT_RISKS[port]
        return f"Port {port} is normally {service}. {risk}"
    return ("Attackers could reach this service directly and use any missing login or unpatched flaw in it "
            "to read data or break in.")


class AffectedResource(BaseModel):
    """Contract 1.0.0 resource locator for a finding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: NonEmptyStr
    locator: NonEmptyStr
    line: Optional[StrictInt] = Field(default=None, ge=1)


class Finding(BaseModel):
    """Contract 1.0.0 Finding with independent severity/confidence and mandatory evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: NonEmptyStr
    layer: Literal["code", "infrastructure"] = "infrastructure"
    category: NonEmptyStr
    rule: NonEmptyStr
    title: NonEmptyStr
    description: NonEmptyStr
    severity: FindingSeverity
    confidence: FindingConfidence
    affected_resource: AffectedResource
    evidence_refs: tuple[EvidenceRef, ...]
    source_agent: AgentId = "infra_analyzer"
    status: FindingStatus
    impact: NonEmptyStr
    remediation_direction: NonEmptyStr

    @model_validator(mode="after")
    def _require_evidence_for_promotion(self) -> Finding:
        if self.status in ("suspected", "confirmed") and not self.evidence_refs:
            raise ValueError("Suspected or confirmed findings must cite valid evidence_refs.")
        return self


class FollowupRequest(BaseModel):
    """Contract 1.0.0 follow-up entry for ``AgentOutput.inspection_requests[]``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    operation: Operation
    reason: NonEmptyStr


class AnalysisResult(BaseModel):
    """Structured output of six-domain correlation (no ``capabilities`` on wire)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    findings: tuple[Finding, ...]
    coverage: tuple[Coverage, ...]
    evidence_refs: tuple[EvidenceRef, ...]
    limitations: tuple[NonEmptyStr, ...]
    inspection_requests: tuple[FollowupRequest, ...]
    gaps: tuple[NonEmptyStr, ...]
    needs_more_evidence: StrictBool

    def to_contract_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


def _dedupe_refs(refs: Sequence[EvidenceRef]) -> tuple[EvidenceRef, ...]:
    seen: set[str] = set()
    out: list[EvidenceRef] = []
    for ref in refs:
        if ref.id not in seen:
            seen.add(ref.id)
            out.append(ref)
    return tuple(out)


def _default_sensitive_routes(repo_context: RepoContext) -> tuple[str, ...]:
    return tuple(
        route
        for route in repo_context.routes
        if any(marker in route.lower() for marker in _SENSITIVE_ROUTE_MARKERS)
    )


def _route_covered_by_limits(route: str, route_limits: Sequence[Any]) -> bool:
    for entry in route_limits:
        if isinstance(entry, Mapping):
            rl_route = entry.get("route")
            if isinstance(rl_route, str) and (route == rl_route or route.startswith(rl_route)):
                return True
    return False


def _add_followup(
    followups: list[FollowupRequest],
    seen_keys: set[str],
    *,
    operation_id: str,
    args: dict[str, Any],
    reason: str,
    allowed_domains: frozenset[InspectionDomain],
) -> None:
    spec = OPERATION_REGISTRY.get(operation_id)
    if spec is None:
        return
    if allowed_domains and spec.domain not in allowed_domains:
        return
    key = json.dumps({"id": operation_id, "args": args}, sort_keys=True, separators=(",", ":"))
    if key in seen_keys:
        return
    seen_keys.add(key)
    followups.append(FollowupRequest(operation=Operation(id=operation_id, args=args), reason=reason))


def _firewall_allows_port(rules_summary: Sequence[str], protocol: str, port: int) -> bool:
    """Match one port, a set (``{'set': [22, 80]}``) or a range (``{'range': [8000, 8010]}``)."""
    for rule in rules_summary:
        match = re.search(rf"\b(?:{re.escape(protocol)}|th)\.dport=(.+) accept\b", rule)
        if not match:
            continue
        ranges = re.findall(r"'range': \[(\d+), (\d+)\]", match[1])
        singles = re.findall(r"\b\d+\b", re.sub(r"'range': \[[^\]]*\]", "", match[1]))
        if str(port) in singles or any(int(low) <= port <= int(high) for low, high in ranges):
            return True
    return False


def analyze_infrastructure(
    *,
    target_id: str,
    repo_context: RepoContext,
    observations: Sequence[Observation],
    coverage: Sequence[Coverage],
    allowed_domains: Sequence[InspectionDomain] = (),
    expected_dns_answers: Optional[Mapping[str, Sequence[str]]] = None,
    sensitive_routes: Optional[Sequence[str]] = None,
    config_path: Optional[str] = None,
    dns_domain: Optional[str] = None,
) -> AnalysisResult:
    """Correlate scoped observations with declared repository intent."""
    allow_set = frozenset(allowed_domains)
    findings: list[Finding] = []
    limitations: list[str] = []
    gaps: list[str] = []
    followups: list[FollowupRequest] = []
    seen_followups: set[str] = set()
    used_refs: list[EvidenceRef] = []

    # Preserve only observations and evidence belonging strictly to target_id.
    scoped_obs: list[Observation] = []
    for obs in observations:
        if obs.target_id != target_id:
            limitations.append("foreign_observation_ignored")
            continue
        valid_refs = tuple(ref for ref in obs.evidence_refs if ref.target_id == target_id)
        if len(valid_refs) != len(obs.evidence_refs):
            limitations.append("foreign_evidence_ref_ignored")
        if not valid_refs:
            limitations.append("observation_without_valid_evidence_skipped")
            continue
        scoped_obs.append(obs.model_copy(update={"evidence_refs": valid_refs}))

    # Record coverage gaps honestly; never drop unavailable/incomplete domains.
    covered_domains: set[str] = set()
    fw_unavailable = False
    for cov in coverage:
        covered_domains.add(cov.domain)
        if cov.status != "completed":
            reason_txt = cov.reason or "No reason provided."
            gaps.append(f"Domain '{cov.domain}' ({cov.tool}) is {cov.status}: {reason_txt}")
            if cov.tool == "nft" and cov.status == "unavailable":
                fw_unavailable = True
    for domain in ALL_DOMAINS:
        if domain not in covered_domains:
            gaps.append(f"Domain '{domain}' has no coverage record; posture unknown.")

    # Partition observations by domain/shape.
    fw_obs: Optional[Observation] = None
    listeners: list[Observation] = []
    services: list[Observation] = []
    proxies: list[Observation] = []
    rate_limits: list[Observation] = []
    dns_obs_list: list[Observation] = []
    containers: list[Observation] = []

    for obs in scoped_obs:
        f = obs.facts
        if obs.domain == "network_ports":
            if "backend" in f:
                fw_obs = obs
            elif "port" in f and "bind_class" in f:
                listeners.append(obs)
        elif obs.domain == "os_services":
            if "unit" in f and ("user" in f or "no_new_privileges" in f or "protect_system" in f):
                services.append(obs)
        elif obs.domain == "reverse_proxy":
            proxies.append(obs)
        elif obs.domain == "rate_limiting":
            rate_limits.append(obs)
        elif obs.domain == "dns_domain":
            dns_obs_list.append(obs)
        elif obs.domain == "containers":
            containers.append(obs)

    fw_policy = fw_obs.facts.get("default_inbound_policy") if fw_obs else None
    fw_rules = (
        [str(r) for r in fw_obs.facts.get("rules_summary", [])]
        if fw_obs and isinstance(fw_obs.facts.get("rules_summary"), list)
        else []
    )
    # A cut rule list may hide the one that opens a port, so it cannot prove protection.
    fw_drops = fw_policy == "drop" and "firewall_rules_summary_truncated" not in fw_obs.limitations
    declared_ports = set(repo_context.declared_ports)
    proxied = {
        int(m[1]): obs
        for obs in proxies
        for forward in obs.facts.get("forwards") or ()
        if (m := re.fullmatch(r"(?:127\.[\d.]+|localhost|\[::1\]|0\.0\.0\.0):(\d{1,5})", str(forward.get("to"))))
    }
    sens_routes = tuple(sensitive_routes) if sensitive_routes is not None else _default_sensitive_routes(repo_context)

    def _emit(finding: Finding) -> None:
        findings.append(finding)
        used_refs.extend(finding.evidence_refs)

    # 1. Network & firewall correlation.
    for idx, obs in enumerate(listeners):
        port = obs.facts.get("port")
        bind_class = obs.facts.get("bind_class")
        bind_addr = obs.facts.get("bind_address", "unknown")
        owner_name = obs.facts.get("owner_name")
        if not isinstance(port, int):
            continue
        locator = f"{target_id}:{bind_addr}:{port}"
        is_ssh = port == 22 and owner_name in (None, "sshd")  # normal on a server: review, not alarm
        name = "SSH (port 22)" if is_ssh else f"Port {port}" + (f" ({owner_name})" if owner_name else "")
        risk = _port_risk(port, is_ssh)
        is_open = bind_class in ("wildcard", "public")
        fw_allows = fw_obs is not None and (
            fw_policy == "accept" or _firewall_allows_port(fw_rules, str(obs.facts.get("protocol")), port)
        )
        # Docker-published ports are forwarded, so the input policy does not cover them.
        fw_protects = fw_drops and not fw_allows and owner_name != "docker-proxy"
        if is_open and port in proxied and port not in (80, 443) and not fw_protects:
            refs = _dedupe_refs((*obs.evidence_refs, *proxied[port].evidence_refs, *(fw_obs.evidence_refs if fw_obs else ())))
            _emit(
                Finding(
                    id=f"find-{target_id}-proxy-bypass-{idx}",
                    category="proxy_bypass",
                    rule="PROXY-BYPASS-001",
                    title=f"Port {port} is served through the proxy but is also open directly",
                    description=f"The proxy forwards to local port {port}, which also listens on {bind_addr}.",
                    severity="medium",
                    confidence="high" if fw_allows else "low",
                    affected_resource=AffectedResource(kind="socket", locator=locator),
                    evidence_refs=refs,
                    status="confirmed" if fw_allows else "suspected",
                    impact="Direct connections skip the proxy's TLS, access rules and rate limits.",
                    remediation_direction=f"Bind the service on port {port} to 127.0.0.1 so only the proxy can reach it.",
                )
            )
        if bind_class == "loopback" and port in declared_ports:
            _emit(
                Finding(
                    id=f"find-{target_id}-net-obs-{idx}",
                    category="network_binding",
                    rule="NET-INTENDED-LOOPBACK-001",
                    title=f"Declared internal listener on loopback port {port}",
                    description="Service listens on loopback and matches declared repository intent.",
                    severity="info",
                    confidence="high",
                    affected_resource=AffectedResource(kind="socket", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="observed",
                    impact="No host-level external exposure indicated by bind address alone.",
                    remediation_direction="No remediation required unless intent changes.",
                )
            )
        elif is_open and port not in declared_ports and port not in (80, 443):
            if fw_allows:
                refs = _dedupe_refs((*obs.evidence_refs, *fw_obs.evidence_refs))
                _emit(
                    Finding(
                        id=f"find-{target_id}-net-exp-{idx}",
                        category="unexpected_wildcard_listener",
                        rule="NET-WILDCARD-EXPOSED-001",
                        title=f"{name} is open to outside connections" + (", which is risky" if is_ssh else ""),
                        description=(
                            f"Port {port} binds on {bind_addr} outside declared ports and host firewall "
                            f"policy ({fw_policy or 'rule match'}) permits inbound traffic."
                        ),
                        severity="medium" if is_ssh else "high",
                        confidence="high",
                        affected_resource=AffectedResource(kind="socket", locator=locator),
                        evidence_refs=refs,
                        status="suspected" if is_ssh else "confirmed",
                        impact=risk,
                        remediation_direction=(
                            "Allow only key-based login, turn off root login, and let only trusted addresses connect."
                            if is_ssh
                            else "If only this server needs it, bind it to 127.0.0.1. Otherwise let the firewall admit only trusted addresses."
                        ),
                    )
                )
                limitations.append("host_evidence_only_cloud_firewall_unknown")
            elif fw_protects:
                refs = _dedupe_refs((*obs.evidence_refs, *fw_obs.evidence_refs))
                _emit(
                    Finding(
                        id=f"find-{target_id}-net-fwdrop-{idx}",
                        category="network_binding",
                        rule="NET-WILDCARD-FW-DROP-001",
                        title=f"{name} is listening, but the firewall blocks it",
                        description=f"Port binds {bind_addr} but observed host nft input policy drops unmatched traffic.",
                        severity="low",
                        confidence="medium",
                        affected_resource=AffectedResource(kind="socket", locator=locator),
                        evidence_refs=refs,
                        status="observed",
                        impact=f"Safe while the firewall stays as it is. If that changes: {risk}",
                        remediation_direction="Consider binding explicitly to loopback if external access is unnecessary.",
                    )
                )
                limitations.append("host_evidence_only_cloud_firewall_unknown")
            else:
                owner_note = "owner unknown" if owner_name is None else f"owner={owner_name}"
                _emit(
                    Finding(
                        id=f"find-{target_id}-net-susp-{idx}",
                        category="unexpected_wildcard_listener",
                        rule="NET-WILDCARD-UNKNOWN-FW-002",
                        title=f"{name} may be open to outside connections" + (", which is risky" if is_ssh else ""),
                        description=(
                            f"Port {port} binds on {bind_addr} ({owner_note}) but host firewall state "
                            "is unavailable, incomplete or does not cover this listener."
                        ),
                        severity="low" if is_ssh else "medium",
                        confidence="low",
                        affected_resource=AffectedResource(kind="socket", locator=locator),
                        evidence_refs=obs.evidence_refs,
                        status="suspected",
                        impact=f"The firewall could not be confirmed. If the port is reachable: {risk}",
                        remediation_direction="Run the check again with sudo to read the firewall. If only this server needs the port, bind it to 127.0.0.1.",
                    )
                )
                limitations.append("host_evidence_only_cloud_firewall_unknown")
                if fw_obs is None and not fw_unavailable:
                    _add_followup(
                        followups,
                        seen_followups,
                        operation_id="firewall_summary",
                        args={},
                        reason=f"Verify host firewall policy for undeclared {bind_class} listener on port {port}.",
                        allowed_domains=allow_set,
                    )

    # 2. OS & services correlation.
    for idx, obs in enumerate(services):
        unit = str(obs.facts.get("unit", "unknown.service"))
        user = obs.facts.get("user")
        no_new_priv = obs.facts.get("no_new_privileges")
        protect_sys = obs.facts.get("protect_system")
        locator = f"{target_id}:systemd:{unit}"
        if user is None:
            _emit(
                Finding(
                    id=f"find-{target_id}-svc-unk-{idx}",
                    category="service_identity",
                    rule="OS-SERVICE-USER-UNKNOWN-001",
                    title=f"Service execution user unknown for {unit}",
                    description="Effective User property was empty or unavailable; privilege level not inferred.",
                    severity="info",
                    confidence="low",
                    affected_resource=AffectedResource(kind="service", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="observed",
                    impact="Cannot confirm least-privilege execution without effective user evidence.",
                    remediation_direction="Verify service unit User= and hardening directives manually.",
                )
            )
        elif user in ("root", "0"):
            if no_new_priv is False and protect_sys in (None, "no"):
                _emit(
                    Finding(
                        id=f"find-{target_id}-svc-root-{idx}",
                        category="excess_service_privilege",
                        rule="OS-SERVICE-ROOT-UNHARDENED-001",
                        title=f"Service {unit} runs as root without basic systemd hardening",
                        description="Observed User=root with NoNewPrivileges=no and ProtectSystem disabled or absent.",
                        severity="high",
                        confidence="high",
                        affected_resource=AffectedResource(kind="service", locator=locator),
                        evidence_refs=obs.evidence_refs,
                        status="confirmed",
                        impact="Compromise of the service process grants broad host privileges.",
                        remediation_direction="Run under a dedicated unprivileged user with NoNewPrivileges=yes and ProtectSystem=strict.",
                    )
                )
            else:
                _emit(
                    Finding(
                        id=f"find-{target_id}-svc-root-susp-{idx}",
                        category="excess_service_privilege",
                        rule="OS-SERVICE-ROOT-CHECK-002",
                        title=f"Service {unit} runs as root (review hardening justification)",
                        description="Observed User=root; hardening status is partial or requires operational justification.",
                        severity="medium",
                        confidence="medium",
                        affected_resource=AffectedResource(kind="service", locator=locator),
                        evidence_refs=obs.evidence_refs,
                        status="suspected",
                        impact="Elevated blast radius if the service is compromised.",
                        remediation_direction="Confirm whether root is required; otherwise migrate to an unprivileged account.",
                    )
                )

    # 3. Reverse-proxy correlation.
    for idx, obs in enumerate(proxies):
        cfg_path = str(obs.facts.get("config_path", "unknown"))
        includes_complete = obs.facts.get("includes_complete")
        tls_protocols = [str(p).lower() for p in obs.facts.get("tls_protocols", [])]
        routes = [str(r) for r in obs.facts.get("routes", [])]
        locator = f"{target_id}:proxy:{cfg_path}"

        if includes_complete is not True:
            _emit(
                Finding(
                    id=f"find-{target_id}-proxy-gap-{idx}",
                    category="proxy_visibility_gap",
                    rule="PROXY-INCLUDES-INCOMPLETE-001",
                    title="Reverse-proxy configuration includes are incomplete or unverified",
                    description="Effective routing, TLS, or header policy could not be completely assessed.",
                    severity="low",
                    confidence="low",
                    affected_resource=AffectedResource(kind="proxy_config", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="suspected",
                    impact="Misconfigurations inside unexpanded include files remain invisible.",
                    remediation_direction="Provide scoped read-only access to all included config files.",
                )
            )
            gaps.append(f"Proxy config '{cfg_path}' has incomplete include visibility.")

        weak_tls = sorted(p for p in tls_protocols if p in _WEAK_TLS_PROTOCOLS)
        if weak_tls:
            _emit(
                Finding(
                    id=f"find-{target_id}-proxy-tls-{idx}",
                    category="weak_tls_protocol",
                    rule="PROXY-WEAK-TLS-001",
                    title="Deprecated TLS/SSL protocol enabled on reverse proxy",
                    description=f"Observed weak protocol(s): {', '.join(weak_tls)}.",
                    severity="high",
                    confidence="high",
                    affected_resource=AffectedResource(kind="proxy_config", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="confirmed",
                    impact="Allows downgrade or weak cryptography against client connections.",
                    remediation_direction="Restrict ssl_protocols to TLSv1.2 and TLSv1.3 only.",
                )
            )

        exposed_internal = [r for r in routes if any(m in r.lower() for m in _INTERNAL_ROUTE_MARKERS)]
        if exposed_internal:
            status: Literal["confirmed", "suspected"] = "confirmed" if includes_complete is True else "suspected"
            conf: FindingConfidence = "medium" if includes_complete is True else "low"
            _emit(
                Finding(
                    id=f"find-{target_id}-proxy-int-{idx}",
                    category="internal_route_exposed",
                    rule="PROXY-INTERNAL-ROUTE-001",
                    title="Internal/operational route configured on reverse proxy",
                    description=f"Observed proxy route(s): {', '.join(exposed_internal)}.",
                    severity="high",
                    confidence=conf,
                    affected_resource=AffectedResource(kind="proxy_config", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status=status,
                    impact="Operational or metrics endpoints may expose sensitive internals if unauthenticated.",
                    remediation_direction="Restrict internal routes to loopback/private allowlists or remove from public proxy config.",
                )
            )

    # 4. Rate-limiting correlation.
    if proxies and not rate_limits and sens_routes and config_path is not None:
        _add_followup(
            followups,
            seen_followups,
            operation_id="rate_limit_policy",
            args={"config_path": config_path},
            reason="Sensitive routes declared in RepoContext; inspect scoped rate-limit policy.",
            allowed_domains=allow_set,
        )

    for idx, obs in enumerate(rate_limits):
        cfg_path = str(obs.facts.get("config_path", "unknown"))
        zones = obs.facts.get("zones", []) if isinstance(obs.facts.get("zones"), list) else []
        r_limits = obs.facts.get("route_limits", []) if isinstance(obs.facts.get("route_limits"), list) else []
        scope = obs.facts.get("scope")
        locator = f"{target_id}:rate_limit:{cfg_path}"
        uncovered = [
            route
            for route in sens_routes
            if not (scope == "global" and zones) and not _route_covered_by_limits(route, r_limits)
        ]
        if uncovered and not zones and not r_limits:
            _emit(
                Finding(
                    id=f"find-{target_id}-rl-miss-{idx}",
                    category="missing_rate_limit_policy",
                    rule="RL-NO-DIRECTIVE-001",
                    title="No proxy rate-limit directives observed for sensitive routes",
                    description=(
                        f"Routes {', '.join(uncovered)} lacked proxy-layer rate limits. "
                        "Application-level or upstream WAF limits were not verified."
                    ),
                    severity="medium",
                    confidence="low",
                    affected_resource=AffectedResource(kind="rate_limit_policy", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="suspected",
                    impact="Sensitive endpoints may be vulnerable to brute-force or abuse if no other layer enforces limits.",
                    remediation_direction="Confirm app/WAF rate limiting or configure route-scoped proxy rate limits.",
                )
            )
        elif not sens_routes and not zones and not r_limits:
            _emit(
                Finding(
                    id=f"find-{target_id}-rl-obs-{idx}",
                    category="rate_limit_policy",
                    rule="RL-NO-DIRECTIVE-OBSERVED-001",
                    title="No proxy rate-limit directives observed",
                    description="No sensitive routes declared; absence of proxy directives is informational only.",
                    severity="info",
                    confidence="low",
                    affected_resource=AffectedResource(kind="rate_limit_policy", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="observed",
                    impact="No risk established without endpoint exposure and abuse context.",
                    remediation_direction="Assess endpoint sensitivity before adding rate limits.",
                )
            )

    # 5. DNS correlation.
    if not dns_obs_list and dns_domain is not None:
        _add_followup(
            followups,
            seen_followups,
            operation_id="dns_records",
            args={"domain": dns_domain, "record_type": "A"},
            reason="Inspect scoped DNS answers against expected deployment intent.",
            allowed_domains=allow_set,
        )

    for idx, obs in enumerate(dns_obs_list):
        domain = str(obs.facts.get("domain", "unknown"))
        answers = [str(a) for a in obs.facts.get("answers", [])] if isinstance(obs.facts.get("answers"), list) else []
        dnssec = obs.facts.get("dnssec_status", "unknown")
        locator = f"{target_id}:dns:{domain}"
        if dnssec == "unknown":
            gaps.append(f"DNSSEC status is unknown for '{domain}'; authoritative check not performed.")
        if expected_dns_answers and domain in expected_dns_answers:
            expected_set = {str(a) for a in expected_dns_answers[domain]}
            unexpected = sorted(a for a in answers if a not in expected_set)
            if unexpected:
                _emit(
                    Finding(
                        id=f"find-{target_id}-dns-drift-{idx}",
                        category="unexpected_dns_record",
                        rule="DNS-UNEXPECTED-ANSWER-001",
                        title=f"Unexpected DNS answer(s) observed for {domain}",
                        description=f"Observed answer(s) {', '.join(unexpected)} differ from declared intent.",
                        severity="medium",
                        confidence="high",
                        affected_resource=AffectedResource(kind="dns_record", locator=locator),
                        evidence_refs=obs.evidence_refs,
                        status="confirmed",
                        impact="Traffic may route to stale or unintended infrastructure.",
                        remediation_direction="Verify authoritative DNS zone records and remove stale or unauthorized targets.",
                    )
                )
        if dnssec == "unsigned":
            _emit(
                Finding(
                    id=f"find-{target_id}-dns-unsigned-{idx}",
                    category="dnssec_unsigned",
                    rule="DNS-UNSIGNED-001",
                    title=f"DNSSEC appears unsigned for {domain}",
                    description="Observed record view reported unsigned DNSSEC status.",
                    severity="low",
                    confidence="medium",
                    affected_resource=AffectedResource(kind="dns_record", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="suspected",
                    impact="Reduced cryptographic assurance against DNS response spoofing where threat model requires DNSSEC.",
                    remediation_direction="Evaluate enabling DNSSEC signing at the authoritative DNS provider.",
                )
            )

    # 6. Container correlation.
    for idx, obs in enumerate(containers):
        cid = str(obs.facts.get("container_id", "unknown"))
        locator = f"{target_id}:container:{cid[:12]}"
        if obs.facts.get("privileged") is True:
            _emit(
                Finding(
                    id=f"find-{target_id}-ctr-priv-{idx}",
                    category="privileged_container",
                    rule="CTR-PRIVILEGED-001",
                    title=f"Container {cid[:12]} runs in privileged mode",
                    description="Restricted provider reported privileged=true on the container.",
                    severity="critical",
                    confidence="high",
                    affected_resource=AffectedResource(kind="container", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="confirmed",
                    impact="Container escapes and host compromise risk are sharply elevated.",
                    remediation_direction="Remove privileged mode and grant only minimal required capabilities.",
                )
            )
        caps = [str(c).upper() for c in obs.facts.get("cap_add", [])] if isinstance(obs.facts.get("cap_add"), list) else []
        bad_caps = sorted(c for c in caps if c in _DANGEROUS_CAPS)
        if bad_caps:
            _emit(
                Finding(
                    id=f"find-{target_id}-ctr-cap-{idx}",
                    category="excess_container_capability",
                    rule="CTR-CAP-ADD-001",
                    title=f"Container {cid[:12]} adds dangerous Linux capabilities",
                    description=f"Observed cap_add entries: {', '.join(bad_caps)}.",
                    severity="high",
                    confidence="high",
                    affected_resource=AffectedResource(kind="container", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="confirmed",
                    impact="Excess capabilities weaken container isolation and enable privilege escalation.",
                    remediation_direction="Drop ALL capabilities and add back only strictly required ones.",
                )
            )
        mounts = [str(m) for m in obs.facts.get("mount_targets", [])] if isinstance(obs.facts.get("mount_targets"), list) else []
        bad_mounts = sorted(m for m in mounts if m in _SENSITIVE_MOUNTS)
        if bad_mounts:
            _emit(
                Finding(
                    id=f"find-{target_id}-ctr-mnt-{idx}",
                    category="sensitive_container_mount",
                    rule="CTR-SENSITIVE-MOUNT-001",
                    title=f"Container {cid[:12]} mounts sensitive host interface target",
                    description=f"Observed sensitive mount destination(s): {', '.join(bad_mounts)}.",
                    severity="critical",
                    confidence="high",
                    affected_resource=AffectedResource(kind="container", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="confirmed",
                    impact="Exposing runtime sockets or core host paths enables container escape.",
                    remediation_direction="Remove sensitive mounts or replace with narrowly scoped read-only providers.",
                )
            )
        pub_ports = obs.facts.get("published_ports", []) if isinstance(obs.facts.get("published_ports"), list) else []
        for p_idx, entry in enumerate(pub_ports):
            if not isinstance(entry, Mapping):
                continue
            h_port = entry.get("host_port")
            b_class = entry.get("bind_class")
            if isinstance(h_port, int) and b_class == "wildcard" and h_port not in declared_ports and h_port not in (80, 443):
                _emit(
                    Finding(
                        id=f"find-{target_id}-ctr-port-{idx}-{p_idx}",
                        category="container_wildcard_port",
                        rule="CTR-WILDCARD-PORT-001",
                        title=f"Container {cid[:12]} publishes undeclared port {h_port} on wildcard",
                        description="Published port binds wildcard outside declared repository ports.",
                        severity="medium",
                        confidence="medium",
                        affected_resource=AffectedResource(kind="container", locator=f"{locator}:{h_port}"),
                        evidence_refs=obs.evidence_refs,
                        status="suspected",
                        impact="Container port forwarding may expose internal services bypassing host input rules.",
                        remediation_direction="Bind published port to 127.0.0.1 or remove unnecessary port publishing.",
                    )
                )
        user = obs.facts.get("user")
        if user in ("root", "0"):
            _emit(
                Finding(
                    id=f"find-{target_id}-ctr-root-{idx}",
                    category="container_runs_as_root",
                    rule="CTR-ROOT-USER-001",
                    title=f"Container {cid[:12]} configured to run as root",
                    description="Observed container user is root/0.",
                    severity="medium",
                    confidence="high",
                    affected_resource=AffectedResource(kind="container", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="suspected",
                    impact="Increases impact of application code execution inside the container.",
                    remediation_direction="Run container process as a dedicated non-root UID/GID.",
                )
            )
        elif user is None:
            _emit(
                Finding(
                    id=f"find-{target_id}-ctr-unk-{idx}",
                    category="container_identity",
                    rule="CTR-USER-UNKNOWN-001",
                    title=f"Container {cid[:12]} execution user unknown",
                    description="Provider omitted container user field; non-root status not assumed.",
                    severity="info",
                    confidence="low",
                    affected_resource=AffectedResource(kind="container", locator=locator),
                    evidence_refs=obs.evidence_refs,
                    status="observed",
                    impact="Cannot confirm least-privilege container user from available metadata.",
                    remediation_direction="Verify explicit non-root USER in container image or runtime spec.",
                )
            )

    return AnalysisResult(
        findings=tuple(findings),
        coverage=tuple(coverage),
        evidence_refs=_dedupe_refs(used_refs),
        limitations=tuple(dict.fromkeys(limitations)),
        inspection_requests=tuple(followups),
        gaps=tuple(dict.fromkeys(gaps)),
        needs_more_evidence=bool(followups),
    )


def load_intent_fixture(path: Optional[Path] = None) -> dict[str, Any]:
    """Load synthetic ``RepoContext`` intent fixtures for local inspection tests."""
    fixture_path = path or (Path(__file__).resolve().parent.parent / "fixtures" / "inspection" / "intent.json")
    return json.loads(fixture_path.read_text(encoding="utf-8"))
