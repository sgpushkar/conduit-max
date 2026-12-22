import os
import sys
import tempfile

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
    ):
        os.environ[_key] = ""
