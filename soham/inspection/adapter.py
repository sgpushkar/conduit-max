"""S08 · Thin Contract 1.0.0 graph-port adapters for ``inspector`` and ``infra_analyzer``.

Pushkar owns LangGraph orchestration, recursion, and production wiring. These adapters
emit Contract 1.0.0 ``AgentOutput`` records (no ``capabilities`` field on wire), enforce
``FollowupBudget``, honor cancellation/deadline/code-only bypass, and route target calls
strictly through ``AgentBroker``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Optional

from inspection.analyzer import analyze_infrastructure
from inspection.broker import AgentBroker
from inspection.followup import FollowupBudget
from inspection.host import Observation
from inspection.leases import OperationLease
from inspection.policy import (
    OPERATION_REGISTRY,
    ActorContext,
    AgentError,
    AgentInput,
    AgentOutput,
    Clock,
    Coverage,
    EvidenceRef,
    ExecutionMeta,
    InspectionDomain,
)
from inspection.redactor import redact_error_message, redact_text

ADAPTER_VERSION = "soham-s08-adapter-0.1.0"
_DISCONNECT_CODES = frozenset({"target_offline", "target_revoked", "consent_expired", "not_enrolled"})


def _exec_meta(attempt: int, started_at: datetime, ended_at: datetime) -> ExecutionMeta:
    duration_ms = int(max(0.0, (ended_at - started_at).total_seconds() * 1000))
    return ExecutionMeta(
        attempt=attempt,
        started_at=started_at,
        ended_at=ended_at,
        duration_ms=duration_ms,
        agent_version=ADAPTER_VERSION,
    )


def _agent_error(agent_input: AgentInput, code: str, message: str) -> AgentError:
    return AgentError(
        code=code,
        message_redacted=redact_error_message(message),
        retryable=False,
        agent_id=agent_input.agent_id,
        request_id=agent_input.request_id,
    )


class InspectionPortAdapter:
    """Adapter exposing ``inspector`` and ``infra_analyzer`` Contract 1.0.0 node results."""

    def __init__(self, broker: AgentBroker, clock: Clock) -> None:
        self._broker = broker
        self._clock = clock

    async def run_inspector_step(
        self,
        agent_input: AgentInput,
        actor: ActorContext,
        budget: FollowupBudget,
        *,
        machine_credential: Optional[str] = None,
        executor_fn: Optional[Callable[[OperationLease], Optional[tuple[Optional[dict[str, Any]], Optional[str]]]]] = None,
    ) -> AgentOutput:
        """Execute one bounded, authorized target inspection step via ``AgentBroker``."""
        started_at = self._clock.now()

        # Code-only runs emit zero target calls and zero broker operations.
        if agent_input.target_id is None:
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="inspector",
                status="skipped",
                coverage=(
                    Coverage(
                        domain="network_ports",
                        tool="inspector_port",
                        status="skipped",
                        reason="No target_id selected; code-only run skips target inspection.",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        spec = OPERATION_REGISTRY.get(agent_input.operation.id)
        domain: InspectionDomain = spec.domain if spec is not None else "network_ports"
        cancelled = agent_input.cancellation.requested or self._broker.is_run_cancelled(
            agent_input.run_id
        )

        budget_decision = budget.try_consume_step(
            agent_input.operation,
            now=self._clock.now(),
            deadline_at=agent_input.deadline_at,
            cancelled=cancelled,
        )
        if not budget_decision.allowed:
            status = "cancelled" if budget_decision.reason_code == "cancelled" else "incomplete"
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="inspector",
                status=status,
                coverage=(
                    Coverage(
                        domain=domain,
                        tool="inspector_port",
                        status="skipped" if status == "cancelled" else "incomplete",
                        reason=f"Inspection stopped before dispatch: {budget_decision.reason_code}.",
                    ),
                ),
                errors=(
                    _agent_error(
                        agent_input,
                        budget_decision.reason_code,
                        f"Follow-up blocked by budget/policy gate ({budget_decision.reason_code}).",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        enq = await self._broker.enqueue(agent_input, actor)
        if not enq.ok:
            cov_status = "unavailable" if enq.reason_code in _DISCONNECT_CODES else "skipped"
            out_status = "unavailable" if enq.reason_code in _DISCONNECT_CODES else "failed"
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="inspector",
                status=out_status,
                coverage=(
                    Coverage(
                        domain=domain,
                        tool="agent_broker",
                        status=cov_status,
                        reason=f"Broker refused dispatch: {enq.reason_code}.",
                    ),
                ),
                errors=(
                    _agent_error(
                        agent_input,
                        enq.reason_code,
                        f"Target inspection dispatch refused ({enq.reason_code}).",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        if not machine_credential:
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="inspector",
                status="unavailable",
                coverage=(
                    Coverage(
                        domain=domain,
                        tool="agent_broker",
                        status="unavailable",
                        reason="Target agent credential unavailable; cannot claim lease.",
                    ),
                ),
                errors=(
                    _agent_error(
                        agent_input,
                        "agent_unreachable",
                        "No active machine session available to claim queued inspection.",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        claim = await self._broker.claim_next(agent_input.target_id, machine_credential)
        if not claim.ok or claim.lease is None or claim.claim_token is None:
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="inspector",
                status="unavailable",
                coverage=(
                    Coverage(
                        domain=domain,
                        tool="agent_broker",
                        status="unavailable",
                        reason=f"Target failed to claim inspection: {claim.reason_code}.",
                    ),
                ),
                errors=(
                    _agent_error(
                        agent_input,
                        claim.reason_code,
                        f"Target claim denied or offline ({claim.reason_code}).",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        if executor_fn is None:
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="inspector",
                status="unavailable",
                coverage=(
                    Coverage(
                        domain=domain,
                        tool="agent_broker",
                        status="unavailable",
                        reason="No target runner callback provided.",
                    ),
                ),
                errors=(
                    _agent_error(agent_input, "runner_missing", "Target runner unavailable."),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        raw_outcome = executor_fn(claim.lease)
        if raw_outcome is None:
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="inspector",
                status="incomplete",
                coverage=(
                    Coverage(
                        domain=domain,
                        tool="agent_broker",
                        status="incomplete",
                        reason="Target disconnected before returning observation.",
                    ),
                ),
                errors=(
                    _agent_error(
                        agent_input,
                        "target_disconnected",
                        "Target disconnected during execution; no observation recorded.",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        data, output_text = raw_outcome
        accepted = await self._broker.submit_result(
            agent_input.target_id,
            machine_credential,
            lease_id=claim.lease.lease_id,
            claim_token=claim.claim_token,
            data=data,
            output_text=output_text,
        )
        if not accepted.ok or not accepted.accepted or accepted.result is None:
            out_status = (
                "cancelled"
                if "cancelled" in accepted.reason_code
                else ("unavailable" if accepted.reason_code in _DISCONNECT_CODES else "incomplete")
            )
            cov_status = "unavailable" if out_status == "unavailable" else "incomplete"
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="inspector",
                status=out_status,
                coverage=(
                    Coverage(
                        domain=domain,
                        tool="agent_broker",
                        status=cov_status,
                        reason=f"Result rejected/discarded at broker return: {accepted.reason_code}.",
                    ),
                ),
                errors=(
                    _agent_error(
                        agent_input,
                        accepted.reason_code,
                        f"Observation discarded ({accepted.reason_code}).",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        rec = accepted.result
        lims: list[str] = []
        if rec.redaction_count > 0:
            lims.append("target_side_redaction_applied")
        lim_tuple = tuple(lims)
        excerpt_raw = rec.output_redacted or f"{rec.operation_id} facts={sorted((rec.data_redacted or {}).keys())}"
        excerpt_clean, _ = redact_text(excerpt_raw)
        ev = EvidenceRef(
            id=f"ev-{rec.request_id}-{rec.operation_id}",
            source_agent="inspector",
            source_type="command_output",
            ref_id=rec.request_id,
            captured_at=rec.completed_at,
            excerpt_redacted=excerpt_clean[:240],
            limitations=lim_tuple,
            target_id=rec.target_id,
            base_sha=agent_input.repo_context.base_sha,
        )
        obs = Observation(
            id=f"obs-{rec.request_id}-{rec.operation_id}",
            target_id=rec.target_id,
            domain=domain,
            summary=f"Masked {rec.operation_id} observation collected from {rec.target_id}.",
            facts=rec.data_redacted or {},
            evidence_refs=(ev,),
            limitations=lim_tuple,
        )
        return AgentOutput(
            run_id=agent_input.run_id,
            request_id=agent_input.request_id,
            agent_id="inspector",
            status="completed",
            findings=(),
            evidence_refs=(ev,),
            coverage=(
                Coverage(
                    domain=domain,
                    tool="agent_broker",
                    status="completed",
                    inspected_count=1,
                ),
            ),
            errors=(),
            warnings=(),
            execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            observations=(obs.model_dump(mode="json", exclude_none=True),),
        )

    def run_infra_analyzer(
        self,
        agent_input: AgentInput,
        budget: FollowupBudget,
        *,
        observations: Sequence[Observation],
        coverage: Sequence[Coverage],
        expected_dns_answers: Optional[Mapping[str, Sequence[str]]] = None,
        sensitive_routes: Optional[Sequence[str]] = None,
        config_path: Optional[str] = None,
        dns_domain: Optional[str] = None,
    ) -> AgentOutput:
        """Execute deterministic correlation and emit Contract 1.0.0 ``AgentOutput``."""
        started_at = self._clock.now()
        if agent_input.target_id is None:
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="infra_analyzer",
                status="skipped",
                coverage=(
                    Coverage(
                        domain="network_ports",
                        tool="infra_analyzer",
                        status="skipped",
                        reason="No target_id selected; code-only run skips infrastructure analysis.",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        cancelled = agent_input.cancellation.requested or self._broker.is_run_cancelled(
            agent_input.run_id
        )
        loop_decision = budget.try_enter_loop(
            now=self._clock.now(),
            deadline_at=agent_input.deadline_at,
            cancelled=cancelled,
        )
        if not loop_decision.allowed:
            status = "cancelled" if loop_decision.reason_code == "cancelled" else "incomplete"
            return AgentOutput(
                run_id=agent_input.run_id,
                request_id=agent_input.request_id,
                agent_id="infra_analyzer",
                status=status,
                coverage=tuple(coverage),
                errors=(
                    _agent_error(
                        agent_input,
                        loop_decision.reason_code,
                        f"Infrastructure analysis loop stopped ({loop_decision.reason_code}).",
                    ),
                ),
                execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            )

        analysis = analyze_infrastructure(
            target_id=agent_input.target_id,
            repo_context=agent_input.repo_context,
            observations=observations,
            coverage=coverage,
            allowed_domains=agent_input.policy.scope.domains,
            expected_dns_answers=expected_dns_answers,
            sensitive_routes=sensitive_routes,
            config_path=config_path,
            dns_domain=dns_domain,
        )
        accepted_followups, suppressed = budget.filter_followups(analysis.inspection_requests)
        warnings: list[AgentError] = []
        for reason in suppressed:
            warnings.append(
                _agent_error(
                    agent_input,
                    "followup_suppressed",
                    f"Follow-up request suppressed: {reason}",
                )
            )
        for gap in analysis.gaps:
            warnings.append(_agent_error(agent_input, "coverage_gap", gap))

        return AgentOutput(
            run_id=agent_input.run_id,
            request_id=agent_input.request_id,
            agent_id="infra_analyzer",
            status="completed",
            findings=tuple(f.model_dump(mode="json", exclude_none=True) for f in analysis.findings),
            evidence_refs=analysis.evidence_refs,
            coverage=analysis.coverage,
            errors=(),
            warnings=tuple(warnings),
            execution=_exec_meta(agent_input.attempt, started_at, self._clock.now()),
            inspection_requests=tuple(
                req.model_dump(mode="json", exclude_none=True) for req in accepted_followups
            ),
        )
