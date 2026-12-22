import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.api import auth
from app.security import sessions


@pytest.fixture
def pending(monkeypatch):
    monkeypatch.setattr(sessions, "SESSIONS", {})
    monkeypatch.setattr(sessions, "_REDIS", None)
    sid, s = sessions.new_session()
    s.oauth_state, s.verifier = "state", "verifier"
    monkeypatch.setattr(auth.GitHub, "me", AsyncMock(return_value={"login": "fixture", "id": 1}))
    return SimpleNamespace(cookies={sessions.COOKIE: sid})


async def test_racing_callbacks_rotate_session(pending, monkeypatch):
    exchange = AsyncMock(return_value=httpx.Response(200, json={"access_token": "fixture"}))
    monkeypatch.setattr(auth, "provider_request", exchange)
    results = await asyncio.gather(*(auth.callback(pending, "code", "state") for _ in range(5)),
                                   return_exceptions=True)
    assert exchange.await_count == 1
    assert sum(isinstance(r, HTTPException) and r.status_code == 400 for r in results) == 4
    assert not await sessions.load_session(pending.cookies[sessions.COOKIE])
    assert sum(s.user_id == "1" for s in sessions.SESSIONS.values()) == 1


async def test_failed_exchange_consumes_state(pending, monkeypatch):
    exchange = AsyncMock(side_effect=httpx.ConnectError("fixture"))
    monkeypatch.setattr(auth, "provider_request", exchange)
    for status in [502, 400]:
        with pytest.raises(HTTPException) as caught:
            await auth.callback(pending, "code", "state")
        assert caught.value.status_code == status
    assert exchange.await_count == 1


async def test_denial_consumes_state(pending, monkeypatch):
    exchange = AsyncMock(return_value=httpx.Response(400))
    monkeypatch.setattr(auth, "provider_request", exchange)
    await auth.callback(pending, state="state", error="access_denied")
    with pytest.raises(HTTPException):
        await auth.callback(pending, "code", "state")
    exchange.assert_not_awaited()


async def test_revocation_during_exchange(pending, monkeypatch):
    async def revoke(*args, **kw):
        await sessions.delete_session(pending.cookies[sessions.COOKIE])
        return httpx.Response(200, json={"access_token": "fixture"})
    monkeypatch.setattr(auth, "provider_request", revoke)
    with pytest.raises(HTTPException):
        await auth.callback(pending, "code", "state")
    assert not sessions.SESSIONS
