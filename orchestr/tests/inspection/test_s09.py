"""S09 unit, export-gate, registry-isolation, and label-fixture tests."""

from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from inspection.analyzer import AffectedResource, Finding
from inspection.broker import AgentBroker
from inspection.enrollment import EnrollmentRegistry, compute_install_proof
from inspection.policy import (
    OPERATION_REGISTRY,
    ActorContext,
    AgentInput,
    Cancellation,
    EvidenceRef,
    FakeClock,
    Operation,
    Policy,
    PolicyScope,
    RepoContext,
    authorize_target_request,
)
from inspection.proposals import (
    HostProposal,
    ProposalExportError,
    assert_proposal_cannot_register,
    build_host_proposal,
    build_proposal_from_finding,
    compute_proposal_digest,
    export_host_proposals,
    load_labels_fixture,
    render_export_markdown,
)
from inspection.redactor import contains_secret

_NOW = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)


def _ev() -> EvidenceRef:
    return EvidenceRef(
        id="ev-s09-1",
        source_agent="infra_analyzer",
        source_type="command_output",
        ref_id="req-s09-1",
        captured_at=_NOW,
        excerpt_redacted="ssl_protocols TLSv1.0 TLSv1.2;",
        target_id="target-a",
    )


def _confirmed_finding() -> Finding:
    return Finding(
        id="find-proxy-tls-1",
        layer="infrastructure",
        category="weak_tls_protocol",
        rule="PROXY-WEAK-TLS-001",
        title="Deprecated TLSv1.0 enabled",
        description="Observed TLSv1.0 in complete reverse-proxy config.",
        severity="high",
        confidence="high",
        affected_resource=AffectedResource(kind="proxy_config", locator="target-a:proxy:/etc/nginx/sites-enabled/app.conf"),
        evidence_refs=(_ev(),),
        source_agent="infra_analyzer",
        status="confirmed",
        impact="Allows downgrade attacks.",
        remediation_direction="Restrict ssl_protocols to TLSv1.2 TLSv1.3.",
    )


def test_missing_rollback_prechecks_verification_evidence_and_safeguard_block_export() -> None:
    finding = _confirmed_finding()

    # Missing rollback blocks build/export.
    with pytest.raises(ProposalExportError) as exc_rb:
        build_proposal_from_finding(
            finding,
            proposal_id="prop-no-rollback",
            component="nginx",
            change_text="ssl_protocols TLSv1.2 TLSv1.3;",
            pre_checks=("Run nginx -t on staging copy.",),
            impact="Drops legacy TLSv1.0 clients.",
            risk="low",
            rollback=(),
            manual_verification=("Re-run read-only proxy_config_summary.",),
        )
    assert exc_rb.value.code == "missing_rollback"

    # Missing pre-checks blocks build/export.
    with pytest.raises(ProposalExportError) as exc_pc:
        build_host_proposal(
            proposal_id="prop-no-pre",
            finding_ids=(finding.id,),
            evidence_refs=(_ev(),),
            component="nginx",
            change_text="ssl_protocols TLSv1.2 TLSv1.3;",
            pre_checks=(),
            impact="Drops TLSv1.0.",
            risk="low",
            rollback=("Restore backed-up config and verify syntax.",),
            manual_verification=("Re-run proxy inspection.",),
        )
    assert exc_pc.value.code == "missing_pre_checks"

    # Missing manual verification blocks build/export.
    with pytest.raises(ProposalExportError) as exc_mv:
        build_host_proposal(
            proposal_id="prop-no-mv",
            finding_ids=(finding.id,),
            evidence_refs=(_ev(),),
            component="nginx",
            change_text="ssl_protocols TLSv1.2 TLSv1.3;",
            pre_checks=("Verify nginx -t.",),
            impact="Drops TLSv1.0.",
            risk="low",
            rollback=("Restore backup.",),
            manual_verification=(),
        )
    assert exc_mv.value.code == "missing_manual_verification"

    # Firewall proposal without SSH/control-channel safeguard is blocked.
    with pytest.raises(ProposalExportError) as exc_fw:
        build_host_proposal(
            proposal_id="prop-fw-unsafe",
            finding_ids=("find-net-1",),
            evidence_refs=(_ev(),),
            component="nftables firewall",
            change_text="drop all inbound tcp",
            pre_checks=("Check syntax with nft -c.",),
            impact="Restricts inbound traffic.",
            risk="high",
            rollback=("Restore previous nftables ruleset backup.",),
            manual_verification=("Verify only intended ports listen.",),
        )
    assert exc_fw.value.code == "missing_connectivity_safeguard"

    # Suspected or observed findings cannot generate host proposals.
    suspected = finding.model_copy(update={"status": "suspected"})
    with pytest.raises(ProposalExportError) as exc_sus:
        build_proposal_from_finding(
            suspected,
            proposal_id="prop-suspected",
            component="nginx",
            change_text="ssl_protocols TLSv1.2 TLSv1.3;",
            pre_checks=("Verify syntax.",),
            impact="Low.",
            risk="low",
            rollback=("Restore backup.",),
            manual_verification=("Re-inspect.",),
        )
    assert exc_sus.value.code == "only_confirmed_infra_eligible"


def test_export_never_implies_applied_or_verified_and_scrubs_secrets() -> None:
    fake_sk = "".join(("sk", "-", "ProposalCanarySecret123456"))
    prop = build_proposal_from_finding(
        _confirmed_finding(),
        proposal_id="prop-proxy-tls-1",
        component="nginx",
        change_text=f"ssl_protocols TLSv1.2 TLSv1.3; # token={fake_sk}",
        pre_checks=("Back up current config and validate with nginx -t.",),
        impact="Clients limited to TLS 1.2/1.3.",
        risk="low",
        rollback=("Restore backup config and validate with nginx -t.",),
        manual_verification=("Run proxy_config_summary and confirm only TLSv1.2/1.3.",),
    )
    assert prop.status == "proposed"
    assert prop.kind == "host_instruction"
    assert fake_sk not in prop.change_redacted
    assert not contains_secret(prop.model_dump_json())

    # Attempting applied or fixed_verified fails validation.
    with pytest.raises(ValidationError):
        HostProposal.model_validate({**prop.model_dump(mode="python"), "status": "applied"})
    with pytest.raises(ValidationError):
        HostProposal.model_validate({**prop.model_dump(mode="python"), "status": "fixed_verified"})

    # Digest changes when content changes and ignores status/artifact_digest fields.
    base_fields = prop.model_dump(mode="json", exclude_none=True)
    assert compute_proposal_digest(base_fields) == prop.artifact_digest
    assert compute_proposal_digest({**base_fields, "status": "anything"}) == prop.artifact_digest
    assert compute_proposal_digest({**base_fields, "impact": "Different impact"}) != prop.artifact_digest

    bundle = export_host_proposals("run-a", (prop,))
    wire = bundle.to_contract_dict()
    assert wire["export_only"] is True
    assert wire["applied"] is False
    assert wire["fixed_verified"] is False
    assert wire["host_status"] == "unchanged"
    assert "capabilities" not in wire
    assert fake_sk not in bundle.model_dump_json()

    md = render_export_markdown(bundle)
    assert "INERT EXPORT ONLY" in md
    assert "applied: false" in md
    assert "fixed_verified: false" in md
    assert fake_sk not in md


@pytest.mark.asyncio
async def test_proposal_cannot_enter_operation_registry_or_dispatch_through_broker() -> None:
    prop = build_proposal_from_finding(
        _confirmed_finding(),
        proposal_id="prop-inert-001",
        component="nginx",
        change_text="ssl_protocols TLSv1.2 TLSv1.3;",
        pre_checks=("Validate syntax.",),
        impact="Tightens TLS.",
        risk="low",
        rollback=("Restore previous config.",),
        manual_verification=("Verify via read-only proxy_config_summary.",),
    )
    assert_proposal_cannot_register(prop)

    # Colliding proposal ID matching an existing executable op is rejected.
    with pytest.raises(ProposalExportError) as exc_col:
        build_proposal_from_finding(
            _confirmed_finding(),
            proposal_id="os_info",
            component="nginx",
            change_text="ssl_protocols TLSv1.2 TLSv1.3;",
            pre_checks=("Validate syntax.",),
            impact="Tightens TLS.",
            risk="low",
            rollback=("Restore previous config.",),
            manual_verification=("Re-inspect.",),
        )
    assert exc_col.value.code == "proposal_registry_collision"

    # Submitting proposal.id as an Operation through policy & broker fails closed.
    clock = FakeClock("2026-12-22T00:00:00Z")
    enrollment = EnrollmentRegistry(clock)
    owner = ActorContext(actor_id="owner-a")
    scope = PolicyScope(domains=("reverse_proxy",), mode="read_only")
    issued = enrollment.register_target(
        owner,
        target_id="target-a",
        host_label="synthetic-web-01",
        scope=scope,
        consent_expires_at=clock.now() + timedelta(hours=1),
        capabilities=frozenset({"proxy_config_read"}),
    )
    enrollment.confirm_enrollment(owner, "target-a", expected_installation_id="inst-s09")
    proof = compute_install_proof("target-a", "inst-s09", issued.challenge_nonce)
    enrollment.complete_enrollment(
        target_id="target-a",
        enrollment_token=issued.enrollment_token,
        installation_id="inst-s09",
        install_proof=proof,
    )
    broker = AgentBroker(enrollment, clock)
    bad_input = AgentInput(
        run_id="run-a",
        agent_id="inspector",
        request_id="req-prop-exec",
        actor_id="owner-a",
        repo_context=RepoContext(repo_id="repo-a", ref="main", base_sha="9" * 40),
        target_id="target-a",
        operation=Operation(
            id=prop.id,
            args={},
            nonce="nonce-prop",
            expires_at=clock.now() + timedelta(seconds=30),
            policy_revision=1,
        ),
        policy=Policy(
            revision=1,
            scope=scope,
            max_attempts=1,
            max_inspection_steps=12,
            max_inspection_loops=3,
        ),
        deadline_at=clock.now() + timedelta(seconds=60),
        cancellation=Cancellation(requested=False, revision=0),
        attempt=1,
    )
    decision = authorize_target_request(bad_input, enrollment.get_target_record("target-a"), owner, clock)
    assert decision.allowed is False and decision.reason_code == "unknown_operation"
    assert (await broker.enqueue(bad_input, owner)).reason_code == "unknown_operation"
    assert prop.id not in OPERATION_REGISTRY

    # AST check: proposals.py must not import execution or network modules.
    proposals_path = Path(__file__).resolve().parent.parent / "inspection" / "proposals.py"
    tree = ast.parse(proposals_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint({"subprocess", "socket", "httpx", "urllib", "os", "shutil"})


def test_labels_fixture_has_nonempty_positive_negative_and_negative_verification_sets() -> None:
    labels = load_labels_fixture()
    pos = labels["positive"]
    neg = labels["negative"]
    amb = labels["ambiguous_unsupported"]
    nver = labels["negative_verification"]
    denom = labels["denominators"]

    assert len(pos) == denom["positive"] > 0
    assert len(neg) == denom["negative"] > 0
    assert len(amb) == denom["ambiguous_unsupported"] > 0
    assert len(nver) == denom["negative_verification"] > 0
    assert len(pos) + len(neg) + len(amb) + len(nver) == denom["total"]
    assert all(item["expected_status"] == "confirmed" for item in pos)
    assert all(item["expected_status"] in ("none", "observed") for item in neg)
    assert all(item["expected_status"] != "confirmed" for item in amb)
    assert any(item.get("expected_fixed_verified") is False for item in nver)
    assert any(item.get("expected_error_code") == "missing_rollback" for item in nver)
