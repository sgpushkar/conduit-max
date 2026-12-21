"""Local browser-to-FastAPI test with an isolated profile and synthetic pipeline."""
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright


def check(folder):
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    os.environ.update(DATABASE_URL="", REDIS_URL="", CONDUIT_TARGET_RECORDS="",
                      WORKSPACE_DIR=str(folder / "work"), GITHUB_TOKEN="", GITHUB_CLIENT_ID="",
                      GITHUB_CLIENT_SECRET="", ENV="dev")
    original = Path.exists
    with patch.object(Path, "exists", lambda p: p != root / ".env" and original(p)):
        from app.main import app
    from app.security.sessions import COOKIE, new_session
    from tests.test_conduit import APPROVE, Fake, chk, go

    sid, session = new_session()
    session.user_id = "local"
    session.login = "fixture"
    run = asyncio.run(go(Fake(APPROVE, chk("passed"))))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
        dist = folder / "dist"
        subprocess.run(["node", "node_modules/vite/bin/vite.js", "build", "--outDir", str(dist)],
                       cwd=root.parent / "viewr", env=dict(os.environ, VITE_API_URL=origin), check=True)
        app.mount("/", StaticFiles(directory=dist, html=True))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                page = browser.new_page()
                page.set_default_timeout(10000)
                page.context.add_cookies([dict(name=COOKIE, value=sid, url=origin)])
                errors = []
                page.on("pageerror", lambda error: errors.append(error.name))

                def local(route):
                    if not route.request.url.startswith(origin + "/"):
                        return route.abort()
                    if "/branches-by-url?" in route.request.url:
                        return route.fulfill(json=["main"])
                    route.continue_()

                page.route("**/*", local)
                page.goto(origin)
                page.get_by_text("a/b", exact=True).click()
                page.get_by_text("View security reports", exact=True).click()
                drawer = page.get_by_label("Reports and exports")
                drawer.wait_for()
                for tab in drawer.get_by_role("tab").all():
                    tab.click()
                with page.expect_download() as download:
                    drawer.get_by_text("Export JSON", exact=True).click()
                result = json.loads(download.value.path().read_text(encoding="utf-8"))
                assert result["run_id"] == run.id and "local_path" not in result
                assert result["remediation"]["outcomes"][0]["status"] == "unresolved"
                assert not errors
                browser.close()
                print("Browser passed history selection, report tabs and reauthorized JSON download")
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
