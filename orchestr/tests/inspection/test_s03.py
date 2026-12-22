"""S03 unit and boundary tests for host inventory, network topology, and firewall gaps."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from inspection.executor import BoundedExecutor, RawRunnerResult, RecordingCommandRunner
from inspection.host import (
    collect_os_info,
    collect_service_metadata,
    collect_services_list,
    load_linux_fixture,
)
from inspection.network import (
    classify_address,
    collect_firewall_summary,
    collect_listening_ports,
    collect_network_interfaces,
)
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
from inspection.redactor import contains_secret


def _load_fixtures() -> tuple[FakeClock, dict[str, TargetRecord], dict[str, Any]]:
    fixed_utc, targets = load_targets_fixture()
    return FakeClock(fixed_utc), targets, load_linux_fixture()


def _make_input(
    clock: FakeClock,
    target: TargetRecord,
    *,
    operation_id: str,
    args: dict[str, Any] | None = None,
    request_id: str = "req-s03-001",
    nonce: str = "nonce-s03-001",
    actor_id: str = "owner-a",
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
            base_sha="3333333333333333333333333333333333333333",
            languages=("python",),
            declared_ports=(8000,),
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


def test_classify_address_preserves_family_and_special_ranges() -> None:
    assert classify_address("127.0.0.1", unspecified_label="wildcard")[:2] == ("ipv4", "loopback")
    assert classify_address("10.0.1.15", unspecified_label="wildcard")[:2] == ("ipv4", "private")
    assert classify_address("0.0.0.0", unspecified_label="wildcard")[:2] == ("ipv4", "wildcard")
    assert classify_address("::", unspecified_label="wildcard")[:2] == ("ipv6", "wildcard")
    assert classify_address("::1", unspecified_label="wildcard")[:2] == ("ipv6", "loopback")
    assert classify_address("fd00::15", unspecified_label="wildcard")[:2] == ("ipv6", "private")
    assert classify_address("fe80::1%eth0", unspecified_label="wildcard") == (
        "ipv6",
        "link_local",
        ("ipv6_zone_id_stripped",),
    )
    assert classify_address("::ffff:127.0.0.1", unspecified_label="wildcard") == (
        "ipv6",
        "loopback",
        ("ipv4_mapped_ipv6",),
    )
    assert classify_address("93.184.216.34", unspecified_label="wildcard")[:2] == ("ipv4", "public")
    assert classify_address("203.0.113.10", unspecified_label="wildcard")[:2] == ("ipv4", "private")
    assert classify_address("*", unspecified_label="wildcard")[:2] == (None, "wildcard")


def test_os_info_and_services_apply_target_field_filtering_and_redaction() -> None:
    clock, targets, linux = _load_fixtures()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")

    # uname text leaves version_id absent and records explicit limitation.
    uname_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=0, stdout=linux["os_info_uname"].encode())
    )
    res_uname = collect_os_info(
        BoundedExecutor(uname_runner),
        _make_input(clock, target, operation_id="os_info"),
        target,
        actor,
        clock,
    )
    assert res_uname.coverage.status == "completed"
    assert res_uname.observations[0].facts == {
        "os_id": "linux",
        "kernel_release": "6.8.0-synthetic-generic",
        "architecture": "x86_64",
    }
    assert "os_release_version_unavailable" in res_uname.observations[0].limitations
    assert "capabilities" not in res_uname.to_contract_dict()

    # Structured OS JSON drops unauthorized 'hostname'.
    struct_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=0, stdout=linux["os_info_structured"].encode())
    )
    res_struct = collect_os_info(
        BoundedExecutor(struct_runner),
        _make_input(clock, target, operation_id="os_info", request_id="req-os-2", nonce="n-os-2"),
        target,
        actor,
        clock,
    )
    assert res_struct.observations[0].facts["version_id"] == "24.04"
    assert "hostname" not in res_struct.observations[0].facts

    # services_list honors state filter and drops description (not in target-a allowed_fields).
    svc_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=0, stdout=linux["services_list"].encode())
    )
    res_svcs = collect_services_list(
        BoundedExecutor(svc_runner),
        _make_input(
            clock,
            target,
            operation_id="services_list",
            args={"state": "failed"},
            request_id="req-svc-1",
            nonce="n-svc-1",
        ),
        target,
        actor,
        clock,
    )
    assert res_svcs.coverage.status == "completed"
    assert len(res_svcs.observations) == 1
    assert res_svcs.observations[0].facts == {
        "unit": "failed-job.service",
        "active_state": "failed",
        "sub_state": "failed",
    }
    assert "description" not in res_svcs.observations[0].facts

    # service_metadata drops ExecStart & capability_bounding_set and scrubs injected canary.
    fake_token = "".join(("gh", "p_", "9876543210", "zyxwvutsrqponmlk"))
    meta_stdout = f"{linux['service_metadata_nginx']}Environment=API_TOKEN={fake_token}\n"
    meta_runner = RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=meta_stdout.encode()))
    res_meta = collect_service_metadata(
        BoundedExecutor(meta_runner),
        _make_input(
            clock,
            target,
            operation_id="service_metadata",
            args={"unit": "nginx.service"},
            request_id="req-meta-1",
            nonce="n-meta-1",
        ),
        target,
        actor,
        clock,
    )
    assert res_meta.coverage.status == "completed"
    facts = res_meta.observations[0].facts
    assert facts == {
        "unit": "nginx.service",
        "user": "www-data",
        "group": "www-data",
        "no_new_privileges": True,
        "protect_system": "strict",
    }
    assert "capability_bounding_set" not in facts
    assert fake_token not in res_meta.model_dump_json()
    assert not contains_secret(res_meta.model_dump_json())

    # Empty User= / Group= stays explicitly unknown rather than inventing root or dropping.
    unk_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=0, stdout=linux["service_metadata_unknown_user"].encode())
    )
    res_unk = collect_service_metadata(
        BoundedExecutor(unk_runner),
        _make_input(
            clock,
            target,
            operation_id="service_metadata",
            args={"unit": "app.service"},
            request_id="req-meta-2",
            nonce="n-meta-2",
        ),
        target,
        actor,
        clock,
    )
    assert res_unk.observations[0].facts["user"] is None
    assert "service_user_unknown" in res_unk.observations[0].limitations
    assert "service_group_unknown" in res_unk.observations[0].limitations


def test_network_interfaces_retain_loopback_private_and_ipv6_context() -> None:
    clock, targets, linux = _load_fixtures()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=0, stdout=json.dumps(linux["ip_addr_json"]).encode())
    )
    res = collect_network_interfaces(
        BoundedExecutor(runner),
        _make_input(clock, target, operation_id="network_interfaces"),
        target,
        actor,
        clock,
    )
    assert res.coverage.status == "completed"
    observed = {(o.facts["name"], o.facts["family"], o.facts["address_class"]) for o in res.observations}
    assert ("lo", "ipv4", "loopback") in observed
    assert ("lo", "ipv6", "loopback") in observed
    assert ("eth0", "ipv4", "private") in observed
    assert ("eth0", "ipv6", "private") in observed
    assert ("eth0", "ipv6", "link_local") in observed
    # Raw IP addresses are omitted from network_interfaces allowlisted facts.
    assert all("local" not in o.facts for o in res.observations)


def test_listening_ports_retain_context_separate_unknown_owner_and_filter_scope() -> None:
    clock, targets, linux = _load_fixtures()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=0, stdout=linux["ss_tulpn"].encode())
    )
    res = collect_listening_ports(
        BoundedExecutor(runner),
        _make_input(clock, target, operation_id="listening_ports"),
        target,
        actor,
        clock,
    )
    assert res.coverage.status == "completed"
    assert res.coverage.reason is not None and "1 listener(s) excluded" in res.coverage.reason

    by_endpoint = {(o.facts["protocol"], o.facts["bind_address"], o.facts["port"]): o for o in res.observations}
    # Out-of-scope port 22 must not appear.
    assert ("tcp", "0.0.0.0", 22) not in by_endpoint
    assert ":22 " not in res.model_dump_json()

    # Loopback with known owner.
    lo4 = by_endpoint[("tcp", "127.0.0.1", 8000)]
    assert lo4.facts["bind_class"] == "loopback"
    assert lo4.facts["owner_name"] == "uvicorn"
    assert "owner_unknown_unprivileged" not in lo4.limitations

    # Wildcard IPv4 without owner stays explicitly unknown (never dropped or invented).
    wild4 = by_endpoint[("tcp", "0.0.0.0", 443)]
    assert wild4.facts["bind_class"] == "wildcard"
    assert wild4.facts["owner_name"] is None
    assert "owner_unknown_unprivileged" in wild4.limitations

    # Wildcard IPv6 with known owner (bind_address is stored unbracketed).
    wild6 = by_endpoint[("tcp", "::", 80)]
    assert wild6.facts["bind_class"] == "wildcard"
    assert wild6.facts["owner_name"] == "nginx"
    assert "ipv6_listener" in wild6.limitations

    # Loopback IPv6 and IPv4-mapped IPv6 retain context and unknown owner.
    lo6 = by_endpoint[("tcp", "::1", 8000)]
    assert lo6.facts["bind_class"] == "loopback"
    assert lo6.facts["owner_name"] is None
    assert "ipv6_listener" in lo6.limitations

    mapped = by_endpoint[("tcp", "::ffff:127.0.0.1", 8000)]
    assert mapped.facts["bind_class"] == "loopback"
    assert "ipv4_mapped_ipv6" in mapped.limitations

    # Private UDP binding retained.
    priv_udp = by_endpoint[("udp", "10.0.1.15", 443)]
    assert priv_udp.facts["bind_class"] == "private"
    assert priv_udp.facts["owner_name"] is None


def test_firewall_summary_handles_available_empty_and_restricted_access() -> None:
    clock, targets, linux = _load_fixtures()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")

    # Available nft ruleset extracts sanitized policy & rules.
    ok_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=0, stdout=json.dumps(linux["nft_ruleset_ok"]).encode())
    )
    res_ok = collect_firewall_summary(
        BoundedExecutor(ok_runner),
        _make_input(clock, target, operation_id="firewall_summary"),
        target,
        actor,
        clock,
    )
    assert res_ok.coverage.status == "completed"
    assert res_ok.observations[0].facts["backend"] == "nftables"
    assert res_ok.observations[0].facts["default_inbound_policy"] == "drop"
    assert "tcp.dport=443 accept" in res_ok.observations[0].facts["rules_summary"]
    assert "host_firewall_only_cloud_firewall_unknown" in res_ok.observations[0].limitations

    # Restricted access returns explicit unavailable coverage with zero invented rules.
    denied_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=1, stderr=linux["nft_permission_denied_stderr"].encode())
    )
    res_denied = collect_firewall_summary(
        BoundedExecutor(denied_runner),
        _make_input(clock, target, operation_id="firewall_summary", request_id="req-fw-2", nonce="n-fw-2"),
        target,
        actor,
        clock,
    )
    assert res_denied.coverage.status == "unavailable"
    assert res_denied.coverage.reason is not None
    assert res_denied.observations == ()

    # Empty ruleset does not infer exposure or missing cloud firewall.
    empty_runner = RecordingCommandRunner(
        result=RawRunnerResult(exit_code=0, stdout=json.dumps(linux["nft_ruleset_empty"]).encode())
    )
    res_empty = collect_firewall_summary(
        BoundedExecutor(empty_runner),
        _make_input(clock, target, operation_id="firewall_summary", request_id="req-fw-3", nonce="n-fw-3"),
        target,
        actor,
        clock,
    )
    assert res_empty.coverage.status == "completed"
    assert res_empty.observations[0].facts["default_inbound_policy"] is None
    assert "no_parsed_nft_rules_do_not_infer_exposure" in res_empty.observations[0].limitations


def test_collector_denials_and_malformed_outputs_fail_closed() -> None:
    clock, targets, _ = _load_fixtures()
    target = targets["target-a"]
    actor = ActorContext(actor_id="owner-a")
    runner = RecordingCommandRunner(result=RawRunnerResult(exit_code=0, stdout=b"not-json"))

    # Wrong collector for operation ID records zero runner calls.
    res_mismatch = collect_firewall_summary(
        BoundedExecutor(runner),
        _make_input(clock, target, operation_id="os_info"),
        target,
        actor,
        clock,
    )
    assert res_mismatch.coverage.status == "skipped"
    assert runner.calls == []

    # Foreign owner records zero runner calls.
    res_owner = collect_listening_ports(
        BoundedExecutor(runner),
        _make_input(clock, targets["target-b"], operation_id="listening_ports", actor_id="owner-a"),
        targets["target-b"],
        actor,
        clock,
    )
    assert res_owner.coverage.status == "skipped"
    assert runner.calls == []

    # Malformed nft JSON returns incomplete coverage with zero observations.
    res_bad_json = collect_firewall_summary(
        BoundedExecutor(runner),
        _make_input(clock, target, operation_id="firewall_summary", request_id="req-bad", nonce="n-bad"),
        target,
        actor,
        clock,
    )
    assert res_bad_json.coverage.status == "incomplete"
    assert res_bad_json.observations == ()
    assert res_bad_json.coverage.reason is not None
