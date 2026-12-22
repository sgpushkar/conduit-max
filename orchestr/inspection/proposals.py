"""S09 · Inert, export-only host remediation advice (Contract 1.0.0 ``Proposal``).

Host proposals are strictly non-executable data for human review and export. Missing
rollback procedures, pre-checks, manual verification steps, evidence references, or
admin/control-plane safeguards on firewall/network changes block export. No proposal
can enter ``OPERATION_REGISTRY`` or imply ``applied`` / ``fixed_verified``.
"""

from __future__ import annotations

import hashlib
import html
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, model_validator

from inspection.analyzer import Finding
from inspection.policy import (
    OPERATION_REGISTRY,
    SCHEMA_VERSION,
    EvidenceRef,
    NonEmptyStr,
    OperationSpec,
)
from inspection.redactor import contains_secret, redact_text

_NETWORK_COMPONENT_KEYWORDS = ("firewall", "nft", "ufw", "iptables", "sshd", "network")
_SAFEGUARD_KEYWORDS = ("ssh", "control", "management", "admin", "preserve", "keep")


class ProposalExportError(ValueError):
    """Raised when a host proposal violates inertness, completeness, or digest gates."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message_redacted = message


def _canonical_proposal_payload(fields: Mapping[str, Any]) -> bytes:
    """Serialize ordered proposal content excluding mutable ``status`` and ``artifact_digest``."""
    excluded = {"status", "artifact_digest"}
    immutable = {key: value for key, value in fields.items() if key not in excluded}
    return json.dumps(immutable, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def compute_proposal_digest(fields: Mapping[str, Any]) -> str:
    """Compute canonical UTF-8 SHA-256 hex digest excluding ``status`` and ``artifact_digest``."""
    return hashlib.sha256(_canonical_proposal_payload(fields)).hexdigest()


class HostProposal(BaseModel):
    """Contract 1.0.0 inert ``host_instruction`` proposal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: NonEmptyStr
    kind: Literal["host_instruction"] = "host_instruction"
    finding_ids: tuple[NonEmptyStr, ...]
    evidence_refs: tuple[EvidenceRef, ...]
    component: NonEmptyStr
    change_redacted: NonEmptyStr
    pre_checks: tuple[NonEmptyStr, ...]
    impact: NonEmptyStr
    risk: NonEmptyStr
    rollback: tuple[NonEmptyStr, ...]
    manual_verification: tuple[NonEmptyStr, ...]
    status: Literal["proposed"] = "proposed"
    artifact_digest: NonEmptyStr

    @model_validator(mode="after")
    def _enforce_inert_proposal_invariants(self) -> HostProposal:
        if self.id in OPERATION_REGISTRY:
            raise ValueError("Proposal ID must not collide with any executable operation ID.")
        if not self.finding_ids:
            raise ValueError("Proposal requires at least one finding_id.")
        if not self.evidence_refs:
            raise ValueError("Proposal requires at least one evidence_ref.")
        if not self.pre_checks:
            raise ValueError("Proposal requires nonempty pre_checks.")
        if not self.rollback:
            raise ValueError("Proposal requires nonempty rollback steps; export blocked.")
        if not self.manual_verification:
            raise ValueError("Proposal requires nonempty manual_verification steps.")

        text_fields = (
            self.change_redacted,
            self.impact,
            self.risk,
            *self.pre_checks,
            *self.rollback,
            *self.manual_verification,
        )
        if any(contains_secret(val) for val in text_fields):
            raise ValueError("Proposal contains unredacted secret material.")

        expected_digest = compute_proposal_digest(self.model_dump(mode="json", exclude_none=True))
        if self.artifact_digest != expected_digest:
            raise ValueError("Proposal artifact_digest does not match canonical content.")
        return self

    def to_contract_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


class ProposalExportBundle(BaseModel):
    """Export-only wrapper making explicit that host advice is never applied or verified."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    run_id: NonEmptyStr
    export_only: Literal[True] = True
    applied: Literal[False] = False
    fixed_verified: Literal[False] = False
    host_status: Literal["unchanged"] = "unchanged"
    bundle_digest: NonEmptyStr
    proposals: tuple[HostProposal, ...]

    def to_contract_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


def _scrub_items(items: Sequence[str]) -> tuple[str, ...]:
    cleaned: list[str] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            continue
        scrubbed, _ = redact_text(item.strip())
        if scrubbed:
            cleaned.append(scrubbed)
    return tuple(cleaned)


def _has_connectivity_safeguard(component: str, pre_checks: Sequence[str], change_text: str) -> bool:
    low_comp = component.lower()
    if not any(kw in low_comp for kw in _NETWORK_COMPONENT_KEYWORDS):
        return True
    combined = " ".join((*pre_checks, change_text)).lower()
    return any(kw in combined for kw in _SAFEGUARD_KEYWORDS)


def build_host_proposal(
    *,
    proposal_id: str,
    finding_ids: Sequence[str],
    evidence_refs: Sequence[EvidenceRef],
    component: str,
    change_text: str,
    pre_checks: Sequence[str],
    impact: str,
    risk: str,
    rollback: Sequence[str],
    manual_verification: Sequence[str],
) -> HostProposal:
    """Validate, redact, digest, and construct an inert ``HostProposal``."""
    pid = proposal_id.strip()
    if not pid:
        raise ProposalExportError("invalid_proposal_id", "Proposal ID must be nonempty.")
    if pid in OPERATION_REGISTRY:
        raise ProposalExportError(
            "proposal_registry_collision",
            "Proposal ID cannot match an executable operation registry entry.",
        )

    clean_findings = tuple(f.strip() for f in finding_ids if isinstance(f, str) and f.strip())
    if not clean_findings:
        raise ProposalExportError("missing_findings", "Proposal must cite at least one finding.")
    clean_refs = tuple(evidence_refs)
    if not clean_refs:
        raise ProposalExportError("missing_evidence", "Proposal must cite valid evidence_refs.")

    clean_pre = _scrub_items(pre_checks)
    if not clean_pre:
        raise ProposalExportError("missing_pre_checks", "Proposal requires nonempty pre_checks.")

    clean_rollback = _scrub_items(rollback)
    if not clean_rollback:
        raise ProposalExportError("missing_rollback", "Missing rollback steps block export.")

    clean_verify = _scrub_items(manual_verification)
    if not clean_verify:
        raise ProposalExportError(
            "missing_manual_verification",
            "Proposal requires nonempty manual_verification steps.",
        )

    clean_change, _ = redact_text(change_text.strip())
    clean_impact, _ = redact_text(impact.strip())
    clean_risk, _ = redact_text(risk.strip())
    if not clean_change or not clean_impact or not clean_risk:
        raise ProposalExportError(
            "missing_proposal_details",
            "Proposal requires nonempty change, impact, and risk descriptions.",
        )

    if not _has_connectivity_safeguard(component, clean_pre, clean_change):
        raise ProposalExportError(
            "missing_connectivity_safeguard",
            "Firewall/network proposal must include an explicit SSH/control-channel safeguard.",
        )

    unsigned = {
        "id": pid,
        "kind": "host_instruction",
        "finding_ids": list(clean_findings),
        "evidence_refs": [ref.model_dump(mode="json", exclude_none=True) for ref in clean_refs],
        "component": component.strip(),
        "change_redacted": clean_change,
        "pre_checks": list(clean_pre),
        "impact": clean_impact,
        "risk": clean_risk,
        "rollback": list(clean_rollback),
        "manual_verification": list(clean_verify),
    }
    digest = compute_proposal_digest(unsigned)
    return HostProposal(
        id=pid,
        kind="host_instruction",
        finding_ids=clean_findings,
        evidence_refs=clean_refs,
        component=component.strip(),
        change_redacted=clean_change,
        pre_checks=clean_pre,
        impact=clean_impact,
        risk=clean_risk,
        rollback=clean_rollback,
        manual_verification=clean_verify,
        status="proposed",
        artifact_digest=digest,
    )


def build_proposal_from_finding(
    finding: Finding,
    *,
    proposal_id: str,
    component: str,
    change_text: str,
    pre_checks: Sequence[str],
    impact: str,
    risk: str,
    rollback: Sequence[str],
    manual_verification: Sequence[str],
) -> HostProposal:
    """Create inert host advice only from a confirmed infrastructure finding."""
    if finding.layer != "infrastructure" or finding.status != "confirmed":
        raise ProposalExportError(
            "only_confirmed_infra_eligible",
            "Host proposals may only be generated from confirmed infrastructure findings.",
        )
    return build_host_proposal(
        proposal_id=proposal_id,
        finding_ids=(finding.id,),
        evidence_refs=finding.evidence_refs,
        component=component,
        change_text=change_text,
        pre_checks=pre_checks,
        impact=impact,
        risk=risk,
        rollback=rollback,
        manual_verification=manual_verification,
    )


def assert_proposal_cannot_register(
    proposal: HostProposal,
    registry: Mapping[str, OperationSpec] = OPERATION_REGISTRY,
) -> None:
    """Assert that a proposal cannot be inserted into or matched by ``OPERATION_REGISTRY``."""
    if proposal.id in registry:
        raise ProposalExportError(
            "proposal_registry_collision",
            "Proposal ID collides with an executable operation registry entry.",
        )
    try:
        registry[proposal.id] = next(iter(registry.values()))  # type: ignore[index]
    except TypeError:
        return
    raise ProposalExportError(
        "registry_not_immutable",
        "Operation registry must remain immutable against proposal insertion.",
    )


def compute_bundle_digest(proposals: Sequence[HostProposal]) -> str:
    """Compute canonical digest across ordered proposal payloads excluding status/digest."""
    ordered = [
        {
            k: v
            for k, v in p.model_dump(mode="json", exclude_none=True).items()
            if k not in ("status", "artifact_digest")
        }
        for p in proposals
    ]
    raw = json.dumps(ordered, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def export_host_proposals(
    run_id: str,
    proposals: Sequence[HostProposal],
    *,
    registry: Mapping[str, OperationSpec] = OPERATION_REGISTRY,
) -> ProposalExportBundle:
    """Export validated inert proposals; never implies ``applied`` or ``fixed_verified``."""
    if not proposals:
        raise ProposalExportError("empty_proposals", "No host proposals provided for export.")
    seen_ids: set[str] = set()
    validated: list[HostProposal] = []
    for prop in proposals:
        if not prop.rollback:
            raise ProposalExportError("missing_rollback", "Missing rollback steps block export.")
        if prop.status != "proposed" or prop.kind != "host_instruction":
            raise ProposalExportError("invalid_status", "Host proposals must remain proposed/inert.")
        if prop.id in seen_ids:
            raise ProposalExportError("duplicate_proposal_id", "Duplicate proposal ID in export bundle.")
        assert_proposal_cannot_register(prop, registry=registry)
        expected = compute_proposal_digest(prop.model_dump(mode="json", exclude_none=True))
        if prop.artifact_digest != expected:
            raise ProposalExportError("digest_mismatch", "Proposal artifact_digest verification failed.")
        seen_ids.add(prop.id)
        validated.append(prop)

    return ProposalExportBundle(
        run_id=run_id,
        bundle_digest=compute_bundle_digest(validated),
        proposals=tuple(validated),
    )


def render_export_markdown(bundle: ProposalExportBundle) -> str:
    """Render escaped Markdown export explicitly marked inert/unapplied/unverified."""
    lines = [
        f"# CONDUIT Host Remediation Advice ({html.escape(bundle.run_id)})",
        "",
        "> **INERT EXPORT ONLY**: `applied: false`, `fixed_verified: false`, `host_status: unchanged`.",
        f"> Bundle digest: `{bundle.bundle_digest}`",
        "",
    ]
    for prop in bundle.proposals:
        lines.extend(
            [
                f"## {html.escape(prop.id)} · {html.escape(prop.component)}",
                f"- Status: `{prop.status}` (`export_only`)",
                f"- Digest: `{prop.artifact_digest}`",
                f"- Findings: {', '.join(html.escape(fid) for fid in prop.finding_ids)}",
                f"- Impact: {html.escape(prop.impact)}",
                f"- Risk: {html.escape(prop.risk)}",
                "",
                "### Proposed Configuration (Redacted)",
                "```text",
                html.escape(prop.change_redacted),
                "```",
                "",
                "### Pre-checks",
                *[f"- {html.escape(item)}" for item in prop.pre_checks],
                "",
                "### Rollback",
                *[f"- {html.escape(item)}" for item in prop.rollback],
                "",
                "### Manual Verification",
                *[f"- {html.escape(item)}" for item in prop.manual_verification],
                "",
            ]
        )
    return "\n".join(lines)


def load_labels_fixture(path: Optional[Path] = None) -> dict[str, Any]:
    """Load independent positive, negative, ambiguous, and negative-verification labels."""
    fixture_path = path or (Path(__file__).resolve().parent.parent / "fixtures" / "inspection" / "labels.json")
    return json.loads(fixture_path.read_text(encoding="utf-8"))
