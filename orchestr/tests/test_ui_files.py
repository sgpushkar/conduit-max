from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main


def test_browsers_check_for_a_newer_ui(tmp_path):
    (tmp_path / "index.html").write_text("old")
    ui = FastAPI()
    ui.mount("/", main.UiFiles(directory=tmp_path, html=True))
    client = TestClient(ui)
    first = client.get("/")
    assert first.headers["cache-control"] == "no-cache"
    same = client.get("/", headers={"If-None-Match": first.headers["etag"]})
    assert same.status_code == 304 and same.headers["cache-control"] == "no-cache"
    (tmp_path / "index.html").write_text("newer page")
    assert client.get("/", headers={"If-None-Match": first.headers["etag"]}).text == "newer page"
