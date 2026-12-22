"""S02 unit and boundary tests for bounded local executor and target-side redactor."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from inspection.executor import (
    COMMAND_SPECS,
    BoundedExecutor,
    RawRunnerResult,
    RecordingCommandRunner,
    ResourceLimits,
    build_fixed_argv,
    build_minimal_env,
    build_posix_rlimit_preexec,
    compute_effective_timeout,
    drain_bounded_chunks,
)
from inspection.policy import (
    MAX_OUTPUT_BYTES,
    MAX_TIMEOUT_SECONDS,
    OPERATION_REGISTRY,
    ActorContext,
    AgentInput,
    Cancellation,
    FakeClock,
    Operation,
    Policy,
    RepoContext,
    RequestBindingLedger,
    TargetRecord,
    load_targets_fixture,
)
from inspection.redactor import (
    contains_secret,
    redact_and_minimize,
    redact_error_message,
    redact_text,
    redact_value,
)

# Synthetic secret canaries assembled at runtime so static secret scanners do not flag source literals.
CANARY_PEM = "\n".join(
    (
        "".join(("-----BEGIN ", "RSA PRIVATE KEY-----")),
        "MIIEfakeKeyMaterial123",
        "".join(("-----END ", "RSA PRIVATE KEY-----")),
    )
)
CANARY_GH = "".join(("gh", "p_", "1234567890", "abcdefghijklmnop"))
CANARY_AWS = "".join(("AK", "IA", "1234567890", "ABCDEF"))
CANARY_GOOGLE = "".join(("AI", "za", "SyFakeKeyValue", "1234567890abcd"))
CANARY_SK = "".join(("sk", "-", "FakeSecretKeyMaterial", "987654321"))
CANARY_SLACK = "".join(("xo", "xb", "-", "1234567890", "-", "fakeTokenValue"))
CANARY_JWT = ".".join(("eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiJ1c2VyLWEifQ", "fakeSigValue12345"))
CANARY_URI = "".join(("postgres", "://", "svc_user", ":", "Sup3rS3cr3tPass", "@", "db.internal.test:5432/app"))


def _load_fixture() -> tuple[FakeClock, dict[str, TargetRecord]]:
    fixed_utc, targets = load_targets_fixture()
    return FakeClock(fixed_utc), targets


def _make_input(
    clock: FakeClock,
    target: TargetRecord,
    *,
    operation_id: str = "os_info",
    args: dict[str, Any] | None = None,
    actor_id: str = "owner-a",
    request_id: str = "req-s02-001",
    nonce: str = "nonce-s02-001",
    expires_in_seconds: float = 30.0,
    deadline_in_seconds: float = 60.0,
    cancelled: bool = False,
) -> AgentInput:
    now = clock.now()
    return AgentInput(
        run_id="run-a",
        agent_id="inspector",
        request_id=request_id,
        actor_id=actor_id,
        repo_context=RepoContext(
            repo_id="repo-a",
            ref="main",
            base_sha="2222222222222222222222222222222222222222",
            languages=("python",),
        ),
        target_id=target.target_id,
        operation=Operation(
            id=operation_id,
            args={} if args is None else args,
            nonce=nonce,
            expires_at=now + timedelta(seconds=expires_in_seconds),
            policy_revision=target.policy_revision,
        ),
        policy=Policy(
            revision=target.policy_revision,
            scope=target.scope,
            max_attempts=1,
            max_inspection_steps=12,
            max_inspection_loops=3,
        ),
        deadline_at=now + timedelta(seconds=deadline_in_seconds),
        cancellation=Cancellation(requested=cancelled, revision=1 if cancelled else 0),
        attempt=1,
    )


def test_command_specs_match_registry_and_forbid_unsafe_tools() -> None:
    assert set(COMMAND_SPECS.keys()) == set(OPERATION_REGISTRY.keys())
    with pytest.raises(TypeError):
        COMMAND_SPECS["run_shell"] = COMMAND_SPECS["os_info"]  # type: ignore[index]

    forbidden = {"sh", "bash", "sudo", "docker", "podman", "curl", "wget", "cat"}
    for spec in COMMAND_SPECS.values():
        assert spec.timeout_seconds <= MAX_TIMEOUT_SECONDS
        assert spec.max_output_bytes <= MAX_OUTPUT_BYTES
        if spec.kind == "argv":
            assert spec.argv_prefix
            assert spec.argv_prefix[0] not in forbidden
        else:
            assert spec.argv_prefix == ()
            assert spec.provider_id

    svc_argv = build_fixed_argv(COMMAND_SPECS["service_metadata"], {"unit": "app.service"})
    assert "--" in svc_argv
    assert svc_argv[-2:] == ("--", "app.service")

    ports_argv = build_fixed_argv(COMMAND_SPECS["listening_ports"], {"port": 443})
    assert ports_argv == ("ss", "-tulpn")


@pytest.mark.parametrize(
    ("target_key", "actor", "kwargs", "expected_code"),
    [
        ("target-a", ActorContext(actor_id="owner-a"), {"operation_id": "run_shell"}, "unknown_operation"),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "proxy_config_summary", "args": {"config_path": "/etc/nginx/../shadow"}},
            "invalid_operation_args",
        ),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "proxy_config_summary", "args": {"config_path": "/etc/shadow"}},
            "config_path_denied",
        ),
        (
            "target-a",
            ActorContext(actor_id="owner-a"),
            {"operation_id": "dns_records", "args": {"domain": "evil.example.test", "record_type": "A"}},
            "dns_domain_denied",
        ),
        ("target-b", ActorContext(actor_id="owner-a"), {}, "owner_mismatch"),
        ("target-a", ActorContext(actor_id="owner-a"), {"cancelled": True}, "cancelled"),
        ("target-a", ActorContext(actor_id="owner-a"), {"expires_in_seconds": -5}, "operation_expired"),
    ],
)
def test_denied_arguments_record_zero_runner_calls(
    target_key: str,
    actor: ActorContext,
    kwargs: dict[str, Any],
    expected_code: str,
) -> None:
    clock, targets = _load_fixture()
    runner = RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=CANARY_GH.encode()))
    executor = BoundedExecutor(runner)
    req = _make_input(clock, targets[target_key], **kwargs)

    res = executor.execute(req, targets[target_key], actor, clock)
    assert res.status == "denied"
    assert res.error is not None and res.error.code == expected_code
    assert res.output_redacted is None
    assert res.data_redacted is None
    assert runner.calls == []


def test_minimal_env_strips_ambient_credentials_and_hooks() -> None:
    dirty_env = {
        "GITHUB_TOKEN": CANARY_GH,
        "LLM_API_KEY": CANARY_SK,
        "DATABASE_URL": CANARY_URI,
        "REDIS_URL": "redis://:secretpass@127.0.0.1:6379",
        "TOKEN_ENCRYPTION_KEY": "fake-fernet-key",
        "AWS_SECRET_ACCESS_KEY": "fake-aws-secret",
        "LD_PRELOAD": "/tmp/evil.so",
        "PYTHONPATH": "/tmp/hijack",
        "PATH": "/tmp/evil:/usr/bin",
    }
    minimal = build_minimal_env(dirty_env)
    assert minimal["PATH"] == "/usr/sbin:/usr/bin:/sbin:/bin"
    assert "GITHUB_TOKEN" not in minimal
    assert "LLM_API_KEY" not in minimal
    assert "DATABASE_URL" not in minimal
    assert "REDIS_URL" not in minimal
    assert "TOKEN_ENCRYPTION_KEY" not in minimal
    assert "AWS_SECRET_ACCESS_KEY" not in minimal
    assert "LD_PRELOAD" not in minimal
    assert "PYTHONPATH" not in minimal
    with pytest.raises(TypeError):
        minimal["INJECTED"] = "nope"  # type: ignore[index]


def test_effective_timeout_uses_shortest_bound() -> None:
    limits = ResourceLimits()
    assert compute_effective_timeout(
        spec_timeout_seconds=15, limits=limits, now_seconds_to_deadline=60, now_seconds_to_expiry=30
    ) == 15.0
    assert compute_effective_timeout(
        spec_timeout_seconds=15, limits=limits, now_seconds_to_deadline=4.5, now_seconds_to_expiry=30
    ) == 4.5
    assert compute_effective_timeout(
        spec_timeout_seconds=15, limits=limits, now_seconds_to_deadline=60, now_seconds_to_expiry=2.0
    ) == 2.0


def test_timeout_stops_collection_and_never_transmits_partial_data() -> None:
    clock, targets = _load_fixture()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    req = _make_input(clock, target, deadline_in_seconds=5, expires_in_seconds=30)

    # Case 1: runner reports timed_out with raw canary bytes.
    r1 = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=None, stdout=CANARY_GH.encode(), stderr=CANARY_PEM.encode(), timed_out=True)
    )
    res1 = BoundedExecutor(r1).execute(req, target, actor, clock)
    assert res1.status == "timeout"
    assert res1.effective_timeout_seconds == 5.0
    assert res1.output_redacted is None and res1.stderr_redacted is None and res1.data_redacted is None
    assert CANARY_GH not in res1.model_dump_json()
    assert CANARY_PEM not in res1.model_dump_json()

    # Case 2: runner raises TimeoutError.
    def _raise_timeout(_: Any) -> RawRunnerResult:
        raise TimeoutError(CANARY_SK)

    r2 = RecordingCommandRunner(handler=_raise_timeout)
    res2 = BoundedExecutor(r2).execute(req, target, actor, clock)
    assert res2.status == "timeout"
    assert CANARY_SK not in res2.model_dump_json()

    # Case 3: fake clock advances beyond remaining deadline during call.
    def _slow_runner(_: Any) -> RawRunnerResult:
        clock.advance(seconds=6)
        return RawRunnerResult(exit_code=0, stdout=CANARY_AWS.encode())

    r3 = RecordingCommandRunner(handler=_slow_runner)
    res3 = BoundedExecutor(r3).execute(req, target, actor, clock)
    assert res3.status == "timeout"
    assert res3.output_redacted is None
    assert CANARY_AWS not in res3.model_dump_json()


def test_combined_output_overflow_discards_all_partial_data() -> None:
    clock, targets = _load_fixture()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    req = _make_input(clock, target)

    stdout_part = (CANARY_GH + "A").encode() + b"x" * (40 * 1024)
    stderr_part = (CANARY_AWS + "B").encode() + b"y" * (30 * 1024)
    runner = RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=stdout_part, stderr=stderr_part))

    res = BoundedExecutor(runner).execute(req, target, actor, clock)
    assert res.status == "output_limit_exceeded"
    assert res.output_redacted is None and res.stderr_redacted is None and res.data_redacted is None
    dumped = res.model_dump_json()
    assert CANARY_GH not in dumped
    assert CANARY_AWS not in dumped

    # Structured payload overflow also fails closed.
    big_req = _make_input(clock, target, request_id="req-s02-big", nonce="nonce-s02-big")
    big_runner = RecordingCommandRunner(
        result=RawRunnerResult(
            exit_code=0,
            structured_data={"os_id": "ubuntu", "kernel_release": CANARY_SK + "z" * (MAX_OUTPUT_BYTES + 10)},
        )
    )
    res_big = BoundedExecutor(big_runner).execute(big_req, target, actor, clock)
    assert res_big.status == "output_limit_exceeded"
    assert res_big.data_redacted is None
    assert CANARY_SK not in res_big.model_dump_json()


def test_drain_bounded_chunks_stops_reading_immediately_on_overflow() -> None:
    consumed = 0

    def _gen(count: int, chunk_size: int):
        nonlocal consumed
        for _ in range(count):
            consumed += 1
            yield b"a" * chunk_size

    out, err, total, overflow = drain_bounded_chunks(_gen(10, 16 * 1024), _gen(5, 16 * 1024))
    assert overflow is True
    assert out is None and err is None
    assert total > MAX_OUTPUT_BYTES
    assert consumed == 5  # stopped right after 5 * 16 KiB > 64 KiB


def test_redactor_scrubs_all_secret_classes_and_is_idempotent() -> None:
    sample = "\n".join(
        [
            CANARY_PEM,
            f"DATABASE_URL={CANARY_URI}",
            f"Authorization: Bearer {CANARY_JWT}",
            "proxy_set_header Authorization Basic dXNlcjpwYXNz;",
            "Cookie: conduit_sid=supersecretcookievalue",
            "ssl_certificate_key /etc/ssl/private/app.key;",
            "auth_basic_user_file /etc/nginx/.htpasswd;",
            f"gh={CANARY_GH} aws={CANARY_AWS} g={CANARY_GOOGLE} sk={CANARY_SK} sl={CANARY_SLACK}",
            '{"api_key": "json-secret-value-123", "has_secret": false, "max_tokens": 256}',
            "password: yaml-secret-value-456",
        ]
    )
    scrubbed, count = redact_text(sample)
    assert count > 0
    for canary in (
        "MIIEfakeKeyMaterial123",
        "Sup3rS3cr3tPass",
        CANARY_JWT,
        "dXNlcjpwYXNz",
        "supersecretcookievalue",
        "/etc/ssl/private/app.key",
        "/etc/nginx/.htpasswd",
        CANARY_GH,
        CANARY_AWS,
        CANARY_GOOGLE,
        CANARY_SK,
        CANARY_SLACK,
        "json-secret-value-123",
        "yaml-secret-value-456",
    ):
        assert canary not in scrubbed
    assert '"has_secret": false' in scrubbed
    assert '"max_tokens": 256' in scrubbed
    assert not contains_secret(scrubbed)

    # Second pass must be idempotent.
    second, second_count = redact_text(scrubbed)
    assert second == scrubbed
    assert second_count == 0

    # Placeholder prefix spoofing with trailing real secret data must still be detected and scrubbed.
    spoofed = "Cookie: [REDACTED:COOKIE] session=realval\npassword=[REDACTED:SECRET]leaked"
    assert contains_secret(spoofed)
    spoofed_clean, spoofed_count = redact_text(spoofed)
    assert spoofed_count == 2
    assert "realval" not in spoofed_clean
    assert "leaked" not in spoofed_clean
    assert not contains_secret(spoofed_clean)


def test_redact_and_minimize_drops_unauthorized_keys_and_scrubs_values() -> None:
    payload = {
        "os_id": "ubuntu",
        "version_id": "24.04",
        "kernel_release": f"6.8-{CANARY_GH}",
        "api_token": "never-emit-this-key-or-value",
        "raw_env": {"DB_PASSWORD": "never-emit-env-password"},
    }
    clean, redactions, dropped = redact_and_minimize(payload, ("os_id", "version_id", "kernel_release"))
    assert set(clean.keys()) == {"os_id", "version_id", "kernel_release"}
    assert dropped == 2
    assert redactions == 1
    assert CANARY_GH not in clean["kernel_release"]
    assert "never-emit" not in str(clean)

    nested, n_count = redact_value({"client_secret": "nested-secret", "enabled": True})
    assert nested == {"client_secret": "[REDACTED:SENSITIVE_FIELD]", "enabled": True}
    assert n_count == 1
    assert CANARY_SK not in redact_error_message(f"boom {CANARY_SK}\nline2")


def test_authorized_execution_scrubs_output_and_handles_cancellation_and_unavailable() -> None:
    clock, targets = _load_fixture()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    ledger = RequestBindingLedger()
    runner = RecordingCommandRunner(
        result=RawRunnerResult(
            exit_code=0,
            stdout=f"token={CANARY_GH}".encode(),
            structured_data={
                "software": "nginx",
                "config_path": "/etc/nginx/sites-enabled/app.conf",
                "routes": ["/api"],
                "secret_dump": "must-be-dropped",
            },
        )
    )
    req = _make_input(
        clock,
        target,
        operation_id="proxy_config_summary",
        args={"config_path": "/etc/nginx/sites-enabled/app.conf"},
    )
    res = BoundedExecutor(runner).execute(
        req,
        target,
        actor,
        clock,
        ledger=ledger,
        ambient_env={"GITHUB_TOKEN": CANARY_GH, "LLM_API_KEY": CANARY_SK},
    )
    assert res.status == "completed"
    assert len(runner.calls) == 1
    assert runner.calls[0].shell is False
    assert runner.calls[0].provider_id == "proxy_config_reader"
    assert "GITHUB_TOKEN" not in runner.calls[0].env
    assert res.redaction_count == 1
    assert res.dropped_field_count == 1
    assert CANARY_GH not in (res.output_redacted or "")
    assert res.data_redacted == {
        "software": "nginx",
        "config_path": "/etc/nginx/sites-enabled/app.conf",
        "routes": ["/api"],
    }

    # Cancel during execution discards output.
    req_cancel = _make_input(clock, target, request_id="req-s02-cancel", nonce="nonce-s02-cancel")
    res_cancel = BoundedExecutor(runner).execute(
        req_cancel, target, actor, clock, cancellation_check=lambda: True
    )
    assert res_cancel.status == "cancelled"
    assert res_cancel.output_redacted is None and res_cancel.data_redacted is None

    # Unavailable tool/provider returns explicit unavailable status.
    unavail_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=None, unavailable_reason="Restricted provider missing")
    )
    req_unavail = _make_input(clock, target, request_id="req-s02-unavail", nonce="nonce-s02-unavail")
    res_unavail = BoundedExecutor(unavail_runner).execute(req_unavail, target, actor, clock)
    assert res_unavail.status == "unavailable"
    assert res_unavail.error is not None and res_unavail.error.code == "tool_unavailable"


def test_posix_rlimit_hook_applies_limits_when_resource_module_present() -> None:
    recorded: list[tuple[int, tuple[int, int]]] = []
    fake_resource = SimpleNamespace(
        RLIMIT_CPU=1,
        RLIMIT_AS=2,
        RLIMIT_NOFILE=3,
        RLIMIT_NPROC=4,
        setrlimit=lambda kind, pair: recorded.append((kind, pair)),
    )
    limits = ResourceLimits()
    hook = build_posix_rlimit_preexec(limits, resource_module=fake_resource)
    assert hook is not None
    hook()
    assert recorded == [
        (1, (limits.max_cpu_seconds, limits.max_cpu_seconds)),
        (2, (limits.max_memory_bytes, limits.max_memory_bytes)),
        (3, (limits.max_open_files, limits.max_open_files)),
        (4, (limits.max_processes, limits.max_processes)),
    ]
