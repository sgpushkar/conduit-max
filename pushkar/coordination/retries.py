"""Bounded, append-only decision history for the future graph routing adapter."""
from dataclasses import dataclass
from typing import Literal

from .verdict import Decision, Execution


@dataclass(frozen=True)
class Attempt:
    number: int
    digest: str | None
    outcome: str
    feedback: tuple[str, ...]
    remaining: tuple[str, ...]
    executions: tuple[Execution, ...]


@dataclass(frozen=True)
class History:
    max_attempts: int
    attempts: tuple[Attempt, ...] = ()
    route: Literal["patch", "restore", "rejected", "unresolved", "awaiting_approval"] = "patch"
    reason: str = ""

    def __post_init__(self):
        if type(self.max_attempts) is not int or self.max_attempts < 1:
            raise ValueError("positive retry budget required")

    def generation_failed(self, reason: Literal["invalid_patch", "unavailable"]) -> "History":
        if reason not in ("invalid_patch", "unavailable"):
            raise ValueError("unknown generation failure")
        return self._append(None, reason, (reason,), (), ())

    def assessed(self, decision: Decision) -> "History":
        outcome = "suite_failed" if decision.failed_suites else decision.outcome
        return self._append(decision.artifact_digest, outcome, decision.blockers,
                            decision.remaining_findings, decision.executions)

    def restored(self, *, expected_tree: str, actual_tree: str) -> "History":
        if self.route != "restore":
            raise ValueError("no restoration pending")
        if not expected_tree.strip() or expected_tree != actual_tree:
            return History(self.max_attempts, self.attempts, "unresolved", "restore_failed")
        return History(self.max_attempts, self.attempts)

    def _append(self, digest: str | None, outcome: str, feedback: tuple[str, ...],
                remaining: tuple[str, ...], executions: tuple[Execution, ...]) -> "History":
        if self.route != "patch" or len(self.attempts) >= self.max_attempts:
            raise ValueError("attempt not permitted")
        record = Attempt(len(self.attempts) + 1, digest, outcome, feedback, remaining, executions)
        attempts = self.attempts + (record,)
        if outcome == "rejected":
            return History(self.max_attempts, attempts, "rejected", "review")
        if outcome == "verified" and not feedback and not remaining:
            return History(self.max_attempts, attempts, "awaiting_approval")
        if len(attempts) == self.max_attempts:
            return History(self.max_attempts, attempts, "unresolved", "budget_exhausted")
        if any((old.digest, old.outcome, old.feedback, old.remaining)
               == (digest, outcome, feedback, remaining) for old in self.attempts):
            return History(self.max_attempts, attempts, "unresolved", "no_progress")
        if remaining:
            return History(self.max_attempts, attempts, "patch", "residual_findings")
        if outcome in ("invalid_patch", "changes_requested", "suite_failed"):
            return History(self.max_attempts, attempts, "restore", outcome)
        return History(self.max_attempts, attempts, "unresolved", "insufficient_evidence")
