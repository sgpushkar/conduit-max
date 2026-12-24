import json
from contextlib import aclosing
from unittest.mock import AsyncMock

import httpx
import pytest

from app import config
from app.models.schemas import Run
from app.services import llm
from app.services.events import RunEventBus

KEY = "fixture-canary-987654"
SECRET = "fictional-sensitive-value"


@pytest.fixture(autouse=True)
def configure_model(monkeypatch):
    monkeypatch.setattr(config, "LLM_API_KEY", KEY)
    monkeypatch.setattr(config, "LLM_MODEL", "gemini-fixture")
    monkeypatch.setattr(config, "LLM_API_URL", "https://generativelanguage.googleapis.com/v1beta/models/fixture")


@pytest.mark.parametrize("model,url,header", [
    ("gemini-fixture", "https://generativelanguage.googleapis.com/v1beta/models/fixture", "x-goog-api-key"),
    ("claude-fixture", "https://api.anthropic.com/v1/messages", "x-api-key"),
    ("example", "https://model.invalid/chat/completions", "Authorization"),
])
async def test_model_canaries(model, url, header, monkeypatch, caplog):
    monkeypatch.setattr(config, "LLM_MODEL", model)
    monkeypatch.setattr(config, "LLM_API_URL", url)
    caplog.set_level("DEBUG")
    requests = []

    async def send(client, request, **kw):
        requests.append(request)
        return httpx.Response(200, request=request, json={
            "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
            "content": [{"text": "ok"}], "choices": [{"message": {"content": "ok"}}]})
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    assert await llm.complete("policy\n" + KEY, "permitted\npassword = " + SECRET) == "ok"
    req, = requests
    assert KEY not in str(req.url) and KEY in req.headers[header]
    assert b"permitted" in req.content
    for canary in (KEY, SECRET):
        assert canary not in req.content.decode() and canary not in caplog.text


async def test_claude_retries_when_busy_and_can_fall_back(monkeypatch):
    monkeypatch.setattr(config, "LLM_MODEL", "claude-opus-5-6")
    monkeypatch.setattr(config, "LLM_API_URL", "https://api.anthropic.com/v1/messages")
    monkeypatch.setattr(llm.asyncio, "sleep", AsyncMock())
    requests = []

    async def send(client, request, **kw):
        requests.append(request)
        return httpx.Response(529 if len(requests) == 1 else 200, request=request, json={
            "model": "claude-opus-4-8", "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "ok"}]})
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    assert await llm.complete("system", "prompt") == "ok" and len(requests) == 2
    assert json.loads(requests[1].content)["fallbacks"] == "default" and llm.last_model == "claude-opus-4-8"


@pytest.mark.parametrize("status,body,reason", [
    (401, SECRET, "rejected the API key"), (400, "Your credit balance is too low " + SECRET, "no credits")])
async def test_account_problems_are_named(monkeypatch, status, body, reason):
    monkeypatch.setattr(config, "LLM_MODEL", "claude-opus-5-6")
    monkeypatch.setattr(config, "LLM_API_URL", "https://api.anthropic.com/v1/messages")

    async def send(client, request, **kw):
        return httpx.Response(status, request=request, text=body)
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(llm.LLMUnavailable, match=reason) as exc:
        await llm.complete("system", "prompt")
    assert SECRET not in str(exc.value)


async def test_failure_does_not_echo_response(monkeypatch):
    async def send(client, request, **kw):
        return httpx.Response(200, request=request, json={"error": SECRET})
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(llm.LLMUnavailable) as exc:
        await llm.complete("system", "prompt")
    assert SECRET not in str(exc.value) and exc.value.__context__ is None


async def test_sse_redacts_both_paths_without_mutating_record():
    run = Run(repo_url="local://fixture", error="password=" + SECRET, policy={"nested": [KEY]})
    bus = RunEventBus()
    async with aclosing(bus.subscribe(run.id, run)) as events:
        first = await anext(events)
        bus.publish(run)
        for payload in (first, await anext(events)):
            assert SECRET not in payload and KEY not in payload
            assert json.loads(payload)["id"] == run.id
    assert SECRET in run.error


@pytest.mark.parametrize("url", ["http://model.invalid", "https://model.invalid/?key=abc",
                                "https://name:pw@model.invalid"])
async def test_reject_endpoint_before_transport(monkeypatch, url):
    monkeypatch.setattr(config, "LLM_API_URL", url)
    attempts = []

    async def send(*args, **kwargs):
        attempts.append(True)
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(llm.LLMUnavailable):
        await llm.complete("system", "prompt")
    assert attempts == []


def test_sensitive_source_is_withheld(tmp_path):
    from app.agents.reviewer import _changed_file_excerpts
    from app.security.disclosure import filtered
    (tmp_path / ".env.local").write_text(SECRET)
    with pytest.raises(llm.LLMUnavailable):
        _changed_file_excerpts(tmp_path, "+++ b/.env.local")
    assert SECRET not in filtered("-----BEGIN PRIVATE KEY-----\n" + SECRET)
