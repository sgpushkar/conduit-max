"""S04 unit and boundary tests for proxy, rate-limit, DNS, and container collectors."""

from __future__ import annotations

import ast
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from inspection.containers import collect_container_inventory
from inspection.dns import collect_dns_records
from inspection.executor import BoundedExecutor, RawRunnerResult, RecordingCommandRunner
from inspection.policy import (
    ActorContext,
    AgentInput,
    Cancellation,
    FakeClock,
    Operation,
    Policy,
    RepoContext,
    TargetRecord,
    load_targets_fixture,
)
from inspection.proxy import collect_proxy_config_summary, collect_rate_limit_policy
from inspection.redactor import contains_secret

CONTAINER_A = "abcdef012345"
CONTAINER_B = "1234567890ab"


def _load_fixture() -> tuple[FakeClock, dict[str, TargetRecord]]:
    fixed_utc, targets = load_targets_fixture()
    return FakeClock(fixed_utc), targets


def _make_input(
    clock: FakeClock,
    target: TargetRecord,
    *,
    operation_id: str,
    args: dict[str, Any] | None = None,
    request_id: str = "req-s04-001",
    nonce: str = "nonce-s04-001",
) -> AgentInput:
    now = clock.now()
    return AgentInput(
        run_id="run-a",
        agent_id="inspector",
        request_id=request_id,
        actor_id="owner-a",
        repo_context=RepoContext(
            repo_id="repo-a",
            ref="main",
            base_sha="4444444444444444444444444444444444444444",
            languages=("python",),
            routes=("/api",),
        ),
        target_id=target.target_id,
        operation=Operation(
            id=operation_id,
            args={} if args is None else args,
            nonce=nonce,
            expires_at=now + timedelta(seconds=30),
            policy_revision=target.policy_revision,
        ),
        policy=Policy(
            revision=target.policy_revision,
            scope=target.scope,
            max_attempts=1,
            max_inspection_steps=12,
            max_inspection_loops=3,
        ),
        deadline_at=now + timedelta(seconds=60),
        cancellation=Cancellation(requested=False, revision=0),
        attempt=1,
    )


def test_proxy_config_handles_complete_incomplete_includes_symlink_and_secrets() -> None:
    clock, targets = _load_fixture()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    cfg = "/etc/nginx/sites-enabled/app.conf"
    fake_sk = "".join(("sk", "-", "ProxySecretCanary987654321"))

    # Complete provider JSON drops unauthorized keys and keeps only safe forwarded headers.
    complete_payload = {
        "software": "nginx",
        "config_path": cfg,
        "routes": ["/api", "/health"],
        "tls_protocols": ["TLSv1.2", "TLSv1.3"],
        "forwarded_headers": ["X-Forwarded-For", "Authorization", "X-Forwarded-Proto"],
        "includes_complete": True,
        "raw_dump": f"secret={fake_sk}",
    }
    res_ok = collect_proxy_config_summary(
        BoundedExecutor(
            RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=json.dumps(complete_payload).encode()))
        ),
        _make_input(clock, target, operation_id="proxy_config_summary", args={"config_path": cfg}),
        target,
        actor,
        clock,
    )
    assert res_ok.coverage.status == "completed"
    facts = res_ok.observations[0].facts
    assert facts["forwarded_headers"] == ["X-Forwarded-For", "X-Forwarded-Proto"]
    assert "raw_dump" not in facts
    assert "capabilities" not in res_ok.to_contract_dict()
    assert fake_sk not in res_ok.model_dump_json()

    # Incomplete include directive in Nginx text produces explicit incomplete coverage.
    nginx_text = "\n".join(
        [
            "server {",
            "  ssl_protocols TLSv1.2 TLSv1.3;",
            "  ssl_certificate_key /etc/ssl/private/app.key;",
            "  auth_basic_user_file /etc/nginx/.htpasswd;",
            "  proxy_set_header X-Real-IP $remote_addr;",
            f"  proxy_set_header Authorization Bearer {fake_sk};",
            "  include /etc/nginx/conf.d/*.conf;",
            "  location /api { proxy_pass http://127.0.0.1:8000; }",
            "}",
        ]
    )
    res_inc = collect_proxy_config_summary(
        BoundedExecutor(RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=nginx_text.encode()))),
        _make_input(
            clock,
            target,
            operation_id="proxy_config_summary",
            args={"config_path": cfg},
            request_id="req-proxy-inc",
            nonce="n-proxy-inc",
        ),
        target,
        actor,
        clock,
    )
    assert res_inc.coverage.status == "incomplete"
    assert res_inc.coverage.reason is not None
    assert "proxy_includes_incomplete" in res_inc.observations[0].limitations
    assert res_inc.observations[0].facts["routes"] == ["/api"]
    assert res_inc.observations[0].facts["forwarded_headers"] == ["X-Real-IP"]
    dumped = res_inc.model_dump_json()
    assert "/etc/ssl/private/app.key" not in dumped
    assert "/etc/nginx/.htpasswd" not in dumped
    assert fake_sk not in dumped
    assert not contains_secret(dumped)

    # Provider flagging symlink rejects with incomplete coverage and zero observations.
    sym_payload = {"software": "nginx", "config_path": cfg, "is_symlink": True, "includes_complete": True}
    res_sym = collect_proxy_config_summary(
        BoundedExecutor(
            RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=json.dumps(sym_payload).encode()))
        ),
        _make_input(
            clock,
            target,
            operation_id="proxy_config_summary",
            args={"config_path": cfg},
            request_id="req-proxy-sym",
            nonce="n-proxy-sym",
        ),
        target,
        actor,
        clock,
    )
    assert res_sym.coverage.status == "incomplete"
    assert res_sym.observations == ()

    # Missing includes_complete cannot be treated as complete.
    unknown_inc = {"software": "nginx", "config_path": cfg, "routes": ["/api"]}
    res_unk = collect_proxy_config_summary(
        BoundedExecutor(
            RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=json.dumps(unknown_inc).encode()))
        ),
        _make_input(
            clock,
            target,
            operation_id="proxy_config_summary",
            args={"config_path": cfg},
            request_id="req-proxy-unk",
            nonce="n-proxy-unk",
        ),
        target,
        actor,
        clock,
    )
    assert res_unk.coverage.status == "incomplete"
    assert res_unk.observations[0].facts["includes_complete"] is None

    # Unsafe traversal path records zero runner calls.
    bad_runner = RecordingCommandRunner()
    res_bad = collect_proxy_config_summary(
        BoundedExecutor(bad_runner),
        _make_input(
            clock,
            target,
            operation_id="proxy_config_summary",
            args={"config_path": "/etc/nginx/../shadow"},
            request_id="req-proxy-bad",
            nonce="n-proxy-bad",
        ),
        target,
        actor,
        clock,
    )
    assert res_bad.coverage.status == "skipped"
    assert bad_runner.calls == []


def test_rate_limit_policy_parses_nginx_directives_and_flags_gaps() -> None:
    clock, targets = _load_fixture()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    cfg = "/etc/nginx/sites-enabled/app.conf"

    rl_text = "\n".join(
        [
            "limit_req_zone $binary_remote_addr zone=api_limit:10m rate=10r/s;",
            "location /api {",
            "  limit_req zone=api_limit burst=20 nodelay;",
            "}",
        ]
    )
    res_rl = collect_rate_limit_policy(
        BoundedExecutor(RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=rl_text.encode()))),
        _make_input(clock, target, operation_id="rate_limit_policy", args={"config_path": cfg}),
        target,
        actor,
        clock,
    )
    assert res_rl.coverage.status == "completed"
    assert res_rl.observations[0].facts["zones"] == [{"zone": "api_limit", "rate": "10r/s"}]
    assert res_rl.observations[0].facts["route_limits"] == [{"route": "/api", "zone": "api_limit", "burst": 20}]
    assert res_rl.observations[0].facts["scope"] == "route"

    # Empty directives record explicit limitation without claiming unprotected.
    res_empty = collect_rate_limit_policy(
        BoundedExecutor(
            RecordingCommandRunner(
                result=RawRunnerResult(exit_code=0, stdout=b"server { location /health { return 200; } }")
            )
        ),
        _make_input(
            clock,
            target,
            operation_id="rate_limit_policy",
            args={"config_path": cfg},
            request_id="req-rl-empty",
            nonce="n-rl-empty",
        ),
        target,
        actor,
        clock,
    )
    assert res_empty.coverage.status == "completed"
    assert "no_rate_limit_directives_observed_do_not_infer_unprotected" in res_empty.observations[0].limitations


def test_dns_records_filters_out_of_scope_and_metadata_answers_and_scrubs_txt() -> None:
    clock, targets = _load_fixture()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")

    # Out-of-scope domain denied with zero runner calls.
    bad_runner = RecordingCommandRunner()
    res_denied = collect_dns_records(
        BoundedExecutor(bad_runner),
        _make_input(clock, target, operation_id="dns_records", args={"domain": "evil.example.test", "record_type": "A"}),
        target,
        actor,
        clock,
    )
    assert res_denied.coverage.status == "skipped"
    assert bad_runner.calls == []

    # Mix of valid answer, out-of-scope owner record, and link-local metadata IP.
    dig_out = "\n".join(
        [
            "app.example.test. 300 IN A 93.184.216.34",
            "other.example.test. 300 IN A 93.184.216.35",
            "app.example.test. 60 IN A 169.254.169.254",
            "app.example.test. 60 IN A 0.0.0.0",
        ]
    )
    res_dns = collect_dns_records(
        BoundedExecutor(RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=dig_out.encode()))),
        _make_input(
            clock,
            target,
            operation_id="dns_records",
            args={"domain": "app.example.test", "record_type": "A"},
            request_id="req-dns-1",
            nonce="n-dns-1",
        ),
        target,
        actor,
        clock,
    )
    assert res_dns.coverage.status == "incomplete"
    facts = res_dns.observations[0].facts
    assert facts["answers"] == ["93.184.216.34"]
    assert facts["ttl"] == 300
    assert facts["dnssec_status"] == "unknown"
    assert "out_of_scope_dns_records_filtered" in res_dns.observations[0].limitations
    assert "blocked_unapproved_dns_answer" in res_dns.observations[0].limitations
    assert "169.254.169.254" not in res_dns.model_dump_json()
    assert "other.example.test" not in res_dns.model_dump_json()

    # Secret canary inside TXT record must be scrubbed.
    fake_gh = "".join(("gh", "p_", "1122334455", "abcdefghijklmnop"))
    txt_out = f'app.example.test. 120 IN TXT "token={fake_gh}"\n'
    res_txt = collect_dns_records(
        BoundedExecutor(RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=txt_out.encode()))),
        _make_input(
            clock,
            target,
            operation_id="dns_records",
            args={"domain": "app.example.test", "record_type": "TXT"},
            request_id="req-dns-txt",
            nonce="n-dns-txt",
        ),
        target,
        actor,
        clock,
    )
    assert fake_gh not in res_txt.model_dump_json()
    assert "target_side_redaction_applied" in res_txt.observations[0].limitations


def test_container_inventory_requires_provider_drops_secrets_and_has_no_daemon_client() -> None:
    clock, targets = _load_fixture()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")

    # Missing provider returns explicit unavailable coverage with zero observations.
    unavail_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=None, unavailable_reason="Restricted container provider not configured")
    )
    res_unavail = collect_container_inventory(
        BoundedExecutor(unavail_runner),
        _make_input(clock, target, operation_id="container_inventory", args={"include_stopped": False}),
        target,
        actor,
        clock,
    )
    assert res_unavail.coverage.status == "unavailable"
    assert res_unavail.coverage.reason is not None
    assert res_unavail.observations == ()

    # Provider payload filters stopped containers, strips env/cmd/labels/host mount sources.
    fake_aws = "".join(("AK", "IA", "0011223344", "ZYXWVU"))
    payload = {
        "containers": [
            {
                "container_id": CONTAINER_A,
                "image_ref": "app:1.0.0",
                "state": "running",
                "user": "",
                "privileged": True,
                "cap_add": ["SYS_ADMIN"],
                "published_ports": [
                    {"container_port": 8000, "host_port": 8000, "host_ip": "0.0.0.0", "protocol": "tcp"}
                ],
                "mounts": [{"source": "/secret/host/path", "target": "/var/run/docker.sock"}],
                "security_opt": ["no-new-privileges:false"],
                "network_mode": "bridge",
                "env": [f"AWS_ACCESS_KEY_ID={fake_aws}"],
                "cmd": ["python", "server.py"],
                "labels": {"secret_label": "never-emit"},
            },
            {
                "container_id": CONTAINER_B,
                "image_ref": "old:0.1.0",
                "state": "exited",
                "user": "appuser",
                "privileged": False,
            },
        ]
    }
    res_ok = collect_container_inventory(
        BoundedExecutor(
            RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=json.dumps(payload).encode()))
        ),
        _make_input(
            clock,
            target,
            operation_id="container_inventory",
            args={"include_stopped": False},
            request_id="req-ctr-ok",
            nonce="n-ctr-ok",
        ),
        target,
        actor,
        clock,
    )
    assert res_ok.coverage.status == "completed"
    assert len(res_ok.observations) == 1
    facts = res_ok.observations[0].facts
    assert facts["container_id"] == CONTAINER_A
    assert facts["user"] is None
    assert facts["privileged"] is True
    assert facts["published_ports"] == [
        {"container_port": 8000, "host_port": 8000, "protocol": "tcp", "bind_class": "wildcard"}
    ]
    assert facts["mount_targets"] == ["/var/run/docker.sock"]
    assert "host_mount_sources_omitted" in res_ok.observations[0].limitations
    assert "container_user_unknown" in res_ok.observations[0].limitations
    dumped = res_ok.model_dump_json()
    assert fake_aws not in dumped
    assert "/secret/host/path" not in dumped
    assert "never-emit" not in dumped
    assert CONTAINER_B not in dumped
    assert "capabilities" not in res_ok.to_contract_dict()

    # Static AST audit: containers.py must not import direct daemon/network/subprocess clients.
    containers_path = Path(__file__).resolve().parent.parent / "inspection" / "containers.py"
    tree = ast.parse(containers_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint({"subprocess", "socket", "httpx", "urllib", "docker", "podman"})
