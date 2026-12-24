"""Runs ONE job as an unprivileged user, then exits. start.sh starts a fresh one.

Request: a JSON line, then a tar of files. Reply: JSON {"code", "output"}.
Commands are fixed here; the caller picks one by name and never supplies a command line.
"""
import json
import os
from pathlib import Path
import resource
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

LAYER = sys.argv[1]
DEPS = Path("/code/deps")
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "CI": "1", "PYTHONDONTWRITEBYTECODE": "1"}
JOBS = {
    "deps": {
        "none": ["true"],  # only clears the previous repository's packages
        # npm runs code from git dependencies even with scripts off, so it gets no git.
        "npm": ["npm", "ci", "--ignore-scripts", "--git=/bin/false", "--no-audit", "--no-fund"],
        "pip": ["python", "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
                "--only-binary=:all:", "--target", str(DEPS / "python"), "-r", "requirements.txt"],
    },
    "code": {
        "pytest": ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        "npm test": ["npm", "test", "--silent"],
        "attack": ["python", ".conduit-attack.py"],  # app/services/attack_harness.py
    },
}[LAYER]


# Our own copy of prebuild-install. After a download it loads the binary to try it, which would run package code here.
PREBUILT = ["node", "-e", "const m = require('module'), load = m._load;"
            "m._load = (id, ...rest) => /\\.node$/i.test(id) ? {} : load(id, ...rest);"
            "require('/usr/local/lib/node_modules/prebuild-install/bin.js')"]


def kill_others():
    try:
        os.kill(-1, signal.SIGKILL)  # every other process of this user; never the caller
    except ProcessLookupError:
        pass


def empty(folder):
    for child in folder.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child, ignore_errors=True)
        else:
            child.unlink(missing_ok=True)


def run(args, cwd, env, timeout):
    with tempfile.TemporaryFile(dir="/dev/shm") as log:
        process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout)
        except subprocess.TimeoutExpired:
            code = 124
        kill_others()
        size = log.seek(0, 2)
        log.seek(max(0, size - 200_000))  # test summaries are at the end
        return code, log.read().decode(errors="replace")


def install_npm(command, work, env, timeout):
    """Install every npm project in the repository, not only the one at its root."""
    end, problems = time.monotonic() + timeout, []
    for lock in sorted(work.rglob("package-lock.json")):
        folder = lock.parent
        code, output = run(command, folder, env, max(1, end - time.monotonic()))
        if code:
            problems.append(f"{folder.relative_to(work)}: {output[-1000:]}")
            continue
        # Install scripts stay off. The one exception downloads a ready-made native binary.
        packages = folder / "node_modules"
        for manifest in [*packages.glob("*/package.json"), *packages.glob("@*/*/package.json")]:
            script = (json.loads(manifest.read_text(encoding="utf-8")).get("scripts") or {}).get("install", "")
            if script.startswith("prebuild-install"):
                code, output = run(PREBUILT, manifest.parent, env, max(1, end - time.monotonic()))
                if code:
                    problems.append(f"no ready-made binary for {manifest.parent.name}: {output[-300:]}")
    shutil.rmtree(DEPS / ".npm", ignore_errors=True)  # the download cache would sit in memory
    return int(bool(problems)), "\n".join(problems)


def execute(header, stream):
    command = JOBS[header["job"]]
    timeout = min(int(header["timeout"]), 900)
    root = DEPS if LAYER == "deps" else Path("/code/work")
    empty(root)
    work = root
    env = dict(ENV, HOME=str(root))
    if LAYER == "deps":
        work = root / "node" if header["job"] == "npm" else root / "python-src"
        work.mkdir()
        env["TMPDIR"] = str(root)
    else:
        empty(Path("/code/tmp"))
        env.update(HOME="/code/tmp", TMPDIR="/code/tmp", PYTHONPATH=str(DEPS / "python"),
                   NODE_OPTIONS="--max-old-space-size=768")
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        archive.extractall(work, filter="data")
    if LAYER == "code":
        for lock in list(work.rglob("package-lock.json")):
            modules = DEPS / "node" / lock.parent.relative_to(work) / "node_modules"
            local = lock.parent / "node_modules"
            if modules.is_dir() and not local.exists():
                local.mkdir()  # a real folder, because tools such as vite keep a cache in it
                for package in modules.iterdir():
                    (local / package.name).symlink_to(package)
        for name in header.get("check", []):
            code, output = run(["node", "--check", name], work, env, 30)
            if code:
                return code, output
    if header["job"] == "npm":
        return install_npm(command, work, env, timeout)
    return run(command, work, env, timeout)


kill_others()
Path("/proc/self/oom_score_adj").write_text("1000")  # out of memory: lose the job, not the agents
resource.setrlimit(resource.RLIMIT_NPROC, (128, 128))
resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024,) * 2)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
os.umask(0o022 if LAYER == "deps" else 0o027)

path = Path("/run") / LAYER / "job.sock"
path.unlink(missing_ok=True)
with socket.socket(socket.AF_UNIX) as server:
    server.bind(str(path))
    os.chmod(path, 0o660)  # the agent user is in this group
    server.listen(1)
    client, _ = server.accept()
    server.close()
    path.unlink()  # the next job waits for a fresh runner
    with client:
        client.settimeout(60)
        try:
            with client.makefile("rb") as stream:
                try:
                    code, output = execute(json.loads(stream.readline(65536)), stream)
                finally:
                    # tarfile can stop before the last padding. Closing with unread bytes would lose the reply.
                    while stream.read(65536):
                        pass
        except Exception as error:
            code, output = 126, f"Sandbox job rejected: {type(error).__name__}"
        client.sendall(json.dumps({"code": code, "output": output}).encode())
