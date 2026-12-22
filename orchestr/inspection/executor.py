"""S02 · Bounded local read-only executor.

Enforces S01 authorization before every dispatch, maps approved operation IDs to fixed
read-only argv or provider specs (never shell, sudo, raw Docker socket, or active HTTP
probes), strips ambient credentials into a minimal environment, caps elapsed time to
``min(15s, remaining deadline, remaining operation expiry)``, caps combined output to
64 KiB, fails closed on timeout/overflow/cancellation without emitting raw partial data,
and scrubs output locally via ``inspection.redactor``.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal, Optional, Protocol

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from inspection.policy import (
    MAX_OUTPUT_BYTES,
    MAX_TIMEOUT_SECONDS,
    OPERATION_REGISTRY,
    ActorContext,
    AgentError,
    AgentInput,
    Clock,
    NonEmptyStr,
    NonNegInt,
    OperationSpec,
    RequestBindingLedger,
    TargetRecord,
    authorize_target_request,
)
from inspection.redactor import redact_and_minimize, redact_error_message, redact_text

ExecutionStatus = Literal[
    "completed",
    "denied",
    "failed",
    "timeout",
    "output_limit_exceeded",
    "unavailable",
    "cancelled",
    "error",
]

_SAFE_DEFAULT_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
_FORBIDDEN_EXECUTABLES = frozenset(
    {
        "sh",
        "bash",
        "dash",
        "zsh",
        "cmd",
        "cmd.exe",
        "powershell",
        "pwsh",
        "sudo",
        "su",
        "docker",
        "podman",
        "curl",
        "wget",
        "nc",
        "ncat",
        "nmap",
        "cat",
    }
)


class ResourceLimits(BaseModel):
    """Child-process resource ceiling for read-only collection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_output_bytes: StrictInt = Field(default=MAX_OUTPUT_BYTES, ge=1, le=MAX_OUTPUT_BYTES)
    max_timeout_seconds: float = Field(
        default=float(MAX_TIMEOUT_SECONDS), gt=0.0, le=float(MAX_TIMEOUT_SECONDS)
    )
    max_memory_bytes: StrictInt = Field(default=128 * 1024 * 1024, ge=16 * 1024 * 1024)
    max_cpu_seconds: StrictInt = Field(default=MAX_TIMEOUT_SECONDS, ge=1, le=MAX_TIMEOUT_SECONDS)
    max_open_files: StrictInt = Field(default=64, ge=16, le=256)
    max_processes: StrictInt = Field(default=16, ge=1, le=64)


class CommandSpec(BaseModel):
    """Immutable mapping from one approved operation ID to a fixed read-only call."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    operation_id: NonEmptyStr
    kind: Literal["argv", "provider"]
    argv_prefix: tuple[NonEmptyStr, ...] = ()
    provider_id: Optional[NonEmptyStr] = None
    timeout_seconds: StrictInt = Field(default=MAX_TIMEOUT_SECONDS, ge=1, le=MAX_TIMEOUT_SECONDS)
    max_output_bytes: StrictInt = Field(default=MAX_OUTPUT_BYTES, ge=1, le=MAX_OUTPUT_BYTES)


def _build_command_specs() -> Mapping[str, CommandSpec]:
    specs = {
        "os_info": CommandSpec(
            operation_id="os_info",
            kind="argv",
            argv_prefix=("uname", "-s", "-r", "-m"),
        ),
        "services_list": CommandSpec(
            operation_id="services_list",
            kind="argv",
            argv_prefix=("systemctl", "list-units", "--type=service", "--no-pager", "--plain"),
        ),
        "service_metadata": CommandSpec(
            operation_id="service_metadata",
            kind="argv",
            argv_prefix=(
                "systemctl",
                "show",
                "-p",
                "Id,User,Group,NoNewPrivileges,ProtectSystem,CapabilityBoundingSet",
                "--",
            ),
        ),
        "network_interfaces": CommandSpec(
            operation_id="network_interfaces",
            kind="argv",
            argv_prefix=("ip", "-j", "addr", "show"),
        ),
        "listening_ports": CommandSpec(
            operation_id="listening_ports",
            kind="argv",
            argv_prefix=("ss", "-tulpn"),
        ),
        "firewall_summary": CommandSpec(
            operation_id="firewall_summary",
            kind="argv",
            argv_prefix=("nft", "-j", "list", "ruleset"),
        ),
        "proxy_config_summary": CommandSpec(
            operation_id="proxy_config_summary",
            kind="provider",
            provider_id="proxy_config_reader",
        ),
        "rate_limit_policy": CommandSpec(
            operation_id="rate_limit_policy",
            kind="provider",
            provider_id="rate_limit_reader",
        ),
        "dns_records": CommandSpec(
            operation_id="dns_records",
            kind="argv",
            argv_prefix=("dig", "+noall", "+answer", "+authority"),
        ),
        "container_inventory": CommandSpec(
            operation_id="container_inventory",
            kind="provider",
            provider_id="container_inventory_provider",
        ),
    }
    return MappingProxyType(specs)


COMMAND_SPECS: Mapping[str, CommandSpec] = _build_command_specs()


def build_minimal_env(ambient_env: Optional[Mapping[str, str]] = None) -> Mapping[str, str]:
    """Return a minimal credential-free environment dictionary.

    Ambient environment values are intentionally ignored except for an optional
    sanitized ``PATH``? No — even ``PATH`` is pinned to system read-only directories
    so caller-supplied paths, proxies, tokens, or loader hooks cannot leak into children.
    """
    _ = ambient_env  # Explicitly discarded to guarantee zero credential/hook bleed.
    return MappingProxyType(
        {
            "PATH": _SAFE_DEFAULT_PATH,
            "LC_ALL": "C",
            "LANG": "C",
            "TZ": "UTC",
            "HOME": "/nonexistent",
        }
    )


def build_posix_rlimit_preexec(
    limits: ResourceLimits,
    *,
    resource_module: Any = None,
) -> Optional[Callable[[], None]]:
    """Build a POSIX ``preexec_fn`` enforcing RLIMIT ceilings, or ``None`` on Windows."""
    res = resource_module
    if res is None:
        if sys.platform == "win32":
            return None
        try:
            import resource as res  # type: ignore[no-redef]
        except ImportError:
            return None

    def _apply_limits() -> None:
        if hasattr(res, "RLIMIT_CPU"):
            res.setrlimit(res.RLIMIT_CPU, (limits.max_cpu_seconds, limits.max_cpu_seconds))
        if hasattr(res, "RLIMIT_AS"):
            res.setrlimit(res.RLIMIT_AS, (limits.max_memory_bytes, limits.max_memory_bytes))
        if hasattr(res, "RLIMIT_NOFILE"):
            res.setrlimit(res.RLIMIT_NOFILE, (limits.max_open_files, limits.max_open_files))
        if hasattr(res, "RLIMIT_NPROC"):
            res.setrlimit(res.RLIMIT_NPROC, (limits.max_processes, limits.max_processes))

    return _apply_limits


def build_fixed_argv(spec: CommandSpec, validated_args: Mapping[str, Any]) -> tuple[str, ...]:
    """Map validated typed arguments onto a fixed read-only argv tuple."""
    if spec.kind != "argv" or not spec.argv_prefix:
        raise ValueError(f"Operation '{spec.operation_id}' does not execute an argv command.")

    exe = spec.argv_prefix[0]
    if exe.lower() in _FORBIDDEN_EXECUTABLES:
        raise ValueError(f"Executable '{exe}' is forbidden in read-only execution.")

    argv = list(spec.argv_prefix)
    op_id = spec.operation_id
    if op_id == "services_list":
        state = validated_args.get("state")
        if state is not None:
            argv.append(f"--state={state}")
    elif op_id == "service_metadata":
        argv.append(str(validated_args["unit"]))
    elif op_id == "dns_records":
        argv.extend([str(validated_args["domain"]), str(validated_args["record_type"])])
    # listening_ports deliberately keeps fixed argv; S03 filters to allowed_ports locally.

    for token in argv:
        if "\x00" in token or "\n" in token or "\r" in token:
            raise ValueError("Control characters are forbidden in argv.")
    return tuple(argv)


def drain_bounded_chunks(
    stdout_chunks: Iterable[bytes],
    stderr_chunks: Iterable[bytes],
    *,
    max_bytes: int = MAX_OUTPUT_BYTES,
) -> tuple[Optional[bytes], Optional[bytes], int, bool]:
    """Incrementally consume stdout/stderr chunks, stopping immediately on overflow.

    On overflow, returns ``(None, None, bytes_seen, True)`` and discards all partial data.
    """
    stdout_buf = bytearray()
    stderr_buf = bytearray()
    total = 0

    for chunk in stdout_chunks:
        total += len(chunk)
        if total > max_bytes:
            return None, None, total, True
        stdout_buf.extend(chunk)

    for chunk in stderr_chunks:
        total += len(chunk)
        if total > max_bytes:
            return None, None, total, True
        stderr_buf.extend(chunk)

    return bytes(stdout_buf), bytes(stderr_buf), total, False


def compute_effective_timeout(
    *,
    spec_timeout_seconds: float,
    limits: ResourceLimits,
    now_seconds_to_deadline: float,
    now_seconds_to_expiry: float,
) -> float:
    """Return the shorter of 15s, spec/limit timeout, remaining deadline, and op expiry."""
    return min(
        float(MAX_TIMEOUT_SECONDS),
        float(spec_timeout_seconds),
        float(limits.max_timeout_seconds),
        float(now_seconds_to_deadline),
        float(now_seconds_to_expiry),
    )


@dataclass(frozen=True)
class ExecutionRequest:
    """Validated, credential-free execution instruction passed to a ``CommandRunner``."""

    request_id: str
    run_id: str
    target_id: str
    operation_id: str
    kind: Literal["argv", "provider"]
    argv: tuple[str, ...]
    provider_id: Optional[str]
    validated_args: dict[str, Any]
    env: Mapping[str, str]
    timeout_seconds: float
    max_output_bytes: int
    resource_limits: ResourceLimits
    allowed_fields: tuple[str, ...]
    shell: Literal[False] = False


@dataclass(frozen=True)
class RawRunnerResult:
    """Raw output returned by an injected local/test ``CommandRunner`` before scrubbing."""

    exit_code: Optional[int] = 0
    stdout: bytes = b""
    stderr: bytes = b""
    timed_out: bool = False
    overflow: bool = False
    unavailable_reason: Optional[str] = None
    structured_data: Optional[dict[str, Any]] = None
    duration_ms: Optional[int] = None


class CommandRunner(Protocol):
    """Injected execution backend (recording double in tests; constrained runner later)."""

    def run(self, request: ExecutionRequest) -> RawRunnerResult: ...


class RecordingCommandRunner:
    """Zero-side-effect runner double for S02 tests."""

    def __init__(
        self,
        *,
        result: Optional[RawRunnerResult] = None,
        handler: Optional[Callable[[ExecutionRequest], RawRunnerResult]] = None,
    ) -> None:
        self._result = result or RawRunnerResult(exit_code=0, stdout=b"")
        self._handler = handler
        self.calls: list[ExecutionRequest] = []

    def run(self, request: ExecutionRequest) -> RawRunnerResult:
        self.calls.append(request)
        if self._handler is not None:
            return self._handler(request)
        return self._result


class ExecutionResult(BaseModel):
    """Redacted, bounded result from executing one authorized read-only operation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: ExecutionStatus
    request_id: NonEmptyStr
    run_id: NonEmptyStr
    target_id: Optional[NonEmptyStr] = None
    operation_id: NonEmptyStr
    exit_code: Optional[StrictInt] = None
    duration_ms: NonNegInt = 0
    output_bytes_read: NonNegInt = 0
    redaction_count: NonNegInt = 0
    output_redacted: Optional[str] = None
    stderr_redacted: Optional[str] = None
    data_redacted: Optional[dict[str, Any]] = None
    dropped_field_count: NonNegInt = 0
    effective_timeout_seconds: Optional[float] = Field(default=None, ge=0.0)
    error: Optional[AgentError] = None
    limitations: tuple[NonEmptyStr, ...] = ()


class BoundedExecutor:
    """Authorizes, bounds, executes via injected runner, and scrubs output locally."""

    def __init__(
        self,
        runner: CommandRunner,
        *,
        registry: Mapping[str, OperationSpec] = OPERATION_REGISTRY,
        command_specs: Mapping[str, CommandSpec] = COMMAND_SPECS,
        limits: Optional[ResourceLimits] = None,
    ) -> None:
        self._runner = runner
        self._registry = registry
        self._command_specs = command_specs
        self._limits = limits or ResourceLimits()

    def _fail_result(
        self,
        *,
        agent_input: AgentInput,
        status: ExecutionStatus,
        error_code: str,
        message: str,
        duration_ms: int = 0,
        output_bytes_read: int = 0,
        effective_timeout: Optional[float] = None,
        limitations: tuple[str, ...] = (),
        exit_code: Optional[int] = None,
    ) -> ExecutionResult:
        safe_msg = redact_error_message(message)
        return ExecutionResult(
            status=status,
            request_id=agent_input.request_id,
            run_id=agent_input.run_id,
            target_id=agent_input.target_id,
            operation_id=agent_input.operation.id,
            exit_code=exit_code,
            duration_ms=max(0, duration_ms),
            output_bytes_read=max(0, output_bytes_read),
            effective_timeout_seconds=effective_timeout,
            error=AgentError(
                code=error_code,
                message_redacted=safe_msg,
                retryable=False,
                agent_id=agent_input.agent_id,
                request_id=agent_input.request_id,
            ),
            limitations=limitations,
        )

    def execute(
        self,
        agent_input: AgentInput,
        target: Optional[TargetRecord],
        actor: ActorContext,
        clock: Clock,
        *,
        ledger: Optional[RequestBindingLedger] = None,
        ambient_env: Optional[Mapping[str, str]] = None,
        cancellation_check: Optional[Callable[[], bool]] = None,
    ) -> ExecutionResult:
        decision = authorize_target_request(
            agent_input, target, actor, clock, registry=self._registry, ledger=ledger
        )
        if not decision.allowed:
            return self._fail_result(
                agent_input=agent_input,
                status="denied",
                error_code=decision.reason_code,
                message=decision.message_redacted,
            )

        assert agent_input.target_id is not None
        assert decision.validated_args is not None
        assert agent_input.operation.expires_at is not None

        cmd_spec = self._command_specs.get(agent_input.operation.id)
        if cmd_spec is None:
            return self._fail_result(
                agent_input=agent_input,
                status="denied",
                error_code="command_spec_missing",
                message="Approved operation has no fixed read-only command specification.",
            )

        if cmd_spec.kind == "argv":
            try:
                argv = build_fixed_argv(cmd_spec, decision.validated_args)
            except ValueError as exc:
                return self._fail_result(
                    agent_input=agent_input,
                    status="denied",
                    error_code="invalid_argv",
                    message=str(exc),
                )
            provider_id = None
        else:
            argv = ()
            provider_id = cmd_spec.provider_id

        started_at = clock.now()
        remaining_deadline = (agent_input.deadline_at - started_at).total_seconds()
        remaining_expiry = (agent_input.operation.expires_at - started_at).total_seconds()
        effective_timeout = compute_effective_timeout(
            spec_timeout_seconds=cmd_spec.timeout_seconds,
            limits=self._limits,
            now_seconds_to_deadline=remaining_deadline,
            now_seconds_to_expiry=remaining_expiry,
        )
        if effective_timeout <= 0.0:
            return self._fail_result(
                agent_input=agent_input,
                status="timeout",
                error_code="deadline_expired",
                message="No time budget remaining before execution.",
            )

        max_output_bytes = min(cmd_spec.max_output_bytes, self._limits.max_output_bytes, MAX_OUTPUT_BYTES)
        request = ExecutionRequest(
            request_id=agent_input.request_id,
            run_id=agent_input.run_id,
            target_id=agent_input.target_id,
            operation_id=agent_input.operation.id,
            kind=cmd_spec.kind,
            argv=argv,
            provider_id=provider_id,
            validated_args=dict(decision.validated_args),
            env=build_minimal_env(ambient_env),
            timeout_seconds=effective_timeout,
            max_output_bytes=max_output_bytes,
            resource_limits=self._limits,
            allowed_fields=decision.effective_allowed_fields,
            shell=False,
        )

        try:
            raw = self._runner.run(request)
        except TimeoutError:
            elapsed_ms = int(max(0.0, (clock.now() - started_at).total_seconds() * 1000))
            return self._fail_result(
                agent_input=agent_input,
                status="timeout",
                error_code="execution_timeout",
                message="Collection stopped on timeout; partial output discarded.",
                duration_ms=elapsed_ms,
                effective_timeout=effective_timeout,
                limitations=("timeout_partial_output_discarded",),
            )
        except Exception as exc:
            elapsed_ms = int(max(0.0, (clock.now() - started_at).total_seconds() * 1000))
            return self._fail_result(
                agent_input=agent_input,
                status="error",
                error_code="execution_error",
                message=f"Collection failed: {type(exc).__name__}",
                duration_ms=elapsed_ms,
                effective_timeout=effective_timeout,
                limitations=("execution_error_no_partial_output",),
            )

        ended_at = clock.now()
        elapsed_s = max(0.0, (ended_at - started_at).total_seconds())
        duration_ms = raw.duration_ms if raw.duration_ms is not None else int(elapsed_s * 1000)

        if cancellation_check is not None and cancellation_check():
            return self._fail_result(
                agent_input=agent_input,
                status="cancelled",
                error_code="cancelled",
                message="Run cancelled during collection; output discarded.",
                duration_ms=duration_ms,
                effective_timeout=effective_timeout,
                limitations=("cancelled_output_discarded",),
            )

        if raw.timed_out or elapsed_s > effective_timeout or ended_at >= agent_input.deadline_at:
            return self._fail_result(
                agent_input=agent_input,
                status="timeout",
                error_code="execution_timeout",
                message="Collection exceeded time limit; partial output discarded.",
                duration_ms=duration_ms,
                effective_timeout=effective_timeout,
                limitations=("timeout_partial_output_discarded",),
            )

        structured_bytes = 0
        if raw.structured_data is not None:
            try:
                structured_bytes = len(
                    json.dumps(raw.structured_data, allow_nan=False, separators=(",", ":")).encode("utf-8")
                )
            except (TypeError, ValueError):
                return self._fail_result(
                    agent_input=agent_input,
                    status="error",
                    error_code="invalid_provider_payload",
                    message="Provider payload was not strict JSON; output discarded.",
                    duration_ms=duration_ms,
                    effective_timeout=effective_timeout,
                )

        combined_bytes = len(raw.stdout) + len(raw.stderr) + structured_bytes
        if raw.overflow or combined_bytes > max_output_bytes:
            return self._fail_result(
                agent_input=agent_input,
                status="output_limit_exceeded",
                error_code="output_limit_exceeded",
                message="Combined output exceeded 64 KiB cap; partial output discarded.",
                duration_ms=duration_ms,
                output_bytes_read=min(combined_bytes, max_output_bytes + 1),
                effective_timeout=effective_timeout,
                limitations=("output_overflow_partial_data_discarded",),
            )

        if raw.unavailable_reason is not None:
            return self._fail_result(
                agent_input=agent_input,
                status="unavailable",
                error_code="tool_unavailable",
                message=raw.unavailable_reason,
                duration_ms=duration_ms,
                effective_timeout=effective_timeout,
                limitations=("read_only_source_unavailable",),
            )

        stdout_text = raw.stdout.decode("utf-8", errors="replace")
        stderr_text = raw.stderr.decode("utf-8", errors="replace")
        clean_stdout, out_redactions = redact_text(stdout_text)
        clean_stderr, err_redactions = redact_text(stderr_text)
        total_redactions = out_redactions + err_redactions

        clean_data: Optional[dict[str, Any]] = None
        dropped_count = 0
        if raw.structured_data is not None:
            clean_data, data_redactions, dropped_count = redact_and_minimize(
                raw.structured_data, decision.effective_allowed_fields
            )
            total_redactions += data_redactions

        if raw.exit_code not in (None, 0):
            return ExecutionResult(
                status="failed",
                request_id=agent_input.request_id,
                run_id=agent_input.run_id,
                target_id=agent_input.target_id,
                operation_id=agent_input.operation.id,
                exit_code=raw.exit_code,
                duration_ms=duration_ms,
                output_bytes_read=combined_bytes,
                redaction_count=total_redactions,
                output_redacted=clean_stdout if clean_stdout else None,
                stderr_redacted=clean_stderr if clean_stderr else None,
                data_redacted=clean_data,
                dropped_field_count=dropped_count,
                effective_timeout_seconds=effective_timeout,
                error=AgentError(
                    code="command_failed",
                    message_redacted=redact_error_message(
                        clean_stderr or f"Read-only operation exited with status {raw.exit_code}."
                    ),
                    retryable=False,
                    agent_id=agent_input.agent_id,
                    request_id=agent_input.request_id,
                ),
            )

        return ExecutionResult(
            status="completed",
            request_id=agent_input.request_id,
            run_id=agent_input.run_id,
            target_id=agent_input.target_id,
            operation_id=agent_input.operation.id,
            exit_code=raw.exit_code,
            duration_ms=duration_ms,
            output_bytes_read=combined_bytes,
            redaction_count=total_redactions,
            output_redacted=clean_stdout,
            stderr_redacted=clean_stderr if clean_stderr else None,
            data_redacted=clean_data,
            dropped_field_count=dropped_count,
            effective_timeout_seconds=effective_timeout,
        )
