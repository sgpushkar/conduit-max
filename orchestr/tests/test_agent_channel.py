import httpx
import pytest

from app import config
from app.main import app
from app.api.agent import Channel
from inspection.client import OutboundAgentClient
from inspection.enrollment import compute_install_proof
from tests.test_team import client, recording


async def test_owner_enrollment_and_machine_lifecycle(monkeypatch, recording):
    monkeypatch.setattr(app.state, "fixture_channel", Channel())
    monkeypatch.setattr(config, "ENABLE_AGENT_PREVIEW", False)
    owner, stranger = client("123"), client("456")
    owner.base_url = stranger.base_url = httpx.URL("https://testserver/")
    path = "/api/agent/targets/sample"
    body = {"installation_id": "fixture-one"}
    assert owner.post(path + "/register", json=body).status_code == 404
    monkeypatch.setattr(config, "ENABLE_AGENT_PREVIEW", True)
    assert stranger.post(path + "/register", json=body).status_code == 404
    registration = owner.post(path + "/register", json=body)
    assert registration.status_code == 200
    issued = registration.json()
    assert owner.post(path + "/confirm", json=body).is_success
    proof = compute_install_proof(target_id="sample", installation_id="fixture-one",
                                  challenge_nonce=issued["challenge_nonce"])
    request = {**body, "target_id": "sample", "install_proof": proof}
    headers = {"Authorization": "Bearer " + issued["enrollment_token"]}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://fixture.invalid") as local:
        enrolled = await local.post("/api/agent/enroll", headers=headers, json=request)
        assert enrolled.is_success
        assert (await local.post("/api/agent/enroll", headers=headers, json=request)).status_code == 403
        token = enrolled.json()["machine_credential"]
        machine = OutboundAgentClient(origin="https://fixture.invalid", target_id="sample",
                                      machine_credential=token, transport=transport)
        assert (await machine.send_heartbeat(policy_revision=1)).ok
        assert not (await machine.poll_once(policy_revision=2)).ok
        assert (await machine.poll_once(policy_revision=1)).payload == {"operation": None}
        assert token not in owner.get(path).text
        assert stranger.post(path + "/revoke").status_code == 404
        replacement = owner.post(path + "/rotate").json()["machine_credential"]
        assert not (await machine.send_heartbeat(policy_revision=1)).ok
        machine.rotate_credential(replacement)
        assert (await machine.send_heartbeat(policy_revision=1)).ok
        original = recording.read_bytes()
        recording.write_bytes(b"[]")
        assert not (await machine.poll_once(policy_revision=1)).ok
        recording.write_bytes(original)
        assert owner.post(path + "/revoke").is_success
        assert not (await machine.poll_once(policy_revision=1)).ok


@pytest.mark.parametrize("setting", ["PRODUCTION", "USE_QUEUE"])
def test_preview_denied_outside_single_process(setting, monkeypatch):
    monkeypatch.setattr(config, "ENABLE_AGENT_PREVIEW", True)
    monkeypatch.setattr(config, setting, True)
    assert client("123").get("/api/agent/targets/sample").status_code == 404


def test_revoked_target_can_reregister(monkeypatch, recording):
    monkeypatch.setattr(app.state, "fixture_channel", Channel(), raising=False)
    monkeypatch.setattr(config, "ENABLE_AGENT_PREVIEW", True)
    owner = client("123")
    owner.base_url = httpx.URL("https://testserver/")
    path = "/api/agent/targets/sample"
    assert owner.post(path + "/register", json={"installation_id": "fixture-one"}).status_code == 200
    assert owner.post(path + "/register", json={"installation_id": "fixture-two"}).status_code == 409
    assert owner.post(path + "/revoke").status_code == 200
    assert owner.post(path + "/register", json={"installation_id": "fixture-two"}).status_code == 200
