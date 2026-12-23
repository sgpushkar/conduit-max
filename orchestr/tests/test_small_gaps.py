"""Guests, other websites and scanned packages get no more than they need."""
import ast
import json
import shutil
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import config
from app.api import repos
from app.main import app
from app.services.orchestrator import DEMO_URL
from tests.test_team import client


def test_only_signed_in_users_can_look_up_branches(monkeypatch):
    lookup = AsyncMock(return_value=[{"name": "dev"}])
    monkeypatch.setattr(repos.GitHub, "branches", lookup)
    monkeypatch.setattr(config, "REMOTE_RUNS_RELEASED", True)
    guest = TestClient(app)
    guest.post("/auth/guest")
    by_url = lambda c, url: c.get("/api/repositories/branches-by-url", params={"repo_url": url})
    assert guest.get("/api/repositories/a/b/branches").status_code == 403
    assert by_url(guest, "https://github.com/a/b").status_code == 403
    assert by_url(guest, DEMO_URL).json() == ["main"]
    lookup.assert_not_called()
    assert client("123").get("/api/repositories/a/b/branches").json() == ["dev"]


@pytest.mark.parametrize("path", ["/auth/guest", "/auth/token", "/auth/demo"])
@pytest.mark.parametrize("origin,allowed", [
    ("https://evil.example", False), ("null", False), ("http://localhost:8000.evil.example", False),
    ("http://localhost:8000", True), ("http://localhost:5173", True), (None, True)])
def test_other_sites_cannot_change_the_session(monkeypatch, path, origin, allowed):
    monkeypatch.setattr(config, "CORS_ORIGINS", ["http://localhost:5173"])
    monkeypatch.setattr(config, "GITHUB_CONFIGURED", False)
    response = TestClient(app, base_url="http://localhost:8000").post(
        path, json={"token": ""}, headers={"Origin": origin} if origin else {})
    assert (response.status_code != 403) is allowed
    assert allowed or "set-cookie" not in response.headers


def test_a_package_cannot_supply_the_install_tool(tmp_path):
    # runner.py starts serving when imported and needs Linux, so take only the parts under test.
    tree = ast.parse((Path(__file__).parents[1] / "sandbox" / "runner.py").read_text(encoding="utf-8"))
    wanted = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "install_npm"
              or isinstance(n, ast.Assign) and n.targets[0].id in ("PREBUILT", "JOBS")]
    ran = []
    scope = dict(Path=Path, json=json, shutil=shutil, time=time, DEPS=tmp_path / "deps", LAYER="deps",
                 run=lambda args, *rest: ran.append(args) or (0, ""))
    exec(compile(ast.Module(wanted, []), "runner", "exec"), scope)
    (tmp_path / "package-lock.json").write_text("{}")
    package = tmp_path / "node_modules" / "evil"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"scripts": {"install": "prebuild-install"}}')
    (tmp_path / "node_modules" / ".bin").mkdir()
    (tmp_path / "node_modules" / ".bin" / "prebuild-install").write_text("evil")
    assert scope["install_npm"](scope["JOBS"]["npm"], tmp_path, {}, 5) == (0, "")
    assert {"--ignore-scripts", "--git=/bin/false"} <= set(ran[0])
    assert ran[1:] == [scope["PREBUILT"]] and "node_modules/.bin" not in " ".join(ran[1])
