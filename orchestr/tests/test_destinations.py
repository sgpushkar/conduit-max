"""Block synthetic DNS answers without contacting any provider."""
import socket
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.services import proc
from app.services.github import GitHub, GitHubError

PUBLIC = "93.184.216.34"
REPO = "https://github.com/example/fixture"


def answers(*addresses):
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM,
             6, "", (ip, 443)) for ip in addresses]


@pytest.mark.parametrize("ip", ["127.0.0.1", "192.168.1.1", "169.254.1.1", "0.0.0.0",
                                "::1", "fe80::1", "::ffff:127.0.0.1", "100.64.0.1", "224.0.0.1"])
async def test_denied_answer_blocks_entire_lookup(monkeypatch, ip):
    dns = Mock(return_value=answers(PUBLIC, ip))
    monkeypatch.setattr(socket, "getaddrinfo", dns)
    request = AsyncMock(return_value=httpx.Response(200, json=[]))
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    with pytest.raises(GitHubError):
        await GitHub("fixture").branches("example", "fixture")
    request.assert_not_awaited()


async def test_pinned_transport_and_no_redirect(monkeypatch):
    dns = Mock(side_effect=[answers(PUBLIC), answers("127.0.0.1")])
    monkeypatch.setattr(socket, "getaddrinfo", dns)
    request = AsyncMock(return_value=httpx.Response(302, headers={"location":"https://localhost/"}))
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    with pytest.raises(GitHubError):
        await GitHub("fixture").branches("example", "fixture")
    assert dns.call_count == request.await_count == 1
    args, kwargs = request.await_args
    assert httpx.URL(args[1]).host == PUBLIC
    assert kwargs["headers"]["Host"] == kwargs["extensions"]["sni_hostname"] == "api.github.com"
    with pytest.raises(GitHubError):
        await GitHub("fixture").branches("example", "fixture")
    assert request.await_count == 1


def test_git_refuses_invalid_destinations(monkeypatch, tmp_path):
    dns = Mock(return_value=answers("127.0.0.1"))
    monkeypatch.setattr(socket, "getaddrinfo", dns)
    transport = Mock(return_value=proc.subprocess.CompletedProcess([], 0, b""))
    monkeypatch.setattr(proc.subprocess, "run", transport)
    for url in ("https://localhost/a/b", "file:///fixture", "https://github.com/user/x?query"):
        assert proc._sync_run(["git","clone","--",url,"repo"], tmp_path, 1, None)[0] != 0
    dns.assert_not_called()
    assert proc._sync_run(["git","push","--",REPO,"HEAD:refs/heads/conduit/test"], tmp_path, 1, None)[0] != 0
    transport.assert_not_called()


def test_git_requires_pinning_support(monkeypatch, tmp_path):
    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=answers(PUBLIC)))
    probe = Mock(return_value=proc.subprocess.CompletedProcess([], 0, b""))
    monkeypatch.setattr(proc.subprocess, "run", probe)
    assert proc._sync_run(["git", "clone", "--", REPO, "repo"], tmp_path, 1, None)[0] != 0
    assert probe.call_count == 1 and "help" in probe.call_args.args[0]
