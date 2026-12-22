"""Opt-in check for the preinstalled node:20-slim image. Run from orchestr/."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import AsyncMock, patch


async def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder).resolve() / "repo"  # a Windows 8.3 TEMP path reads as redirected
        work.mkdir()
        os.environ.update(WORKSPACE_DIR=folder, DATABASE_URL="", REDIS_URL="",
                          ALLOW_DOCKER_TESTS="true", LLM_API_KEY="fixture-secret")
        exists = Path.exists
        with patch.object(Path, "exists", lambda p: p != root / ".env" and exists(p)):
            from app.agents import tester, scanner
            from app.models.schemas import ScanResult
            from app.services.proc import run_cmd

        (work / "package.json").write_text(json.dumps({"scripts": {"test": "node check.js"}}))
        (work / "check.js").write_text("""const fs = require('fs'), assert = require('assert');
assert(process.getuid() !== 0);
assert(!process.env.LLM_API_KEY);
assert.deepStrictEqual(Object.keys(require('os').networkInterfaces()), ['lo']);
for (const path of ['.git','untracked','/var/run/docker.sock']) assert(!fs.existsSync(path));
assert.throws(() => fs.writeFileSync('/source/check.js', 'changed'));
fs.writeFileSync('scratch', 'test');
fs.writeFileSync('input.txt', 'changed');
console.log('inert fixture passed');
""")
        candidate = work / "input.txt"
        candidate.write_bytes(b"before\n")
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=test",
                     "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture"]):
            assert (await run_cmd(["git", *args], cwd=work))[0] == 0
        candidate.write_bytes(b"after\n")
        (work / "untracked").write_text("private")
        code, diff = await run_cmd(["git", "diff"], cwd=work)
        assert code == 0
        with patch.object(scanner, "scan", AsyncMock(return_value=ScanResult(status="ok"))):
            report = await tester.run_tests(work, diff)
        last = report.checks[-1]
        assert last.status == "passed" and "inert fixture passed" in last.output, (last.name, last.status, last.exit_code, last.output[:400])
        assert not (work / "scratch").exists() and candidate.read_bytes() == b"after\n"
        print("PASS: non-root Node suite, loopback only, read-only snapshot, isolated writes, unchanged candidate")


if __name__ == "__main__":
    asyncio.run(main())
