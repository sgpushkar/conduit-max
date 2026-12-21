"""Trusted deterministic results remain independent of the model verdict."""
from .contracts import Check, Coverage, Record, Review
from .delivery import Proof
from .state import Frame
from .verdict import Requirements

REQUIRED = ("path", "secret", "syntax", "risky_change")


class Gate(Record):
    plan: Requirements
    attempt: int
    model: Review
    checks: tuple[Check, ...]

    def permits(self, frame: Frame, run_id: str, baseline: Coverage) -> bool:
        p = self.plan
        if (self.attempt != frame.attempt or p.run_id != run_id or p.base_sha != frame.base
                or p.artifact_digest != frame.digest or self.model.artifact_digest != frame.digest
                or p.finding_id not in self.model.finding_ids or self.model.verdict == "rejected"
                or baseline.ruleset_id != p.ruleset_id or baseline.expected_count != p.expected_files):
            return False
        if any(c.required and c.id not in REQUIRED for c in self.checks):
            return False
        seen = set()
        for key in REQUIRED:
            matches = [c for c in self.checks if c.id == key]
            if len(matches) != 1:
                return False
            c = matches[0]
            if (not c.required or not c.applicable or c.status != "passed" or not c.evidence_refs
                    or p.finding_id not in c.finding_ids or c.artifact_digest != frame.digest):
                return False
            for ref in c.evidence_refs:
                if (ref.id in seen or ref.target_id or ref.source_agent != "tester"
                        or ref.base_sha != frame.base or ref.artifact_digest != frame.digest
                        or ref.captured_at < p.started_at):
                    return False
                seen.add(ref.id)
        return True

    def matches(self, proof: Proof, baseline: Coverage) -> bool:
        scan = proof.results.rescan
        return (proof.plan == self.plan and proof.attempt == self.attempt
                and proof.candidate.review == self.model and scan is not None
                and (scan.tool, scan.version) == (baseline.tool, baseline.version)
                and all(r.captured_at <= proof.results.finished_at
                        for c in self.checks if c.required for r in c.evidence_refs))
