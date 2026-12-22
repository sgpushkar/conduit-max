"""S07 unit and correlation-matrix tests across all six infrastructure domains."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from inspection.analyzer import (
    AffectedResource,
    Finding,
    analyze_infrastructure,
    load_intent_fixture,
)
from inspection.host import Observation
from inspection.policy import Coverage, EvidenceRef, RepoContext

_NOW = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)


def _ev(ref_id: str, *, target_id: str = "target-a", excerpt: str = "redacted") -> EvidenceRef:
    return EvidenceRef(
        id=f"ev-{ref_id}",
        source_agent="inspector",
        source_type="command_output",
        ref_id=ref_id,
        captured_at=_NOW,
        excerpt_redacted=excerpt,
        target_id=target_id,
    )


def _obs(
    obs_id: str,
    domain: str,
    facts: dict[str, Any],
    *,
    target_id: str = "target-a",
) -> Observation:
    return Observation(
        id=f"obs-{obs_id}",
        target_id=target_id,
        domain=domain,  # type: ignore[arg-type]
        summary=f"Synthetic {domain} observation.",
        facts=facts,
        evidence_refs=(_ev(obs_id, target_id=target_id),),
    )


def _full_completed_coverage() -> tuple[Coverage, ...]:
    return (
        Coverage(domain="os_services", tool="systemctl", status="completed", inspected_count=1),
        Coverage(domain="network_ports", tool="ss", status="completed", inspected_count=1),
        Coverage(domain="network_ports", tool="nft", status="completed", inspected_count=1),
        Coverage(domain="reverse_proxy", tool="proxy_config_reader", status="completed", inspected_count=1),
        Coverage(domain="rate_limiting", tool="rate_limit_reader", status="completed", inspected_count=1),
        Coverage(domain="dns_domain", tool="dig", status="completed", inspected_count=1),
        Coverage(domain="containers", tool="container_inventory_provider", status="completed", inspected_count=1),
    )


def test_finding_requires_evidence_refs_for_suspected_or_confirmed() -> None:
    with pytest.raises(ValidationError):
        Finding(
            id="f-bad",
            category="network_binding",
            rule="NET-TEST",
            title="No evidence",
            description="Should fail validation.",
            severity="high",
            confidence="high",
            affected_resource=AffectedResource(kind="socket", locator="target-a:0.0.0.0:6379"),
            evidence_refs=(),
            status="confirmed",
            impact="Unknown.",
            remediation_direction="Provide evidence.",
        )


def test_benign_fixture_produces_no_suspected_or_confirmed_findings() -> None:
    scenario = load_intent_fixture()["scenarios"]["benign"]
    repo = RepoContext.model_validate(scenario["repo_context"])
    observations = (
        _obs("port-lo", "network_ports", {"protocol": "tcp", "bind_address": "127.0.0.1", "bind_class": "loopback", "port": 8000, "owner_name": "uvicorn"}),
        _obs("fw-drop", "network_ports", {"backend": "nftables", "default_inbound_policy": "drop", "rules_summary": ["tcp.dport=443 accept"]}),
        _obs("svc-ok", "os_services", {"unit": "app.service", "user": "appuser", "no_new_privileges": True, "protect_system": "strict"}),
        _obs("proxy-ok", "reverse_proxy", {"config_path": "/etc/nginx/sites-enabled/app.conf", "includes_complete": True, "tls_protocols": ["TLSv1.2", "TLSv1.3"], "routes": ["/health", "/api/items"]}),
        _obs("rl-ok", "rate_limiting", {"config_path": "/etc/nginx/sites-enabled/app.conf", "zones": [{"zone": "api", "rate": "10r/s"}], "route_limits": [{"route": "/api/items", "zone": "api"}], "scope": "route"}),
        _obs("dns-ok", "dns_domain", {"domain": "app.example.test", "record_type": "A", "answers": ["93.184.216.34"], "dnssec_status": "signed"}),
        _obs("ctr-ok", "containers", {"container_id": "abcdef012345", "user": "appuser", "privileged": False, "cap_add": [], "mount_targets": ["/app/data"], "published_ports": [{"container_port": 8000, "host_port": 8000, "bind_class": "loopback"}]}),
    )
    res = analyze_infrastructure(
        target_id="target-a",
        repo_context=repo,
        observations=observations,
        coverage=_full_completed_coverage(),
        expected_dns_answers=scenario["expected_dns_answers"],
        sensitive_routes=scenario["sensitive_routes"],
    )
    assert all(f.status == "observed" for f in res.findings)
    assert res.needs_more_evidence is False
    assert "capabilities" not in res.to_contract_dict()


def test_ambiguous_fixture_stays_observed_or_suspected_with_gaps_and_followups() -> None:
    scenario = load_intent_fixture()["scenarios"]["ambiguous"]
    repo = RepoContext.model_validate(scenario["repo_context"])
    observations = (
        _obs("port-unk", "network_ports", {"protocol": "tcp", "bind_address": "0.0.0.0", "bind_class": "wildcard", "port": 6379, "owner_name": None}),
        _obs("svc-unk", "os_services", {"unit": "app.service", "user": None, "no_new_privileges": None, "protect_system": None}),
        _obs("proxy-inc", "reverse_proxy", {"config_path": "/etc/nginx/sites-enabled/app.conf", "includes_complete": False, "tls_protocols": ["TLSv1.3"], "routes": ["/auth/login"]}),
        _obs("dns-unk", "dns_domain", {"domain": "app.example.test", "record_type": "A", "answers": ["93.184.216.34"], "dnssec_status": "unknown"}),
    )
    cov = (
        Coverage(domain="os_services", tool="systemctl", status="completed", inspected_count=1),
        Coverage(domain="network_ports", tool="ss", status="completed", inspected_count=1),
        Coverage(domain="reverse_proxy", tool="proxy_config_reader", status="incomplete", reason="Includes unresolved."),
        Coverage(domain="dns_domain", tool="dig", status="completed", inspected_count=1),
        Coverage(domain="containers", tool="container_inventory_provider", status="unavailable", reason="No restricted provider."),
    )
    res = analyze_infrastructure(
        target_id="target-a",
        repo_context=repo,
        observations=observations,
        coverage=cov,
        allowed_domains=("network_ports", "rate_limiting"),
        expected_dns_answers=scenario["expected_dns_answers"],
        sensitive_routes=scenario["sensitive_routes"],
        config_path="/etc/nginx/sites-enabled/app.conf",
    )
    assert all(f.status in ("observed", "suspected") for f in res.findings)
    assert not any(f.status == "confirmed" for f in res.findings)
    assert any(c.domain == "containers" and c.status == "unavailable" for c in res.coverage)
    assert any("containers" in g for g in res.gaps)
    assert any("DNSSEC status is unknown" in g for g in res.gaps)
    assert res.needs_more_evidence is True
    followup_ids = {req.operation.id for req in res.inspection_requests}
    assert followup_ids == {"firewall_summary", "rate_limit_policy"}


def test_confirmed_items_cite_valid_evidence_distinct_confidence_and_drop_foreign_refs() -> None:
    scenario = load_intent_fixture()["scenarios"]["risky_six_domain"]
    repo = RepoContext.model_validate(scenario["repo_context"])
    observations = (
        _obs("port-redis", "network_ports", {"protocol": "tcp", "bind_address": "0.0.0.0", "bind_class": "wildcard", "port": 6379, "owner_name": "redis"}),
        _obs("fw-accept", "network_ports", {"backend": "nftables", "default_inbound_policy": "accept", "rules_summary": ["tcp.dport=6379 accept"]}),
        _obs("svc-root", "os_services", {"unit": "app.service", "user": "root", "no_new_privileges": False, "protect_system": "no"}),
        _obs("proxy-bad", "reverse_proxy", {"config_path": "/etc/nginx/sites-enabled/app.conf", "includes_complete": True, "tls_protocols": ["TLSv1.0", "TLSv1.2"], "routes": ["/internal/metrics"]}),
        _obs("rl-none", "rate_limiting", {"config_path": "/etc/nginx/sites-enabled/app.conf", "zones": [], "route_limits": [], "scope": "none"}),
        _obs("dns-drift", "dns_domain", {"domain": "app.example.test", "record_type": "A", "answers": ["93.184.216.99"], "dnssec_status": "signed"}),
        _obs("ctr-bad", "containers", {"container_id": "abcdef012345", "user": "root", "privileged": True, "cap_add": ["SYS_ADMIN"], "mount_targets": ["/var/run/docker.sock"], "published_ports": [{"container_port": 6379, "host_port": 6379, "bind_class": "wildcard"}]}),
        # Foreign target observation must be ignored.
        _obs("foreign-priv", "containers", {"container_id": "999999999999", "privileged": True}, target_id="target-b"),
    )
    res = analyze_infrastructure(
        target_id="target-a",
        repo_context=repo,
        observations=observations,
        coverage=_full_completed_coverage(),
        expected_dns_answers=scenario["expected_dns_answers"],
        sensitive_routes=scenario["sensitive_routes"],
    )
    valid_ev_ids = {ev.id for o in observations if o.target_id == "target-a" for ev in o.evidence_refs}
    confirmed = [f for f in res.findings if f.status == "confirmed"]
    confirmed_rules = {f.rule for f in confirmed}
    assert {
        "NET-WILDCARD-EXPOSED-001",
        "OS-SERVICE-ROOT-UNHARDENED-001",
        "PROXY-WEAK-TLS-001",
        "PROXY-INTERNAL-ROUTE-001",
        "DNS-UNEXPECTED-ANSWER-001",
        "CTR-PRIVILEGED-001",
        "CTR-CAP-ADD-001",
        "CTR-SENSITIVE-MOUNT-001",
    }.issubset(confirmed_rules)

    # Every finding cites only valid target-a evidence refs; foreign observation dropped.
    assert "foreign_observation_ignored" in res.limitations
    assert "999999999999" not in res.model_dump_json()
    for finding in confirmed:
        assert finding.evidence_refs
        assert all(ref.id in valid_ev_ids for ref in finding.evidence_refs)

    # Severity and confidence are independent (e.g., high/medium and medium/high both occur).
    pairs = {(f.severity, f.confidence) for f in res.findings}
    assert ("high", "medium") in pairs
    assert ("medium", "high") in pairs

    # Missing proxy rate-limit directive stays suspected (not confirmed).
    rl_finding = next(f for f in res.findings if f.rule == "RL-NO-DIRECTIVE-001")
    assert rl_finding.status == "suspected"
    assert rl_finding.severity == "medium" and rl_finding.confidence == "low"
