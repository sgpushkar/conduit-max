"""Real Node and Python test runs through the sandbox. Run from the project root while it is up:
docker exec -i -u agent -w /agent/orchestr -e CONDUIT_SANDBOX=1 -e TMPDIR=/run/agent conduit-sandbox /opt/agent/bin/python - < orchestr/scripts/check_code_jobs.py
"""
import asyncio
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, "/agent/orchestr")
os.environ["WORKSPACE_DIR"] = "/agent/data/workspaces"
from app.agents import scanner, tester  # noqa: E402
from app.services import coderun  # noqa: E402
from app.models.schemas import ScanResult  # noqa: E402

LOCK = """{"name":"t","version":"1.0.0","lockfileVersion":3,"requires":true,"packages":{
"":{"name":"t","version":"1.0.0","dependencies":{"ms":"2.1.3"}},
"node_modules/ms":{"version":"2.1.3","resolved":"https://registry.npmjs.org/ms/-/ms-2.1.3.tgz",
"integrity":"sha512-6FlzubTLZG3J2a/NVCAleEhjzq5oxgHyaCU9yYXvcLsvoVaHJq/s5xXI6/XXP6tz7R9xAOtHnSO/tXtF3WRTlA=="}}}"""
NODE = {"package.json": '{"name":"t","version":"1.0.0","scripts":{"test":"node t.js"},"dependencies":{"ms":"2.1.3"}}',
        "package-lock.json": LOCK, "app.js": "module.exports = 1;\n",
        "t.js": "require('assert')(require('ms')('1s') === 1000); require('./app.js');\n"
                "require('fs').mkdirSync('node_modules/.vite');\n"}
# Like many real repositories: the root only forwards to a project in a subfolder.
NESTED = {"package.json": '{"name":"r","version":"1.0.0","scripts":{"test":"npm test --prefix server"}}',
          **{f"server/{name}": text for name, text in NODE.items()}}
PY = {"requirements.txt": "itsdangerous==2.2.0\n", "app.py": "x = 1\n",
      "test_app.py": "import itsdangerous, app\ndef test_ok():\n    assert app.x\ndef test_old():\n    assert False\n"}


async def case(name, files, target, after, want):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "repo"
        work.mkdir()
        for path, text in files.items():
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            (work / path).write_text(text)
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "b"]):
            subprocess.run(["git", *args], cwd=work, check=True)
        (work / target).write_text(after)
        diff = subprocess.run(["git", "diff"], cwd=work, capture_output=True, text=True).stdout
        start = time.time()
        check = (await tester.run_tests(work, diff)).checks[-1]
        ok = check.status == want
        print("ok   " if ok else "FAIL ", name, f"-> {check.status} ({time.time() - start:.1f}s)", "" if ok else check.output[-800:])
        return ok


def every_size():
    """Tar pads to 20 blocks, so 20 sizes cover every place where an upload can end."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "x"
        lost = []
        for blocks in range(20):
            path.write_bytes(b"x" * 512 * blocks)
            try:
                coderun._job("deps", "none", [("x", path)], [], 25)
            except OSError as error:
                lost.append(f"{blocks}: {error}")
    print("FAIL " if lost else "ok   ", "uploads of every size get a reply", *lost)
    return not lost


async def main():
    scanner.scan = AsyncMock(return_value=ScanResult(status="ok"))
    tester.config.STEP_TIMEOUT = 25
    results = [
        every_size(),
        await case("Node with a dependency", NODE, "app.js", "module.exports = 2;\n", "passed"),
        await case("Node project in a subfolder", NESTED, "server/app.js", "module.exports = 2;\n", "passed"),
        await case("Node fix that breaks a test", NESTED, "server/app.js", "throw 1;\n", "failed"),
        await case("Python with a dependency, one test already failing", PY, "app.py", "x = 2\n", "passed"),
        await case("Python fix that breaks a test", PY, "app.py", "x = 0\n", "failed"),
        await case("packages do not leak between repositories",
                   {"app.py": "x = 1\n", "test_app.py": "import itsdangerous\n"}, "app.py", "x = 2\n", "failed"),
        await case("a test that never ends is stopped",
                   {"app.py": "x = 1\n", "test_app.py": "import os, time\nif os.fork() == 0: time.sleep(999)\ntime.sleep(999)\n"},
                   "app.py", "x = 2\n", "failed"),
        await case("a test that eats memory only kills itself",
                   {"app.py": "x = 1\n", "test_app.py": "def test_m():\n    a = [bytearray(50_000_000) for _ in range(200)]\n"},
                   "app.py", "x = 2\n", "failed"),
        await case("the next job still works", {"app.py": "x = 1\n", "test_app.py": "def test_ok(): pass\n"},
                   "app.py", "x = 2\n", "passed"),
    ]
    sys.exit(not all(results))


asyncio.run(main())
