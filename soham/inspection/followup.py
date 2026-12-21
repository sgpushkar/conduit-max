"""S08 · Follow-up deduplication and shared inspection step/loop budget tracker.

Pushkar owns LangGraph recursion limits and checkpointing; this helper enforces
normalized request deduplication and the shared remaining step/loop budget
(default 12 steps and 3 follow-up loops), counting invalid and duplicate attempts so
bounded investigation cannot spin.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from inspection.analyzer import FollowupRequest
from inspection.policy import (
    OPERATION_REGISTRY,
    NonEmptyStr,
    NonNegInt,
    Operation,
)

DEFAULT_MAX_INSPECTION_STEPS = 12
DEFAULT_MAX_INSPECTION_LOOPS = 3


def normalize_operation_key(operation: Operation) -> str:
    """Canonicalize ``(operation.id, args)`` for deterministic duplicate suppression."""
    op_id = operation.id.strip()
    args_obj = operation.args
    spec = OPERATION_REGISTRY.get(op_id)
    if spec is not None:
        try:
            validated = spec.args_model.model_validate(args_obj)
            args_obj = validated.model_dump(mode="json")
        except ValidationError:
            pass
    return json.dumps({"id": op_id, "args": args_obj}, sort_keys=True, separators=(",", ":"))


class BudgetDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: StrictBool
    reason_code: NonEmptyStr
    normalized_key: Optional[NonEmptyStr] = None
    steps_used: NonNegInt
    steps_remaining: NonNegInt
    loops_used: NonNegInt
    loops_remaining: NonNegInt


class FollowupBudget:
    """Per-run shared step/loop budget with normalized duplicate suppression."""

    def __init__(
        self,
        *,
        max_steps: int = DEFAULT_MAX_INSPECTION_STEPS,
        max_loops: int = DEFAULT_MAX_INSPECTION_LOOPS,
    ) -> None:
        if max_steps < 0 or max_loops < 0:
            raise ValueError("Budget limits must be nonnegative.")
        # Never exceed Release 1 ceiling even if a caller passes a larger number.
        self.max_steps = min(max_steps, DEFAULT_MAX_INSPECTION_STEPS)
        self.max_loops = min(max_loops, DEFAULT_MAX_INSPECTION_LOOPS)
        self.steps_used = 0
        self.loops_used = 0
        self.seen_keys: set[str] = set()
        self.limitations: list[str] = []

    def _snapshot(
        self, *, allowed: bool, reason_code: str, normalized_key: Optional[str] = None
    ) -> BudgetDecision:
        return BudgetDecision(
            allowed=allowed,
            reason_code=reason_code,
            normalized_key=normalized_key,
            steps_used=self.steps_used,
            steps_remaining=max(0, self.max_steps - self.steps_used),
            loops_used=self.loops_used,
            loops_remaining=max(0, self.max_loops - self.loops_used),
        )

    def _record_limitation(self, code: str) -> None:
        if code not in self.limitations:
            self.limitations.append(code)

    def try_consume_step(
        self,
        operation: Operation,
        *,
        now: datetime,
        deadline_at: datetime,
        cancelled: bool = False,
    ) -> BudgetDecision:
        """Consume one step attempt; counts invalid and duplicate selections."""
        if cancelled:
            self._record_limitation("inspection_stopped_cancelled")
            return self._snapshot(allowed=False, reason_code="cancelled")
        if now >= deadline_at:
            self._record_limitation("inspection_stopped_deadline_expired")
            return self._snapshot(allowed=False, reason_code="deadline_expired")
        if self.steps_used >= self.max_steps:
            self._record_limitation("inspection_step_budget_exhausted")
            return self._snapshot(allowed=False, reason_code="step_budget_exhausted")

        # Count every selection including invalid and duplicate requests.
        self.steps_used += 1
        key = normalize_operation_key(operation)
        if operation.id not in OPERATION_REGISTRY:
            self._record_limitation("invalid_followup_operation_counted")
            return self._snapshot(allowed=False, reason_code="invalid_operation", normalized_key=key)
        if key in self.seen_keys:
            self._record_limitation("duplicate_followup_suppressed")
            return self._snapshot(
                allowed=False, reason_code="duplicate_request_suppressed", normalized_key=key
            )

        self.seen_keys.add(key)
        return self._snapshot(allowed=True, reason_code="allowed", normalized_key=key)

    def try_enter_loop(
        self,
        *,
        now: datetime,
        deadline_at: datetime,
        cancelled: bool = False,
    ) -> BudgetDecision:
        """Consume one follow-up analysis loop iteration."""
        if cancelled:
            self._record_limitation("inspection_stopped_cancelled")
            return self._snapshot(allowed=False, reason_code="cancelled")
        if now >= deadline_at:
            self._record_limitation("inspection_stopped_deadline_expired")
            return self._snapshot(allowed=False, reason_code="deadline_expired")
        if self.loops_used >= self.max_loops:
            self._record_limitation("inspection_loop_budget_exhausted")
            return self._snapshot(allowed=False, reason_code="loop_budget_exhausted")

        self.loops_used += 1
        return self._snapshot(allowed=True, reason_code="allowed")

    def filter_followups(
        self,
        requests: Sequence[FollowupRequest],
    ) -> tuple[tuple[FollowupRequest, ...], tuple[str, ...]]:
        """Purely suppress duplicate or already-seen follow-ups without mutating state."""
        local_seen = set(self.seen_keys)
        accepted: list[FollowupRequest] = []
        suppressed: list[str] = []
        remaining_steps = max(0, self.max_steps - self.steps_used)
        remaining_loops = max(0, self.max_loops - self.loops_used)

        for req in requests:
            if remaining_loops <= 0:
                suppressed.append("inspection_loop_budget_exhausted")
                break
            if len(accepted) >= remaining_steps:
                suppressed.append("inspection_step_budget_exhausted")
                break
            if req.operation.id not in OPERATION_REGISTRY:
                suppressed.append(f"invalid_followup_operation:{req.operation.id}")
                continue
            key = normalize_operation_key(req.operation)
            if key in local_seen:
                suppressed.append("duplicate_followup_suppressed")
                continue
            local_seen.add(key)
            accepted.append(req)

        return tuple(accepted), tuple(dict.fromkeys(suppressed))
