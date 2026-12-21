import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from coordination.contracts import Candidate
from coordination.demo import FIXTURES
from coordination.evidence import MASK, Scope, mask_excerpt, open_patch, seal_patch
from coordination.projections import Quarantined, Snapshot, project, project_candidate, read_history


SCOPE = Scope(owner_id="owner-a", run_id="run-a")
NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=10)
CANARY = "synthetic-private-marker-903"
PATCH = b"--- a/file\r\n+++ b/file\r\n\xff" + CANARY.encode()


@pytest.fixture
def validate_run(monkeypatch):
    # schemas imports only validation helpers, so no application startup or .env.
    monkeypatch.syspath_prepend(str(FIXTURES.parents[1] / "orchestr"))
    from app.models.schemas import Run
    return Run.model_validate


@pytest.fixture
def legacy():
    return {
        "id": "run-a", "user_id": "owner-a", "state": "scanning", "verified": True,
        "repo_url": "https://github.com/example/test", "base_sha": "old",
        "local_path": "C:/private/" + CANARY,
        "error": CANARY, "policy": {CANARY: {"headers": {"Authorization": CANARY}}},
        "patch": {"status": "ok", "diff": CANARY, "explanation": CANARY,
                  "changes": [{"file": CANARY, "before": CANARY, "after": CANARY}]},
        "patch_history": [{"attempt": 1, "diff": CANARY}],
        "history": [{"state": "scanning", "at": NOW.isoformat(), "note": CANARY}],
        "tests": {"checks": [{"name": CANARY, "status": "unavailable", "output": CANARY},
                             {"name": "duplicate", "status": "skipped"}]},
        "scan": {"status": "ok", "findings": [
            {"id": CANARY, "file": CANARY, "line": 19, "severity": "high",
             "rule": CANARY, "message": CANARY, "evidence": CANARY}
        ]},
    }


def candidate_data():
    data = json.loads((FIXTURES / "C3.json").read_bytes())
    data["review"]["issues"] = [CANARY]
    data["checks"][0]["evidence_refs"][0].update(
        id=CANARY, ref_id=CANARY, excerpt_redacted=CANARY, limitations=[CANARY]
    )
    return data


def candidate_snapshot():
    return project_candidate(SCOPE, Candidate.model_validate_json(json.dumps(candidate_data())), 2)


@pytest.mark.parametrize("template", [
    "Authorization: Bearer {}", "Set-Cookie: sid={}", "COOKIE: {}",
    "postgresql+asyncpg://user:{}@localhost/db", "redis://:{}@localhost/0",
    "ghp_{}", "github_pat_{}", "sk-{}", "AKIA{}", "AIza{}", "xoxb-{}",
    '  "api_key": "{}"', "password = '{}'", "AWS_SECRET_ACCESS_KEY={}",
    "ssl_certificate_key /etc/{}", "Basic {}", "auth_basic_user_file /etc/{}",
])
def test_mask_lines(template):
    assert mask_excerpt("first\n" + template.format(CANARY) + "\nlast") == f"first\n{MASK}\nlast"


def test_private_key_and_unterminated_block():
    text = f"-----BEGIN RSA PRIVATE KEY-----\n{CANARY}\n-----END RSA PRIVATE KEY-----\nvisible"
    assert mask_excerpt(text).splitlines() == [MASK, MASK, MASK, "visible"]
    assert CANARY not in mask_excerpt(f"-----BEGIN PRIVATE KEY-----\n{CANARY}")
    assert mask_excerpt("x" * 65537) == MASK


def test_legacy_read_is_loss_limited_and_not_authority(legacy, validate_run):
    old, = read_history([(SCOPE, legacy)], validate_run)
    assert old.origin == "legacy" and old.state == "scanning_app"
    assert old.checks[0].status == "not_performed"
    assert old.checks[0].reason == "legacy_unavailable"
    assert old.checks[1].status == "skipped"
    assert old.findings[0].line == 19 and old.evidence[0].captured_at is None
    assert old.findings[0].evidence_ids == (old.evidence[0].id,)
    assert old.artifact is None and "verified" not in old.model_dump()
    assert legacy["verified"] is True and legacy["patch"]["diff"] == CANARY


@pytest.mark.parametrize("sink", ["storage", "sse", "log", "prompt"])
def test_mock_boundaries_receive_no_raw_data(sink, legacy, validate_run):
    old, = read_history([(SCOPE, legacy)], validate_run)
    transport = Mock()
    for item in (old, candidate_snapshot()):
        transport(json.dumps(project(item, sink)))
        assert CANARY not in item.model_dump_json()
    assert transport.call_count == 2
    assert CANARY not in repr(transport.call_args_list)
    assert "local_path" not in repr(transport.call_args_list)


@pytest.mark.parametrize("patch", [
    {"schema_version": "2.0.0"}, {"schema_version": None}, {"state": "unknown"},
    {"user_id": "foreign"}, {"id": "other"}, {"tests": {"checks": [{"status": CANARY}]}},
])
def test_bad_row_cannot_poison_history(legacy, validate_run, patch):
    current = candidate_snapshot()
    first, bad, last = read_history([
        (SCOPE, legacy), (SCOPE, {**legacy, **patch}), (SCOPE, project(current, "storage"))
    ], validate_run)
    assert first.origin == "legacy" and last == current
    assert isinstance(bad, Quarantined)
    assert CANARY not in bad.model_dump_json()


def test_read_scope_links_and_strict_versioned_fields(validate_run):
    saved = project(candidate_snapshot(), "storage")
    invalid = [{**saved, "scope_id": "0" * 64}, {**saved, "evidence": []},
               {**saved, "evidence": saved["evidence"] * 2}, {**saved, "raw": CANARY}]
    assert all(isinstance(item, Quarantined)
               for item in read_history([(SCOPE, row) for row in invalid], validate_run))


def test_stable_immutable_ids_and_foreign_scope():
    first = candidate_snapshot()
    assert first == candidate_snapshot()
    assert SCOPE.opaque_id("evidence", "a") != Scope(owner_id="other", run_id="run-a").opaque_id("evidence", "a")
    with pytest.raises(ValidationError):
        first.evidence[0].id = "0" * 64
    with pytest.raises(ValueError, match="foreign"):
        project_candidate(Scope(owner_id="owner-a", run_id="other"),
                          Candidate.model_validate_json(json.dumps(candidate_data())), 1)


def test_conflicting_reference_rejected():
    data = candidate_data()
    refs = data["checks"][0]["evidence_refs"]
    refs.append({**refs[0], "ref_id": "unrelated"})
    with pytest.raises(ValueError, match="conflicting"):
        project_candidate(SCOPE, Candidate.model_validate_json(json.dumps(data)), 1)


@pytest.fixture
def cipher():
    service = Fernet(Fernet.generate_key())
    return (lambda text: service.encrypt(text.encode()).decode(),
            lambda token: service.decrypt(token.encode()).decode())


def test_patch_round_trip_exact_and_separate(cipher):
    encrypt, decrypt = cipher
    sealed = seal_patch(SCOPE, PATCH, END, encrypt)
    candidate = Candidate.model_validate_json(json.dumps(candidate_data()))
    view = project_candidate(SCOPE, candidate, 3, sealed.ref)
    stored = project(view, "storage")
    assert Snapshot.model_validate_json(json.dumps(stored)) == view
    assert open_patch(SCOPE, sealed, view.artifact, NOW, decrypt) == PATCH
    assert sealed.ciphertext not in sealed.model_dump_json() + repr(sealed)
    for sink in ("sse", "prompt", "log", "storage"):
        payload = json.dumps(project(view, sink))
        assert CANARY not in payload and sealed.ciphertext not in payload
        if sink != "storage":
            assert sealed.ref.id not in payload


@pytest.mark.parametrize("case", ["expiry", "scope", "substitution", "tamper", "extension"])
def test_fail_closed_artifact_lookup(case, cipher):
    encrypt, decrypt = cipher
    sealed = seal_patch(SCOPE, PATCH, END, encrypt)
    scope, expected, now = SCOPE, sealed.ref, NOW
    if case == "expiry":
        now = END
    elif case == "scope":
        scope = Scope(owner_id="other", run_id="run-a")
    elif case == "substitution":
        sealed = seal_patch(SCOPE, b"modified", END, encrypt)
    elif case == "tamper":
        sealed = sealed.model_copy(update={"ciphertext": CANARY})
    else:
        now = END
        expected = expected.model_copy(update={"expires_at": END + timedelta(days=1)})
        sealed = sealed.model_copy(update={"ref": expected})
    with pytest.raises(PermissionError, match="^artifact unavailable$"):
        open_patch(scope, sealed, expected, now, decrypt)
