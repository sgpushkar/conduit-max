import asyncio
import json
from unittest.mock import AsyncMock

from app.services import coderun


def test_installs_every_npm_project_once_and_names_unlocked_ones(tmp_path, monkeypatch):
    send = AsyncMock(return_value=(0, ""))
    monkeypatch.setattr(coderun, "_send", send)
    monkeypatch.setattr(coderun, "_last", (None, ""))

    def project(folder, deps, lock=True):
        (tmp_path / folder).mkdir(exist_ok=True)
        (tmp_path / folder / "package.json").write_text(json.dumps({"dependencies": deps}))
        if lock:
            (tmp_path / folder / "package-lock.json").write_text("{}")
    project(".", {})
    project("server", {"jest": "1"})
    install = lambda: asyncio.run(coderun.install(tmp_path, "npm test", 5))
    assert install() == "" and install() == ""
    assert send.await_count == 1  # the second attempt reuses the packages
    layer, job, files = send.await_args.args[:3]
    assert (layer, job) == ("deps", "npm")
    assert [name for name, _ in files] == ["server/package.json", "server/package-lock.json"]

    project("client", {"vite": "1"}, lock=False)
    assert "client" in install()

    project("server", {"jest": "2"})
    send.return_value = (1, "boom")
    assert "boom" in install() and "boom" in install()
    assert send.await_count == 3  # a failed install is tried again
