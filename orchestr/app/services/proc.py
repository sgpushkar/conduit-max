import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from app import config
from app.security.egress import public_address
from app.security.validation import validate_ref, validate_repo_url


def _child_env(args, cwd, extra, home):
    # Preserve OS bootstrap variables only. Do not inherit proxy, cloud, Git,
    # Docker, SSH or language-runtime configuration from the API process.
    directory = Path(cwd).resolve() if cwd else None
    paths = [str(Path(sys.executable).parent)]
    for part in os.get_exec_path():
        if not os.path.isabs(part):
            continue
        path = Path(part).resolve()
        if directory and (directory == path or directory in path.parents):
            continue
        paths.append(str(path))
    child = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG")
             if k in os.environ}
    child.update(PATH=os.pathsep.join(paths), HOME=home, USERPROFILE=home, TEMP=home, TMP=home,
                 TMPDIR=home, DOCKER_CONFIG=home, XDG_CONFIG_HOME=home, PYTHONNOUSERSITE="1",
                 GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                 GIT_ALLOW_PROTOCOL="https", GIT_LFS_SKIP_SMUDGE="1")
    if extra:
        if (args[:2] not in (["git", "clone"], ["git", "push"])
                or len(args) < 5 or args[-3] != "--"
                or validate_repo_url(args[-2]) != args[-2]
                or set(extra) != {"GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"}
                or extra["GIT_CONFIG_COUNT"] != "1"
                or extra["GIT_CONFIG_KEY_0"] != "http.https://github.com/.extraheader"
                or not re.fullmatch(r"Authorization: Basic [A-Za-z0-9+/]+=*", extra["GIT_CONFIG_VALUE_0"])):
            raise ValueError("Unexpected process environment")
        child.update(extra)
    return child


def _git_transport(args, executable, child, cwd):
    if len(args) < 5 or args[-3] != "--" or validate_repo_url(args[-2]) != args[-2]:
        raise ValueError("Invalid repository destination")
    flags = args[2:-3]
    if args[1] == "clone":
        if flags[:3] == ["--no-tags", "--config", "core.hooksPath="]:
            flags = flags[3:]
        if flags[:2] == ["--depth", "1"]:
            flags = flags[2:]
        if len(flags) == 2 and flags[0] == "--branch" and validate_ref(flags[1]) == flags[1]:
            flags = []
    if flags:
        raise ValueError("Unexpected transport options")
    ip = public_address("github.com")
    if ":" in ip:
        raise ValueError("Git requires a public IPv4 address")
    # Probes must never receive an authorization header.
    clean = {k: v for k, v in child.items() if not k.startswith("GIT_CONFIG_")}
    clean.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    probe = dict(env=clean, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                 stderr=subprocess.DEVNULL, timeout=5)
    supported = subprocess.run([executable, "--no-pager", "help", "--config"],
                               cwd=child["HOME"], **probe)
    if supported.returncode or b"http.curloptResolve" not in supported.stdout.splitlines():
        raise ValueError("Git destination pinning unavailable")
    if args[1] == "push":
        local = subprocess.run([executable, "config", "--local", "--no-includes",
                                "--name-only", "--list"], cwd=cwd, **probe)
        if local.returncode or any(key.lower().startswith(
                (b"url.", b"http.", b"include.", b"includeif.", b"credential.", b"remote.https"))
                for key in local.stdout.splitlines()):
            raise ValueError("Untrusted local transport configuration")
    return ["-c", "http.curloptResolve=github.com:443:" + ip,
            "-c", "http.followRedirects=false", "-c", "http.proxy=",
            "-c", "http.sslVerify=true", "-c", "credential.helper=", "-c", "core.hooksPath="]


def _sync_run(args: list[str], cwd, timeout, env):
    try:
        with tempfile.TemporaryDirectory(prefix="conduit-child-") as home:
            child = _child_env(args, cwd, env, home)
            executable = shutil.which(args[0], path=child["PATH"])
            if not executable or not os.path.isabs(executable):
                return None, "Executable unavailable"
            if cwd and Path(executable).resolve().is_relative_to(Path(cwd).resolve()):
                return None, "Checkout executable denied"
            options = (_git_transport(args, executable, child, cwd)
                       if args[:2] in (["git", "clone"], ["git", "push"]) else [])
            res = subprocess.run(
                [executable, *options, *args[1:]], cwd=cwd, env=child, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=timeout or config.STEP_TIMEOUT, text=False,
            )
            if len(res.stdout) >= 5_000_000:
                return 1, "Command output exceeded safety limit"
            return res.returncode, res.stdout.decode(errors="replace")
    except FileNotFoundError:
        return None, "Executable unavailable"
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except (ValueError, OSError) as exc:
        return 1, f"command failed: {type(exc).__name__}"


async def run_cmd(args: list[str], cwd=None, timeout=None, env=None):
    """Run a command in a worker thread. Works with any asyncio event loop (Proactor or Selector) without raising NotImplementedError."""
    return await asyncio.to_thread(_sync_run, args, cwd, timeout, env)
