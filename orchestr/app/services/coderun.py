"""Send work from the agent layer to the code layer. See sandbox/runner.py for the other end."""
import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import re
import socket
import tarfile
import time

SOCKETS = Path("/run")
ENABLED = os.getenv("CONDUIT_SANDBOX") == "1"
_REQUIREMENT = re.compile(r"[A-Za-z0-9][\w.-]*(\[[\w,. -]+\])?\s*([=<>!~][^@/:]*)?(;[^@/]*)?(--hash=\S+\s*)*\\?")


def _job(layer, job, files, check, timeout):
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as tar:
        for name, path in files:
            tar.add(path, arcname=name, recursive=False)
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(timeout + 60)
        for attempt in range(50):  # a new runner starts after each job
            try:
                client.connect(str(SOCKETS / layer / "job.sock"))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if attempt == 49:
                    raise
                time.sleep(0.2)
        header = {"job": job, "check": check, "timeout": timeout}
        client.sendall(json.dumps(header).encode() + b"\n" + archive.getvalue())
        client.shutdown(socket.SHUT_WR)
        reply = b""
        while chunk := client.recv(65536):
            reply += chunk
            if len(reply) > 2_000_000:
                raise ValueError("Oversized reply")
    result = json.loads(reply)
    return int(result["code"]), str(result["output"])


async def _send(*args):
    try:
        return await asyncio.to_thread(_job, *args)
    except (OSError, ValueError, KeyError, TypeError):
        return 125, "Code layer unavailable"


_last = (None, "")  # what the installer layer holds now, and its problem if any


def _node_projects(snapshot: Path):
    """Manifests of every npm project in the repository, and the folders that lack a lock file."""
    names, unlocked = [], []
    for path in sorted(snapshot.rglob("package.json"), key=lambda p: (len(p.parts), p)):
        if "node_modules" in path.parts:
            continue
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
            wanted = manifest.get("dependencies") or manifest.get("devDependencies")
        except (ValueError, AttributeError):
            continue
        lock, folder = path.with_name("package-lock.json"), path.parent.relative_to(snapshot).as_posix()
        if wanted and lock.is_file():
            names += [p.relative_to(snapshot).as_posix() for p in (path, lock)]
        elif wanted:
            unlocked.append(folder)
    return names[:16], unlocked  # shortcut: 8 projects, raise it if a demo repository has more


async def install(snapshot: Path, suite: str, timeout: int):
    """Install locked dependencies with install scripts off. Returns an error message or ""."""
    global _last
    job, names, unlocked = "none", (), []
    if suite == "npm test" and (snapshot / "package.json").is_file():
        names, unlocked = _node_projects(snapshot)
        job = "npm" if names else "none"
    elif suite == "pytest" and (snapshot / "requirements.txt").is_file():
        job, names = "pip", ("requirements.txt",)
        for line in (snapshot / "requirements.txt").read_text(encoding="utf-8").splitlines():
            line = re.sub(r"(^|\s)#.*", "", line).strip()
            if line and not (_REQUIREMENT.fullmatch(line) or re.fullmatch(r"(--hash=\S+\s*)+\\?", line)):
                _last = (None, "")
                await _send("deps", "none", [], [], timeout)
                return "requirements.txt has an entry that is not a plain package, so dependencies were not installed"
    key = hashlib.sha256(repr([job, [(n, (snapshot / n).read_bytes()) for n in names]]).encode()).hexdigest()
    if _last[0] != key:  # each attempt tests the same packages, so install them once
        # "none" still clears what an earlier repository installed.
        code, output = await _send("deps", job, [(n, snapshot / n) for n in names], [], timeout)
        problem = "" if code == 0 else f"Dependency installation failed: {output[-1500:]}"
        _last = (None if problem else key, problem)
    problem = _last[1]
    if unlocked:
        problem = f"No package-lock.json in {', '.join(unlocked[:5])}, so its dependencies were not installed. {problem}"
    return problem.strip()


async def suite(snapshot: Path, job: str, check, timeout: int):
    files = [(p.relative_to(snapshot).as_posix(), p) for p in sorted(snapshot.rglob("*"))]
    return await _send("code", job, files, check, timeout)
