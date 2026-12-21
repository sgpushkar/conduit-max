"""S04 · Scoped DNS record collector.

Routes ``dns_records`` through S02's ``BoundedExecutor`` (fixed ``dig`` argv, scoped to
``policy.scope.allowed_domains``). Drops out-of-scope owner records and blocks metadata,
link-local, or unspecified IP answers, surfacing explicit ``Coverage(status="incomplete")``
gaps without leaking filtered values or inferring DNSSEC validity from silence.
"""

from __future__ import annotations

import ipaddress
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
from inspection.policy import (
    ActorContext,
    AgentInput,
    Clock,
    Coverage,
    RequestBindingLedger,
    TargetRecord,
)
from inspection.redactor import redact_text

_AWS_IPV6_METADATA = ipaddress.ip_address("fd00:ec2::254")
_MAX_ANSWERS = 50


def _normalize_fqdn(name: str) -> str:
    return name.strip().rstrip(".").lower()


def _is_blocked_ip(rdata: str) -> bool:
    try:
        addr = ipaddress.ip_address(rdata.strip())
    except ValueError:
        return False
    check = addr.ipv4_mapped if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped else addr
    if check.is_link_local or check.is_unspecified or check.is_multicast:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr == _AWS_IPV6_METADATA:
        return True
    return False


def _parse_dig_lines(text: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        parts = line.split(None, 4)
        if len(parts) < 5:
            continue
        owner, ttl_raw, rr_class, rtype, rdata = parts
        if rr_class.upper() != "IN":
            continue
        try:
            ttl = int(ttl_raw)
        except ValueError:
            continue
        if ttl < 0:
            continue
        records.append(
            {
                "owner": _normalize_fqdn(owner),
                "ttl": ttl,
                "record_type": rtype.upper(),
                "rdata": rdata.strip(),
            }
        )
    return records


def collect_dns_records(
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
    """Collect scoped, sanitized DNS records for ``dns_records``."""
    exec_result = _execute_checked(
        executor,
        agent_input,
        target,
        actor,
        clock,
        expected_op_id="dns_records",
        ledger=ledger,
        ambient_env=ambient_env,
        cancellation_check=cancellation_check,
    )
    if exec_result.status != "completed":
        return _failure_collection(exec_result=exec_result, domain="dns_domain", tool="dig")

    assert target is not None
    requested_domain = _normalize_fqdn(str(agent_input.operation.args.get("domain", "")))
    requested_type = str(agent_input.operation.args.get("record_type", "")).upper()
    raw_text = exec_result.output_redacted or ""

    limitations: list[str] = ["resolver_view_only_authoritative_dns_unverified"]
    raw_records: list[dict[str, Any]] = []
    explicit_dnssec: Optional[str] = None

    if raw_text.strip().startswith("{"):
        try:
            obj = json.loads(raw_text)
        except json.JSONDecodeError:
            return CollectionResult(
                operation_id="dns_records",
                domain="dns_domain",
                coverage=Coverage(
                    domain="dns_domain",
                    tool="dig",
                    status="incomplete",
                    reason="Malformed JSON returned for dns_records.",
                ),
            )
        if not isinstance(obj, dict) or not isinstance(obj.get("records"), list):
            return CollectionResult(
                operation_id="dns_records",
                domain="dns_domain",
                coverage=Coverage(
                    domain="dns_domain",
                    tool="dig",
                    status="incomplete",
                    reason="Expected records array in DNS JSON payload.",
                ),
            )
        for item in obj["records"]:
            if not isinstance(item, dict):
                continue
            owner = item.get("owner")
            rtype = item.get("record_type")
            rdata = item.get("rdata")
            ttl = item.get("ttl")
            if (
                isinstance(owner, str)
                and isinstance(rtype, str)
                and isinstance(rdata, str)
                and isinstance(ttl, int)
                and not isinstance(ttl, bool)
                and ttl >= 0
            ):
                raw_records.append(
                    {
                        "owner": _normalize_fqdn(owner),
                        "ttl": ttl,
                        "record_type": rtype.upper(),
                        "rdata": rdata.strip(),
                    }
                )
        ds = obj.get("dnssec_status")
        if ds in ("signed", "unsigned", "unknown"):
            explicit_dnssec = ds
    else:
        raw_records = _parse_dig_lines(raw_text)

    answers: list[str] = []
    min_ttl: Optional[int] = None
    out_of_scope_filtered = 0
    blocked_ip_filtered = 0
    truncated = False
    txt_redacted = False
    saw_dnssec_rr = False

    for rec in raw_records:
        if rec["owner"] != requested_domain:
            out_of_scope_filtered += 1
            continue
        rtype = rec["record_type"]
        if rtype in ("DNSKEY", "DS"):
            saw_dnssec_rr = True
        if rtype != requested_type:
            continue
        rdata = rec["rdata"]
        if rtype in ("A", "AAAA") and _is_blocked_ip(rdata):
            blocked_ip_filtered += 1
            continue
        if rtype == "TXT":
            rdata, r_count = redact_text(rdata)
            if r_count > 0:
                txt_redacted = True
        elif rtype in ("CNAME", "MX", "NS"):
            rdata = rdata.rstrip(".")
        if len(answers) >= _MAX_ANSWERS:
            truncated = True
            continue
        answers.append(rdata)
        min_ttl = rec["ttl"] if min_ttl is None else min(min_ttl, rec["ttl"])

    if explicit_dnssec is not None:
        dnssec_status = explicit_dnssec
    elif saw_dnssec_rr:
        dnssec_status = "signed"
    else:
        dnssec_status = "unknown"
        limitations.append("dnssec_status_unknown_no_authoritative_check")

    gap_reasons: list[str] = []
    if out_of_scope_filtered > 0:
        limitations.append("out_of_scope_dns_records_filtered")
        gap_reasons.append(f"{out_of_scope_filtered} out-of-scope DNS record(s) filtered")
    if blocked_ip_filtered > 0:
        limitations.append("blocked_unapproved_dns_answer")
        gap_reasons.append(f"{blocked_ip_filtered} metadata/link-local/unspecified DNS answer(s) blocked")
    if truncated:
        limitations.append("dns_answers_truncated")
        gap_reasons.append(f"DNS answers capped at {_MAX_ANSWERS} entries")
    if txt_redacted or exec_result.redaction_count > 0:
        limitations.append("target_side_redaction_applied")
    if not answers and not gap_reasons:
        limitations.append("no_matching_dns_answers")

    raw_item: dict[str, Any] = {
        "domain": requested_domain,
        "record_type": requested_type,
        "answers": answers,
        "ttl": min_ttl,
        "dnssec_status": dnssec_status,
    }
    allowed = _effective_fields("dns_records", target)
    facts = _filter_and_scrub_facts(raw_item, allowed)
    lim_tuple = tuple(dict.fromkeys(limitations))
    ev = _make_evidence_ref(
        agent_input=agent_input,
        target_id=target.target_id,
        ref_id="dns_records",
        captured_at=clock.now(),
        excerpt=f"domain={requested_domain} type={requested_type} answers={len(answers)} dnssec={dnssec_status}",
        limitations=lim_tuple,
    )
    obs = Observation(
        id=f"obs-{agent_input.request_id}-dns_records",
        target_id=target.target_id,
        domain="dns_domain",
        summary=f"Scoped DNS {requested_type} lookup completed for {requested_domain} ({len(answers)} answer(s)).",
        facts=facts,
        evidence_refs=(ev,),
        limitations=lim_tuple,
    )
    if gap_reasons:
        cov = Coverage(
            domain="dns_domain",
            tool="dig",
            status="incomplete",
            inspected_count=len(answers),
            reason="; ".join(gap_reasons) + ".",
        )
    else:
        cov = Coverage(
            domain="dns_domain",
            tool="dig",
            status="completed",
            inspected_count=len(answers),
        )
    return CollectionResult(
        operation_id="dns_records",
        domain="dns_domain",
        observations=(obs,),
        evidence_refs=(ev,),
        coverage=cov,
    )
