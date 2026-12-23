import os
from pathlib import Path

_env = Path(__file__).resolve().parents[1] / ".env"  # auto-load orchestr/.env (real env vars win)
if _env.exists():
    for _l in _env.read_text().splitlines():
        _l = _l.strip()
        if _l and not _l.startswith("#") and "=" in _l:
            _k, _v = _l.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"'))

def _b(name, default):
    return os.getenv(name, str(default)).lower() in ("1", "true", "yes")

CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")
LLM_API_URL = os.getenv("LLM_API_URL", "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent")
SEMGREP_CONFIG = os.getenv("SEMGREP_CONFIG", "auto")
ALLOW_DOCKER_TESTS = _b("ALLOW_DOCKER_TESTS", True)
STEP_TIMEOUT = int(os.getenv("STEP_TIMEOUT_SECONDS", "300"))
MAX_OUTPUT_CHARS = 8000
MAX_FINDINGS_PER_RUN = int(os.getenv("MAX_FINDINGS_PER_RUN", "50"))
# V1 release holds require a reviewed code change. Legacy environment keys are inert.
ALLOW_DOCKER_DEPENDENCY_INSTALL = False
# Local opt-in: signed-in GitHub users can scan real repositories. Guests stay on the fixture.
REMOTE_RUNS_RELEASED = _b("CONDUIT_ALLOW_REMOTE_RUNS", False)
ENABLE_AGENT_PREVIEW = _b("CONDUIT_AGENT_PREVIEW", False)
AUTO_PUBLISH_RELEASED = False
SHALLOW_CLONE = _b("SHALLOW_CLONE", False)
WORKSPACE_TTL_HOURS = int(os.getenv("WORKSPACE_TTL_HOURS", "24"))
WORKSPACE_MAX_COUNT = int(os.getenv("WORKSPACE_MAX_COUNT", "25"))
RUN_RATE_LIMIT_PER_MINUTE = int(os.getenv("RUN_RATE_LIMIT_PER_MINUTE", "10"))
MAX_ACTIVE_RUNS_PER_USER = int(os.getenv("MAX_ACTIVE_RUNS_PER_USER", "3"))
GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "")
GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
OAUTH_REDIRECT_URI = os.getenv("OAUTH_REDIRECT_URI", "http://localhost:8000/auth/github/callback")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")
PRODUCTION = os.getenv("ENV", "dev") == "production"
ALLOW_HOST_TESTS = False
TARGET_RECORDS = os.getenv("CONDUIT_TARGET_RECORDS", "")  # written by inspection/collect.py
# <server name>.txt files printed by inspection/server_check.sh. Only this GitHub user id can see them.
SERVER_CHECKS = Path(__file__).resolve().parents[2] / "server-checks"
UI_DIR = Path(__file__).resolve().parents[2] / "ui"  # built UI, present only in the sandbox image
OWNER_ID = os.getenv("CONDUIT_OWNER_ID", "").strip()
SESSION_TTL = int(os.getenv("SESSION_TTL_SECONDS", "28800"))
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "6"))
GITHUB_CONFIGURED = bool(GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET)
DATABASE_URL = os.getenv("DATABASE_URL", "")
REDIS_URL = os.getenv("REDIS_URL", "")
TOKEN_ENCRYPTION_KEY = os.getenv("TOKEN_ENCRYPTION_KEY", "")
WORKER_CONCURRENCY = 1  # one run, and so one agent, at a time
USE_QUEUE = bool(DATABASE_URL and REDIS_URL)
RUNS_DIR = os.getenv("RUNS_DIR", "")  # without Postgres: save signed-in users' runs in this folder
WORKSPACE_DIR = Path(os.getenv("WORKSPACE_DIR", str(Path(__file__).resolve().parents[2] / "workspaces")))
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
