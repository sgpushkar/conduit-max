"""S05 · Hardened outbound HTTPS polling and heartbeat client.

Enforces pinned ``https://`` control-plane origin (rejecting plaintext ``http://``,
embedded userinfo, query strings, and metadata/link-local/unspecified addresses),
``verify=True`` TLS certificate validation, ``follow_redirects=False`` (treating all
``3xx`` responses as terminal denials), ``Authorization: Bearer`` header auth (never URL
or argv), and bounded exponential reconnect backoff with zero retries on ``3xx``/``4xx``.
"""

from __future__ import annotations

import asyncio
import ipaddress
import urllib.parse
from collections.abc import Awaitable, Callable
from typing import Any, Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from inspection.policy import MAX_TIMEOUT_SECONDS, NonEmptyStr, NonNegInt
from inspection.redactor import redact_error_message

_AWS_IPV6_METADATA = ipaddress.ip_address("fd00:ec2::254")
_BLOCKED_HOSTNAMES = frozenset({"metadata.google.internal", "metadata.goog"})
_DEFAULT_HEARTBEAT_PATH = "/api/agent/heartbeat"
_DEFAULT_POLL_PATH = "/api/agent/poll"


def validate_control_plane_origin(origin: str) -> str:
    """Validate and normalize a pinned ``https://`` control-plane origin."""
    if not origin or origin != origin.strip():
        raise ValueError("Control-plane origin must be nonempty without outer whitespace.")
    parts = urllib.parse.urlsplit(origin)
    if parts.scheme.lower() != "https":
        raise ValueError("Control-plane origin must use https://.")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Control-plane origin must not embed userinfo or credentials.")
    if parts.query or parts.fragment:
        raise ValueError("Control-plane origin must not contain query parameters or fragments.")
    if parts.path not in ("", "/"):
        raise ValueError("Control-plane origin must not include a base path.")
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError("Control-plane origin requires a valid hostname.")
    if host in _BLOCKED_HOSTNAMES:
        raise ValueError("Metadata hostnames are forbidden as control-plane origins.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        check = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip
        if check.is_link_local or check.is_unspecified or check.is_multicast:
            raise ValueError("Link-local, metadata, or unspecified IPs are forbidden.")
        if isinstance(ip, ipaddress.IPv6Address) and ip == _AWS_IPV6_METADATA:
            raise ValueError("Metadata IPv6 address is forbidden.")
    port_suffix = f":{parts.port}" if parts.port is not None else ""
    formatted_host = f"[{host}]" if ":" in host else host
    return f"https://{formatted_host}{port_suffix}"


def _validate_endpoint_path(path: str) -> str:
    if not path or not path.startswith("/") or path.startswith("//"):
        raise ValueError("Agent endpoint path must be a single-slash relative path.")
    if "?" in path or "#" in path or ".." in path or "\\" in path:
        raise ValueError("Agent endpoint path must not contain queries, fragments, or traversal.")
    return path


def _validate_credential(credential: str) -> str:
    if not credential or credential != credential.strip():
        raise ValueError("Machine credential must be nonempty without outer whitespace.")
    if any(ord(ch) < 33 or ord(ch) > 126 for ch in credential):
        raise ValueError("Machine credential contains invalid header characters.")
    return credential


class BackoffPolicy(BaseModel):
    """Bounded exponential reconnect backoff settings."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    base_seconds: float = Field(default=1.0, gt=0.0, le=30.0)
    multiplier: float = Field(default=2.0, ge=1.0, le=4.0)
    max_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    max_retries: StrictInt = Field(default=3, ge=0, le=10)

    def delay_for_attempt(self, attempt_index: int) -> float:
        """Return bounded delay in seconds for zero-based retry index."""
        if attempt_index < 0:
            raise ValueError("attempt_index must be >= 0.")
        raw = self.base_seconds * (self.multiplier**attempt_index)
        return float(min(raw, self.max_seconds))


class ClientResponse(BaseModel):
    """Sanitized result of one outbound heartbeat or poll operation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: StrictBool
    status_code: Optional[StrictInt] = None
    reason_code: NonEmptyStr
    attempts: StrictInt = Field(ge=1)
    delays_seconds: tuple[float, ...] = ()
    payload: Optional[dict[str, Any]] = None
    error_redacted: Optional[NonEmptyStr] = None


class OutboundAgentClient:
    """Outbound-only HTTPS client with TLS verification, no redirects, and bounded backoff."""

    def __init__(
        self,
        *,
        origin: str,
        target_id: str,
        machine_credential: str,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        backoff: Optional[BackoffPolicy] = None,
        timeout_seconds: float = float(MAX_TIMEOUT_SECONDS),
        heartbeat_path: str = _DEFAULT_HEARTBEAT_PATH,
        poll_path: str = _DEFAULT_POLL_PATH,
        sleep_fn: Optional[Callable[[float], Awaitable[None]]] = None,
    ) -> None:
        self.origin = validate_control_plane_origin(origin)
        if not target_id or target_id != target_id.strip():
            raise ValueError("target_id must be nonempty.")
        self.target_id = target_id
        self._credential = _validate_credential(machine_credential)
        self._transport = transport
        self.backoff = backoff or BackoffPolicy()
        self.timeout_seconds = min(float(timeout_seconds), float(MAX_TIMEOUT_SECONDS))
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")
        self.heartbeat_path = _validate_endpoint_path(heartbeat_path)
        self.poll_path = _validate_endpoint_path(poll_path)
        self._sleep_fn = sleep_fn or asyncio.sleep

    def rotate_credential(self, new_credential: str) -> None:
        """Replace the in-memory rotating machine credential for subsequent requests."""
        self._credential = _validate_credential(new_credential)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._credential}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def _post_json(self, path: str, body: dict[str, Any]) -> ClientResponse:
        url = f"{self.origin}{path}"
        delays: list[float] = []
        max_attempts = 1 + self.backoff.max_retries

        # Enforce TLS verification and disable redirects unconditionally.
        async with httpx.AsyncClient(
            transport=self._transport,
            trust_env=False,
            verify=True,
            follow_redirects=False,
            timeout=httpx.Timeout(self.timeout_seconds),
        ) as client:
            for attempt in range(1, max_attempts + 1):
                try:
                    resp = await client.post(url, json=body, headers=self._headers())
                except httpx.TransportError as exc:
                    if attempt >= max_attempts:
                        return ClientResponse(
                            ok=False,
                            reason_code="transport_error",
                            attempts=attempt,
                            delays_seconds=tuple(delays),
                            error_redacted=redact_error_message(
                                f"Outbound transport failure: {type(exc).__name__}"
                            ),
                        )
                    delay = self.backoff.delay_for_attempt(attempt - 1)
                    delays.append(delay)
                    await self._sleep_fn(delay)
                    continue

                if 300 <= resp.status_code < 400:
                    return ClientResponse(
                        ok=False,
                        status_code=resp.status_code,
                        reason_code="redirect_denied",
                        attempts=attempt,
                        delays_seconds=tuple(delays),
                        error_redacted="Redirect refused by outbound agent client policy.",
                    )

                if 400 <= resp.status_code < 500:
                    code = "unauthorized" if resp.status_code in (401, 403) else "request_rejected"
                    return ClientResponse(
                        ok=False,
                        status_code=resp.status_code,
                        reason_code=code,
                        attempts=attempt,
                        delays_seconds=tuple(delays),
                        error_redacted=redact_error_message(
                            f"Control plane rejected request with HTTP {resp.status_code}."
                        ),
                    )

                if resp.status_code >= 500:
                    if attempt >= max_attempts:
                        return ClientResponse(
                            ok=False,
                            status_code=resp.status_code,
                            reason_code="server_error",
                            attempts=attempt,
                            delays_seconds=tuple(delays),
                            error_redacted=redact_error_message(
                                f"Control plane returned HTTP {resp.status_code}."
                            ),
                        )
                    delay = self.backoff.delay_for_attempt(attempt - 1)
                    delays.append(delay)
                    await self._sleep_fn(delay)
                    continue

                try:
                    data = resp.json() if resp.content else {}
                except ValueError:
                    return ClientResponse(
                        ok=False,
                        status_code=resp.status_code,
                        reason_code="invalid_json_response",
                        attempts=attempt,
                        delays_seconds=tuple(delays),
                        error_redacted="Control plane returned non-JSON response.",
                    )
                if not isinstance(data, dict):
                    return ClientResponse(
                        ok=False,
                        status_code=resp.status_code,
                        reason_code="invalid_response_shape",
                        attempts=attempt,
                        delays_seconds=tuple(delays),
                        error_redacted="Control plane response must be a JSON object.",
                    )
                return ClientResponse(
                    ok=True,
                    status_code=resp.status_code,
                    reason_code="ok",
                    attempts=attempt,
                    delays_seconds=tuple(delays),
                    payload=data,
                )

        return ClientResponse(
            ok=False,
            reason_code="retries_exhausted",
            attempts=max_attempts,
            delays_seconds=tuple(delays),
            error_redacted="Outbound reconnect retries exhausted.",
        )

    async def send_heartbeat(self, *, policy_revision: int) -> ClientResponse:
        return await self._post_json(
            self.heartbeat_path,
            {"target_id": self.target_id, "policy_revision": policy_revision},
        )

    async def poll_once(self, *, policy_revision: int) -> ClientResponse:
        return await self._post_json(
            self.poll_path,
            {"target_id": self.target_id, "policy_revision": policy_revision},
        )
