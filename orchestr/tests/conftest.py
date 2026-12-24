import os
import sys
import tempfile

import pytest

if "app.config" not in sys.modules:
    # realpath: Windows hands out 8.3 short paths, which the checkout guard rejects
    os.environ["WORKSPACE_DIR"] = os.path.realpath(tempfile.mkdtemp(prefix="conduit-test-"))
    for _key in (
        "LLM_API_KEY",
        "GITHUB_CLIENT_ID",
        "GITHUB_CLIENT_SECRET",
        "GITHUB_TOKEN",
        "DATABASE_URL",
        "REDIS_URL",
        "TOKEN_ENCRYPTION_KEY",
        "CONDUIT_OWNER_ID",
    ):
        os.environ[_key] = ""
    os.environ["CONDUIT_ALLOW_REMOTE_RUNS"] = "0"  # a developer's .env must not lift the hold in tests


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    """Tests need not wait for people to see each server agent's turn."""
    from app.services import team
    monkeypatch.setattr(team, "SERVER_AGENT_PAUSE", 0)
