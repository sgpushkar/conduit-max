"""S01 · Local policy model, Contract 1.0.0 boundary types, and default-deny registry.

All host operations remain disabled. ``RecordingExecutor`` records authorized dispatches
only and performs zero system calls. ``capabilities`` and ``allowed_fields`` stay
internal to ``TargetRecord`` / ``OperationSpec`` and are never emitted on Contract 1.0.0
``AgentOutput`` messages.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Callable, Literal, Mapping, Optional, Protocol

import httpx
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    model_validator,
)

SCHEMA_VERSION = "1.0.0"
MAX_OUTPUT_BYTES = 64 * 1024
MAX_TIMEOUT_SECONDS = 15

# Regexes enforcing strict argument hygiene (no shell metacharacters, traversal, or control chars).
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)
_UNIT_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}\.service$")
_CONTAINER_ID_RE = re.compile(r"^[0-9a-f]{12,64}$")
_SAFE_PATH_CHARS_RE = re.compile(r"^/[A-Za-z0-9._/\-]{1,255}$")
_BAD_PATH_SEGMENTS = frozenset({".", ".."})

AgentId = Literal[
    "repo_analyzer",
    "scanner",
    "inspector",
    "infra_analyzer",
    "coder",
    "reviewer",
    "tester",
]
AgentStatus = Literal[
    "completed",
    "incomplete",
    "unavailable",
    "failed",
    "skipped",
    "cancelled",
]
CoverageStatus = Literal[
    "completed",
    "incomplete",
    "unavailable",
    "failed",
    "skipped",
]
InspectionDomain = Literal[
    "os_services",
    "network_ports",
    "reverse_proxy",
    "rate_limiting",
    "dns_domain",
    "containers",
]
TargetCapability = Literal[
    "os_inventory",
    "service_metadata",
    "network_interfaces",
    "listening_sockets",
    "firewall_summary",
    "proxy_config_read",
    "rate_limit_read",
    "dns_query_scoped",
    "container_inventory_read",
]
DnsRecordType = Literal["A", "AAAA", "CNAME", "TXT", "MX", "NS", "CAA", "DNSKEY", "DS"]
EnrollmentStatus = Literal["pending", "enrolled", "revoked", "expired"]
EnvironmentType = Literal["vps", "docker_host", "staging", "fixture"]
PermissionMode = Literal["read_only"]


def _require_nonempty_str(value: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("Identifier/string must be nonempty without leading or trailing whitespace.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("Control characters are not allowed.")
    return value


def _require_utc_datetime(value: datetime) -> datetime:
    if not isinstance(value, datetime):
        raise ValueError("Timestamp must be a UTC RFC 3339 datetime.")
    offset = value.utcoffset()
    if value.tzinfo is None or offset is None or offset != timedelta(0):
        raise ValueError("Timestamp must be timezone-aware UTC (Z or +00:00).")
    return value.astimezone(timezone.utc)


def _require_safe_abs_posix_path(value: str) -> str:
    _require_nonempty_str(value)
    if "\\" in value or "//" in value or not _SAFE_PATH_CHARS_RE.fullmatch(value):
        raise ValueError("Path must be a normalized absolute POSIX path with safe characters only.")
    stripped = value[:-1] if len(value) > 1 and value.endswith("/") else value
    parts = stripped.split("/")[1:]
    if any(part in _BAD_PATH_SEGMENTS or not part for part in parts):
        raise ValueError("Path must not contain '.', '..', or empty segments.")
    normalized = posixpath.normpath(stripped)
    if value.endswith("/"):
        if normalized != stripped:
            raise ValueError("Directory path must already be normalized.")
        return normalized + "/"
    if normalized != value:
        raise ValueError("Path must already be normalized.")
    return value


def _require_hostname(value: str) -> str:
    _require_nonempty_str(value)
    if value != value.lower() or not _HOSTNAME_RE.fullmatch(value):
        raise ValueError("Domain must be a lowercase FQDN without wildcards or trailing dot.")
    return value


def _require_unit_name(value: str) -> str:
    _require_nonempty_str(value)
    if not _UNIT_RE.fullmatch(value) or ".." in value:
        raise ValueError("Invalid systemd service unit name.")
    return value


def _require_container_id(value: str) -> str:
    _require_nonempty_str(value)
    if not _CONTAINER_ID_RE.fullmatch(value):
        raise ValueError("Container ID must be 12 to 64 lowercase hexadecimal characters.")
    return value


NonEmptyStr = Annotated[str, AfterValidator(_require_nonempty_str)]
UtcDatetime = Annotated[datetime, AfterValidator(_require_utc_datetime)]
SafeAbsPathStr = Annotated[str, AfterValidator(_require_safe_abs_posix_path)]
HostnameStr = Annotated[str, AfterValidator(_require_hostname)]
ServiceUnitStr = Annotated[str, AfterValidator(_require_unit_name)]
ContainerIdStr = Annotated[str, AfterValidator(_require_container_id)]
PortInt = Annotated[StrictInt, Field(ge=1, le=65535)]
NonNegInt = Annotated[StrictInt, Field(ge=0)]
PosInt = Annotated[StrictInt, Field(ge=1)]


class _StrictFrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---------------------------------------------------------------------------
# Closed operation argument models (default-deny: unknown fields rejected)
# ---------------------------------------------------------------------------


class NoArgs(_StrictFrozenModel):
    pass


class ServicesListArgs(_StrictFrozenModel):
    state: Optional[Literal["running", "failed"]] = None


class ServiceMetadataArgs(_StrictFrozenModel):
    unit: ServiceUnitStr


class ListeningPortsArgs(_StrictFrozenModel):
    port: Optional[PortInt] = None


class ConfigPathArgs(_StrictFrozenModel):
    config_path: SafeAbsPathStr

    @model_validator(mode="after")
    def _must_be_file_path(self) -> ConfigPathArgs:
        if self.config_path.endswith("/"):
            raise ValueError("config_path must reference a file, not a directory prefix.")
        return self


class DnsRecordsArgs(_StrictFrozenModel):
    domain: HostnameStr
    record_type: DnsRecordType


class ContainerInventoryArgs(_StrictFrozenModel):
    include_stopped: StrictBool = False
    container_ids: tuple[ContainerIdStr, ...] = Field(default=(), max_length=10)


class OperationSpec(_StrictFrozenModel):
    """Immutable metadata for one approved read-only inspection operation."""

    id: NonEmptyStr
    domain: InspectionDomain
    required_capability: TargetCapability
    args_model: type[_StrictFrozenModel]
    allowed_fields: frozenset[NonEmptyStr]
    risk_level: Literal["read_only"] = "read_only"
    timeout_seconds: PosInt = MAX_TIMEOUT_SECONDS
    max_output_bytes: PosInt = MAX_OUTPUT_BYTES

    @model_validator(mode="after")
    def _enforce_release_one_bounds(self) -> OperationSpec:
        if self.timeout_seconds > MAX_TIMEOUT_SECONDS:
            raise ValueError(f"timeout_seconds must be <= {MAX_TIMEOUT_SECONDS}.")
        if self.max_output_bytes > MAX_OUTPUT_BYTES:
            raise ValueError(f"max_output_bytes must be <= {MAX_OUTPUT_BYTES}.")
        if not self.allowed_fields:
            raise ValueError("OperationSpec must declare at least one allowed output field.")
        return self


OPERATION_REGISTRY: Mapping[str, OperationSpec] = MappingProxyType(
    {
        "os_info": OperationSpec(
            id="os_info",
            domain="os_services",
            required_capability="os_inventory",
            args_model=NoArgs,
            allowed_fields=frozenset({"os_id", "version_id", "kernel_release", "architecture"}),
        ),
        "services_list": OperationSpec(
            id="services_list",
            domain="os_services",
            required_capability="service_metadata",
            args_model=ServicesListArgs,
            allowed_fields=frozenset({"unit", "active_state", "sub_state", "description"}),
        ),
        "service_metadata": OperationSpec(
            id="service_metadata",
            domain="os_services",
            required_capability="service_metadata",
            args_model=ServiceMetadataArgs,
            allowed_fields=frozenset(
                {"unit", "user", "group", "no_new_privileges", "protect_system", "capability_bounding_set"}
            ),
        ),
        "network_interfaces": OperationSpec(
            id="network_interfaces",
            domain="network_ports",
            required_capability="network_interfaces",
            args_model=NoArgs,
            allowed_fields=frozenset({"name", "family", "address_class", "scope", "state"}),
        ),
        "listening_ports": OperationSpec(
            id="listening_ports",
            domain="network_ports",
            required_capability="listening_sockets",
            args_model=ListeningPortsArgs,
            allowed_fields=frozenset({"protocol", "bind_address", "bind_class", "port", "owner_name"}),
        ),
        "firewall_summary": OperationSpec(
            id="firewall_summary",
            domain="network_ports",
            required_capability="firewall_summary",
            args_model=NoArgs,
            allowed_fields=frozenset({"backend", "default_inbound_policy", "rules_summary"}),
        ),
        "proxy_config_summary": OperationSpec(
            id="proxy_config_summary",
            domain="reverse_proxy",
            required_capability="proxy_config_read",
            args_model=ConfigPathArgs,
            allowed_fields=frozenset(
                {
                    "software", "config_path", "routes", "tls_protocols", "forwarded_headers", "includes_complete",
                    "forwards",
                }
            ),
        ),
        "rate_limit_policy": OperationSpec(
            id="rate_limit_policy",
            domain="rate_limiting",
            required_capability="rate_limit_read",
            args_model=ConfigPathArgs,
            allowed_fields=frozenset({"component", "config_path", "zones", "route_limits", "scope"}),
        ),
        "dns_records": OperationSpec(
            id="dns_records",
            domain="dns_domain",
            required_capability="dns_query_scoped",
            args_model=DnsRecordsArgs,
            allowed_fields=frozenset({"domain", "record_type", "answers", "ttl", "dnssec_status"}),
        ),
        "container_inventory": OperationSpec(
            id="container_inventory",
            domain="containers",
            required_capability="container_inventory_read",
            args_model=ContainerInventoryArgs,
            allowed_fields=frozenset(
                {
                    "container_id",
                    "image_ref",
                    "state",
                    "user",
                    "privileged",
                    "cap_add",
                    "published_ports",
                    "mount_targets",
                    "security_opt",
                    "network_mode",
                }
            ),
        ),
    }
)


# ---------------------------------------------------------------------------
# Contract 1.0.0 boundary models (capabilities intentionally omitted on wire)
# ---------------------------------------------------------------------------


class RepoContext(_StrictFrozenModel):
    repo_id: NonEmptyStr
    ref: NonEmptyStr
    base_sha: NonEmptyStr
    languages: tuple[NonEmptyStr, ...] = ()
    frameworks: tuple[NonEmptyStr, ...] = ()
    manifests: tuple[NonEmptyStr, ...] = ()
    entry_points: tuple[NonEmptyStr, ...] = ()
    routes: tuple[NonEmptyStr, ...] = ()
    declared_ports: tuple[PortInt, ...] = ()
    configs: tuple[NonEmptyStr, ...] = ()
    test_roots: tuple[NonEmptyStr, ...] = ()


class PolicyScope(_StrictFrozenModel):
    """Contract 1.0.0 policy scope. Empty permissions grant nothing."""

    domains: tuple[InspectionDomain, ...] = ()
    allowed_domains: tuple[HostnameStr, ...] = ()
    allowed_ports: tuple[PortInt, ...] = ()
    all_ports: StrictBool = False  # explicit: an empty allowed_ports still means "none"
    allowed_config_paths: tuple[SafeAbsPathStr, ...] = ()
    mode: Optional[PermissionMode] = None

    def permits_port(self, port: int) -> bool:
        return self.all_ports or port in self.allowed_ports


class Policy(_StrictFrozenModel):
    revision: PosInt
    scope: PolicyScope
    max_attempts: NonNegInt
    max_inspection_steps: NonNegInt
    max_inspection_loops: NonNegInt


class Operation(_StrictFrozenModel):
    id: NonEmptyStr
    args: dict[str, Any]
    nonce: Optional[NonEmptyStr] = None
    expires_at: Optional[UtcDatetime] = None
    policy_revision: Optional[PosInt] = None

    @model_validator(mode="after")
    def _args_must_be_json_safe(self) -> Operation:
        try:
            json.dumps(self.args, allow_nan=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise ValueError("operation.args must be strict JSON-serializable data.") from exc
        return self


class Cancellation(_StrictFrozenModel):
    requested: StrictBool
    revision: NonNegInt
    requested_at: Optional[UtcDatetime] = None
    reason: Optional[NonEmptyStr] = None


class EvidenceRef(_StrictFrozenModel):
    id: NonEmptyStr
    source_agent: AgentId
    source_type: NonEmptyStr
    ref_id: NonEmptyStr
    captured_at: UtcDatetime
    excerpt_redacted: str
    limitations: tuple[NonEmptyStr, ...] = ()
    target_id: Optional[NonEmptyStr] = None
    base_sha: Optional[NonEmptyStr] = None
    artifact_digest: Optional[NonEmptyStr] = None


class AgentInput(_StrictFrozenModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    run_id: NonEmptyStr
    agent_id: AgentId
    request_id: NonEmptyStr
    actor_id: NonEmptyStr
    repo_context: RepoContext
    target_id: Optional[NonEmptyStr] = None
    operation: Operation
    policy: Policy
    previous_evidence_refs: tuple[EvidenceRef, ...] = ()
    deadline_at: UtcDatetime
    cancellation: Cancellation
    attempt: PosInt

    @model_validator(mode="after")
    def _enforce_target_request_fields(self) -> AgentInput:
        if self.agent_id == "inspector" and self.target_id is None:
            raise ValueError("target_id is mandatory for inspector requests.")
        if self.target_id is not None:
            if self.policy.scope.mode != "read_only":
                raise ValueError("policy.scope.mode='read_only' is mandatory for target requests.")
            if (
                self.operation.nonce is None
                or self.operation.expires_at is None
                or self.operation.policy_revision is None
            ):
                raise ValueError(
                    "Target requests require operation.nonce, operation.expires_at, "
                    "and operation.policy_revision."
                )
        return self


class Coverage(_StrictFrozenModel):
    domain: NonEmptyStr
    tool: NonEmptyStr
    version: Optional[NonEmptyStr] = None
    status: CoverageStatus
    expected_count: Optional[NonNegInt] = None
    inspected_count: Optional[NonNegInt] = None
    reason: Optional[NonEmptyStr] = None
    ruleset_id: Optional[NonEmptyStr] = None

    @model_validator(mode="after")
    def _require_reason_for_gap(self) -> Coverage:
        if self.status != "completed" and not self.reason:
            raise ValueError("Coverage gaps require a nonempty reason.")
        return self


class AgentError(_StrictFrozenModel):
    code: NonEmptyStr
    message_redacted: NonEmptyStr
    retryable: StrictBool
    agent_id: AgentId
    request_id: NonEmptyStr
    evidence_refs: tuple[EvidenceRef, ...] = ()


class ExecutionMeta(_StrictFrozenModel):
    attempt: PosInt
    started_at: UtcDatetime
    ended_at: UtcDatetime
    duration_ms: NonNegInt
    agent_version: NonEmptyStr
    artifact_digest: Optional[NonEmptyStr] = None

    @model_validator(mode="after")
    def _check_times(self) -> ExecutionMeta:
        if self.ended_at < self.started_at:
            raise ValueError("ended_at must not precede started_at.")
        return self


class AgentOutput(_StrictFrozenModel):
    """Contract 1.0.0 AgentOutput. ``capabilities`` is intentionally not a wire field."""

    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    run_id: NonEmptyStr
    request_id: NonEmptyStr
    agent_id: AgentId
    status: AgentStatus
    findings: tuple[dict[str, Any], ...] = ()
    evidence_refs: tuple[EvidenceRef, ...] = ()
    coverage: tuple[Coverage, ...]
    errors: tuple[AgentError, ...] = ()
    warnings: tuple[AgentError, ...] = ()
    execution: ExecutionMeta
    repo_context: Optional[RepoContext] = None
    observations: Optional[tuple[dict[str, Any], ...]] = None
    inspection_requests: Optional[tuple[dict[str, Any], ...]] = None
    proposals: Optional[tuple[dict[str, Any], ...]] = None
    review: Optional[dict[str, Any]] = None
    checks: Optional[tuple[dict[str, Any], ...]] = None

    def to_contract_dict(self) -> dict[str, Any]:
        """Serialize as JSON-ready Contract 1.0.0 dict, omitting absent optional fields."""
        return self.model_dump(mode="json", exclude_none=True)


# ---------------------------------------------------------------------------
# Internal target-registry & actor models (never serialized as AgentOutput)
# ---------------------------------------------------------------------------


class ActorContext(_StrictFrozenModel):
    """Trusted service-resolved actor identity."""

    actor_id: NonEmptyStr
    is_guest: StrictBool = False
    is_demo: StrictBool = False


class TargetRecord(_StrictFrozenModel):
    """Internal target registry policy record (basis for migration 0002 requirements)."""

    target_id: NonEmptyStr
    owner_id: NonEmptyStr
    host_label: NonEmptyStr
    environment_type: EnvironmentType
    enrollment_status: EnrollmentStatus
    consent_active: StrictBool
    consent_expires_at: UtcDatetime
    policy_revision: PosInt
    scope: PolicyScope
    allowed_fields: dict[InspectionDomain, frozenset[NonEmptyStr]] = Field(default_factory=dict)
    capabilities: frozenset[TargetCapability] = Field(default_factory=frozenset)
    heartbeat_ttl_seconds: StrictInt = Field(default=60, ge=1, le=300)
    last_seen_at: Optional[UtcDatetime] = None
    revoked_at: Optional[UtcDatetime] = None
    guest_or_demo: StrictBool = False

    @model_validator(mode="after")
    def _enforce_read_only_when_set(self) -> TargetRecord:
        if self.scope.mode is not None and self.scope.mode != "read_only":
            raise ValueError("TargetRecord scope.mode must be 'read_only'.")
        if self.enrollment_status == "revoked" and self.consent_active:
            raise ValueError("Revoked target cannot have active consent.")
        return self


# ---------------------------------------------------------------------------
# Clock, replay ledger, recording executor, and fake HTTP transport
# ---------------------------------------------------------------------------


class Clock(Protocol):
    def now(self) -> datetime: ...


class FakeClock:
    """Deterministic UTC clock for local tests and fixtures."""

    def __init__(self, initial: datetime | str) -> None:
        parsed = datetime.fromisoformat(initial.replace("Z", "+00:00")) if isinstance(initial, str) else initial
        self._now = _require_utc_datetime(parsed)

    def now(self) -> datetime:
        return self._now

    def advance(self, *, seconds: float = 0.0) -> datetime:
        if seconds < 0:
            raise ValueError("FakeClock cannot move backwards.")
        self._now = self._now + timedelta(seconds=seconds)
        return self._now


@dataclass(frozen=True)
class RecordedCall:
    request_id: str
    run_id: str
    target_id: str
    operation_id: str
    validated_args: dict[str, Any]
    allowed_fields: tuple[str, ...]
    at: datetime


class RecordingExecutor:
    """In-memory executor double that performs zero host operations."""

    def __init__(self) -> None:
        self.calls: list[RecordedCall] = []

    def execute(
        self,
        *,
        request_id: str,
        run_id: str,
        target_id: str,
        operation_id: str,
        validated_args: dict[str, Any],
        allowed_fields: tuple[str, ...],
        at: datetime,
    ) -> dict[str, Any]:
        record = RecordedCall(
            request_id=request_id,
            run_id=run_id,
            target_id=target_id,
            operation_id=operation_id,
            validated_args=dict(validated_args),
            allowed_fields=allowed_fields,
            at=at,
        )
        self.calls.append(record)
        return {"recorded": True, "operation_id": operation_id, "fields": list(allowed_fields)}


@dataclass
class RequestBindingLedger:
    """Tracks request_id bindings and single-use target nonces to block replay."""

    _request_bindings: dict[str, str] = field(default_factory=dict)
    _used_nonces: set[tuple[str, str]] = field(default_factory=set)

    @staticmethod
    def binding_digest(run_id: str, target_id: str, operation_id: str, args: dict[str, Any]) -> str:
        payload = json.dumps(
            {"run_id": run_id, "target_id": target_id, "operation_id": operation_id, "args": args},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def check_and_record(
        self,
        *,
        request_id: str,
        run_id: str,
        target_id: str,
        operation_id: str,
        args: dict[str, Any],
        nonce: str,
    ) -> Optional[str]:
        digest = self.binding_digest(run_id, target_id, operation_id, args)
        existing = self._request_bindings.get(request_id)
        if existing is not None:
            return "request_id_conflict" if existing != digest else "replay_detected"
        if (target_id, nonce) in self._used_nonces:
            return "replay_detected"
        self._request_bindings[request_id] = digest
        self._used_nonces.add((target_id, nonce))
        return None


def build_fake_transport(
    recorder: Optional[list[httpx.Request]] = None,
    handler: Optional[Callable[[httpx.Request], httpx.Response]] = None,
) -> httpx.MockTransport:
    """Build an in-memory HTTPX MockTransport that never touches the network."""

    def _dispatch(request: httpx.Request) -> httpx.Response:
        if recorder is not None:
            recorder.append(request)
        if handler is not None:
            return handler(request)
        return httpx.Response(403, json={"error": "network_disabled_in_local_policy_harness"})

    return httpx.MockTransport(_dispatch)


# ---------------------------------------------------------------------------
# Policy authorization engine (default-deny)
# ---------------------------------------------------------------------------


class PolicyDecision(_StrictFrozenModel):
    allowed: StrictBool
    reason_code: NonEmptyStr
    message_redacted: NonEmptyStr
    retryable: StrictBool = False
    validated_args: Optional[dict[str, Any]] = None
    effective_allowed_fields: tuple[NonEmptyStr, ...] = ()


def _deny(code: str, message: str) -> PolicyDecision:
    return PolicyDecision(allowed=False, reason_code=code, message_redacted=message, retryable=False)


def _path_allowed(candidate: str, allowed_paths: tuple[str, ...]) -> bool:
    for entry in allowed_paths:
        if entry.endswith("/"):
            if candidate.startswith(entry):
                return True
        elif candidate == entry:
            return True
    return False


def _scope_paths_subset(requested: tuple[str, ...], granted: tuple[str, ...]) -> bool:
    return all(_path_allowed(path, granted) for path in requested)


def authorize_target_request(
    agent_input: AgentInput,
    target: Optional[TargetRecord],
    actor: ActorContext,
    clock: Clock,
    *,
    registry: Mapping[str, OperationSpec] = OPERATION_REGISTRY,
    ledger: Optional[RequestBindingLedger] = None,
) -> PolicyDecision:
    """Evaluate all independent release-1 authorization checks before any target dispatch."""
    now = _require_utc_datetime(clock.now())

    if agent_input.cancellation.requested:
        return _deny("cancelled", "Run cancellation is active; target request denied.")

    if agent_input.target_id is None:
        return _deny("missing_target_selection", "Explicit target_id selection is required.")

    if actor.is_guest or actor.is_demo:
        return _deny("guest_or_demo_denied", "Guest and demo sessions cannot access targets.")

    if actor.actor_id != agent_input.actor_id:
        return _deny("actor_mismatch", "Request actor does not match authenticated actor.")

    if target is None or target.target_id != agent_input.target_id:
        return _deny("target_not_found", "Selected target is unavailable for this actor.")

    if target.guest_or_demo:
        return _deny("guest_or_demo_denied", "Guest or demo target records cannot be inspected.")

    if target.owner_id != actor.actor_id:
        return _deny("owner_mismatch", "Actor does not own the selected target.")

    if target.revoked_at is not None or target.enrollment_status == "revoked":
        return _deny("target_revoked", "Target enrollment has been revoked.")

    if target.enrollment_status != "enrolled":
        return _deny("not_enrolled", "Target is not actively enrolled.")

    if not target.consent_active:
        return _deny("consent_inactive", "Active owner consent is required.")

    if now >= target.consent_expires_at:
        return _deny("consent_expired", "Target consent has expired.")

    if target.last_seen_at is None or (now - target.last_seen_at).total_seconds() > target.heartbeat_ttl_seconds:
        return _deny("target_offline", "Target heartbeat TTL has elapsed; target is offline.")

    if target.scope.mode != "read_only" or agent_input.policy.scope.mode != "read_only":
        return _deny("mode_not_read_only", "Only read_only mode is permitted for targets.")

    if (
        agent_input.policy.revision != target.policy_revision
        or agent_input.operation.policy_revision != target.policy_revision
    ):
        return _deny("policy_revision_mismatch", "Request policy revision does not match target revision.")

    if now >= agent_input.deadline_at:
        return _deny("deadline_expired", "Run deadline has expired.")

    if agent_input.operation.nonce is None or agent_input.operation.expires_at is None:
        return _deny("missing_operation_binding", "Target operations require nonce and expires_at.")

    if now >= agent_input.operation.expires_at:
        return _deny("operation_expired", "Operation expiry has elapsed.")

    # Requested scope cannot exceed registered target scope.
    req_scope = agent_input.policy.scope
    tgt_scope = target.scope
    if (
        not set(req_scope.domains).issubset(tgt_scope.domains)
        or not set(req_scope.allowed_domains).issubset(tgt_scope.allowed_domains)
        or (req_scope.all_ports and not tgt_scope.all_ports)
        or not all(tgt_scope.permits_port(port) for port in req_scope.allowed_ports)
        or not _scope_paths_subset(req_scope.allowed_config_paths, tgt_scope.allowed_config_paths)
    ):
        return _deny("scope_expansion_denied", "Requested policy scope exceeds registered target scope.")

    spec = registry.get(agent_input.operation.id)
    if spec is None:
        return _deny("unknown_operation", "Operation ID is not in the closed read-only registry.")

    try:
        validated = spec.args_model.model_validate(agent_input.operation.args)
    except ValidationError:
        return _deny("invalid_operation_args", "Operation arguments failed strict schema validation.")

    validated_args = validated.model_dump(mode="python")

    if spec.domain not in tgt_scope.domains or spec.domain not in req_scope.domains:
        return _deny("domain_not_allowed", "Operation domain is not permitted by policy scope.")

    if spec.required_capability not in target.capabilities:
        return _deny("capability_missing", "Target lacks the required read-only capability.")

    if "config_path" in validated_args:
        cfg_path = validated_args["config_path"]
        if not _path_allowed(cfg_path, req_scope.allowed_config_paths) or not _path_allowed(
            cfg_path, tgt_scope.allowed_config_paths
        ):
            return _deny("config_path_denied", "Requested config path is outside allowed_config_paths.")

    if "domain" in validated_args:
        dns_domain = validated_args["domain"]
        if dns_domain not in req_scope.allowed_domains or dns_domain not in tgt_scope.allowed_domains:
            return _deny("dns_domain_denied", "Requested DNS domain is outside allowed_domains.")

    if "port" in validated_args and validated_args["port"] is not None:
        port = validated_args["port"]
        if not req_scope.permits_port(port) or not tgt_scope.permits_port(port):
            return _deny("port_denied", "Requested port is outside allowed_ports.")

    effective_fields = tuple(sorted(spec.allowed_fields & target.allowed_fields.get(spec.domain, frozenset())))
    if not effective_fields:
        return _deny("allowed_fields_empty", "No output fields are permitted for this operation domain.")

    if ledger is not None:
        replay_error = ledger.check_and_record(
            request_id=agent_input.request_id,
            run_id=agent_input.run_id,
            target_id=target.target_id,
            operation_id=spec.id,
            args=validated_args,
            nonce=agent_input.operation.nonce,
        )
        if replay_error is not None:
            return _deny(replay_error, "Duplicate request_id, argument mismatch, or replayed nonce denied.")

    return PolicyDecision(
        allowed=True,
        reason_code="allowed",
        message_redacted="Authorized read-only operation.",
        retryable=False,
        validated_args=validated_args,
        effective_allowed_fields=effective_fields,
    )


def dispatch_target_request(
    agent_input: AgentInput,
    target: Optional[TargetRecord],
    actor: ActorContext,
    clock: Clock,
    executor: RecordingExecutor,
    *,
    registry: Mapping[str, OperationSpec] = OPERATION_REGISTRY,
    ledger: Optional[RequestBindingLedger] = None,
) -> tuple[PolicyDecision, Optional[dict[str, Any]], Optional[AgentError]]:
    """Authorize first; invoke ``executor`` only when every policy gate passes."""
    decision = authorize_target_request(
        agent_input, target, actor, clock, registry=registry, ledger=ledger
    )
    if not decision.allowed:
        error = AgentError(
            code=decision.reason_code,
            message_redacted=decision.message_redacted,
            retryable=False,
            agent_id=agent_input.agent_id,
            request_id=agent_input.request_id,
        )
        return decision, None, error

    assert agent_input.target_id is not None
    assert decision.validated_args is not None
    result = executor.execute(
        request_id=agent_input.request_id,
        run_id=agent_input.run_id,
        target_id=agent_input.target_id,
        operation_id=agent_input.operation.id,
        validated_args=decision.validated_args,
        allowed_fields=decision.effective_allowed_fields,
        at=_require_utc_datetime(clock.now()),
    )
    return decision, result, None


def load_targets_fixture(path: Optional[Path] = None) -> tuple[str, dict[str, TargetRecord]]:
    """Load synthetic target records from ``fixtures/targets.json``."""
    fixture_path = path or (Path(__file__).resolve().parent.parent / "fixtures" / "inspection" / "targets.json")
    raw = json.loads(fixture_path.read_text(encoding="utf-8"))
    fixed_clock = raw["fixed_clock_utc"]
    targets: dict[str, TargetRecord] = {}
    for item in raw["targets"]:
        record = TargetRecord.model_validate(item)
        targets[record.target_id] = record
    return fixed_clock, targets
