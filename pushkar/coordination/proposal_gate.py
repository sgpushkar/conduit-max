"""Export-only host advice backed by accepted read-only observations."""
from .contracts import Id, Record
from .delivery import ProposalContent
from .evidence import Scope, mask_excerpt
from .state import Frame
from .target_port import Reply


class HostAdvice(Record):
    content: ProposalContent
    administration_preserved: bool
    control_plane_preserved: bool


def accepted(scope: Scope, frame: Frame, rows: tuple[Reply, ...]):
    if ([r.request.id for r in rows] != frame.requests or [r.pin for r in rows] != frame.reply_pins
            or len(set(frame.requests)) != len(rows)):
        raise ValueError("inspection history mismatch")
    refs = {}
    for row in rows:
        selection = row.request.selection
        if (selection.scope != scope or selection.pin != frame.target_pin
                or selection.binding != frame.binding):
            raise PermissionError("foreign inspection")
        for obs in row.observations:
            for ref in obs.evidence_refs:
                if (ref.ref_id != row.request.id or ref.target_id != selection.target_id
                        or ref.source_agent != "inspector" or ref.id in refs):
                    raise ValueError("invalid evidence")
                refs[ref.id] = ref
    return refs


def validate_advice(advice: tuple[HostAdvice, ...], findings: dict[Id, tuple[Id, ...]], refs):
    """Findings are confirmed by an independent analyzer, never inferred from advice."""
    if any(not ids or not set(ids) <= refs.keys() for ids in findings.values()):
        raise ValueError("unsupported finding")
    if len({a.content.id for a in advice}) != len(advice):
        raise ValueError("duplicate proposal")
    for item in advice:
        p = item.content
        if (p.kind != "host_instruction" or not item.administration_preserved
                or not item.control_plane_preserved or not p.rollback
                or not p.manual_verification or not p.pre_checks):
            raise ValueError("unsafe proposal")
        fields = (p.component, p.change_redacted, p.impact, p.risk,
                  *p.pre_checks, *p.rollback, *p.manual_verification)
        if any(not t.strip() or mask_excerpt(t) != t or len(t) > 2048 for t in fields):
            raise ValueError("unusable proposal text")
        if (not set(p.finding_ids) <= findings.keys()
                or {r.id for r in p.evidence_refs} != {i for f in p.finding_ids for i in findings[f]}
                or any(refs.get(r.id) != r for r in p.evidence_refs)):
            raise ValueError("unbound proposal")
    return tuple(a.content for a in advice)
