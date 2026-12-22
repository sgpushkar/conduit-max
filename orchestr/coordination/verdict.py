"""P03 repository evidence gate. Inputs are trusted projections, never LLM verdicts alone."""
from typing import Literal

from pydantic import Field, model_validator

from .contracts import Candidate, Coverage, Id, Message, Record, UTC


class Requirements(Message):
    """Freeze before testing. Suite IDs name applicable behavioral checks."""

    finding_id: Id
    artifact_digest: Id
    base_sha: Id
    base_tree: Id
    candidate_tree: Id
    started_at: UTC
    ruleset_id: Id
    expected_files: int = Field(gt=0)
    suites: tuple[Id, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_checks(self):
        reserved = {"review", "requirements", "tree", "unexpected_required_check", "binding"}
        if (len(set(self.check_ids)) != len(self.check_ids)
                or any(":" in key or key in reserved for key in self.suites)):
            raise ValueError("duplicate or reserved suite ID")
        return self

    @property
    def check_ids(self) -> tuple[str, ...]:
        return ("integrity", "rescan", *self.suites)


class Execution(Record):
    """Raw runner facts tied to the check evidence, before status conversion."""

    check_id: Id
    evidence_id: Id
    exit_code: int | None
    tests_run: int | None = Field(None, ge=0)


class Results(Message):
    artifact_digest: Id
    tested_tree: Id
    patch_bytes: int = Field(ge=0)
    executions: tuple[Execution, ...]
    rescan: Coverage | None
    remaining_findings: tuple[Id, ...] | None
    finished_at: UTC


class Decision(Record):
    artifact_digest: Id
    executions: tuple[Execution, ...]
    outcome: Literal["verified", "unresolved", "changes_requested", "rejected"]
    blockers: tuple[str, ...]
    remaining_findings: tuple[Id, ...] = ()
    failed_suites: tuple[Id, ...] = ()


def evaluate(plan: Requirements, candidate: Candidate, results: Results) -> Decision:
    """Evaluate one finding against its frozen plan. This never authorizes publishing."""
    if (candidate.run_id != plan.run_id or results.run_id != plan.run_id
            or candidate.finding_id != plan.finding_id
            or candidate.artifact_digest != plan.artifact_digest
            or results.artifact_digest != plan.artifact_digest):
        return Decision(artifact_digest=plan.artifact_digest, executions=(),
                        outcome="unresolved", blockers=("binding",))
    if candidate.review.verdict != "approved":
        return Decision(artifact_digest=plan.artifact_digest, executions=(), outcome=candidate.review.verdict,
                        blockers=("review",))

    blockers = candidate.blockers()
    if set(candidate.required_check_ids) != set(plan.check_ids):
        blockers.append("requirements")
    if any(c.required and c.id not in plan.check_ids for c in candidate.checks):
        blockers.append("unexpected_required_check")
    if (not results.patch_bytes or plan.base_tree == plan.candidate_tree
            or results.tested_tree != plan.candidate_tree):
        blockers.append("tree")

    evidence_ids = set()
    failed_suites = []
    valid_rescan_failure = False
    for key in plan.check_ids:
        checks = [c for c in candidate.checks if c.id == key]
        runs = [r for r in results.executions if r.check_id == key]
        if len(checks) != 1 or len(runs) != 1:
            blockers.append(key)
            continue
        check, run = checks[0], runs[0]
        refs = check.evidence_refs
        sources = ("scanner", "tester") if key == "rescan" else ("tester",)
        ref_ids = {ref.id for ref in refs}
        if (len(ref_ids) != len(refs) or run.evidence_id not in ref_ids
                or ref_ids.intersection(evidence_ids)
                or any(ref.source_agent not in sources
                       or ref.artifact_digest != plan.artifact_digest
                       or ref.base_sha != plan.base_sha
                       or ref.target_id is not None
                       or not plan.started_at <= ref.captured_at <= results.finished_at
                       for ref in refs)):
            blockers.append(f"{key}:evidence")
        evidence_ids.update(ref_ids)
        if run.exit_code != 0:
            blockers.append(f"{key}:exit")
        if key in plan.suites and not run.tests_run:
            blockers.append(f"{key}:zero_tests")
        if check.required and check.applicable and check.status == "failed":
            if key == "rescan" and run.exit_code == 0:
                valid_rescan_failure = True
            if key in plan.suites and run.tests_run and run.exit_code == 1:
                failed_suites.append(key)

    scan = results.rescan
    if (scan is None or scan.domain != "sast" or scan.status != "completed"
            or scan.ruleset_id != plan.ruleset_id or scan.expected_count != plan.expected_files
            or scan.inspected_count != scan.expected_count or results.remaining_findings is None):
        blockers.append("rescan:coverage")
    elif results.remaining_findings:
        blockers.append("rescan:remaining")

    # Only a complete, attributable rescan may redirect the coder to residual findings.
    residual = ()
    if valid_rescan_failure and set(blockers) == {"rescan", "rescan:remaining"}:
        residual = results.remaining_findings
    retryable = {code for suite in failed_suites for code in (suite, f"{suite}:exit")}
    return Decision(artifact_digest=plan.artifact_digest, executions=results.executions,
                    outcome="unresolved" if blockers else "verified",
                    blockers=tuple(dict.fromkeys(blockers)), remaining_findings=residual,
                    failed_suites=tuple(failed_suites) if set(blockers) == retryable else ())
