import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path
from app import config
from app.models.schemas import CheckResult, Finding, TestReport
from app.services.proc import run_cmd

SANDBOX = ["--rm", "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--memory", "1g", "--cpus", "1", "--pids-limit", "256"]


def detect(workdir: Path):
    if (workdir / "pytest.ini").exists() or (workdir / "pyproject.toml").exists() or (workdir / "tests").is_dir():
        return "pytest", "python:3.12-slim", "python -m pytest -q"
    if (workdir / "package.json").exists():
        return "npm test", "node:20-slim", "npm test --silent"
    if (workdir / "go.mod").exists():
        return "go test", "golang:1.22-alpine", "go test ./..."
    if (workdir / "Cargo.toml").exists():
        return "cargo test", "rust:1.78-slim", "cargo test --quiet"
    if (workdir / "pom.xml").exists():
        return "mvn test", "maven:3.9-eclipse-temurin-21", "mvn -q test"
    return None


def verify_rescan(before: list[Finding], after: list[Finding], modified_files: list[str] | None = None) -> tuple[bool, str]:
    """Verify targeted findings were eliminated, no new severe issues appeared, and the entire repo is clean."""
    if not before:
        if after:
            sample = ", ".join(f"{f.file}:{f.line} [{f.rule}]" for f in after[:5])
            return False, f"Remaining repository vulnerabilities ({len(after)}): {sample}"
        return True, "Semgrep security rescan completed (0 active findings)."

    norm = lambda p: p.replace("\\", "/").lstrip("./")
    mod_set = {norm(m) for m in (modified_files or [])}
    targeted = [f for f in before if not mod_set or norm(f.file) in mod_set]
    if not targeted:
        targeted = before[: config.MAX_FINDINGS_PER_RUN]

    before_counts = Counter((norm(f.file), f.rule) for f in targeted)
    after_counts = Counter((norm(f.file), f.rule) for f in after)

    remaining: list[str] = []
    for (fpath, rule), prev_n in before_counts.items():
        curr_n = after_counts.get((fpath, rule), 0)
        if curr_n >= prev_n:
            remaining.append(f"{fpath} [{rule}] ({curr_n} remaining)")

    # Detect newly introduced high/critical findings in modified files
    new_severe: list[str] = []
    before_all = Counter((norm(f.file), f.rule) for f in before)
    for f in after:
        key = (norm(f.file), f.rule)
        if f.severity.lower() in ("critical", "high") and after_counts[key] > before_all.get(key, 0):
            if not mod_set or norm(f.file) in mod_set:
                new_severe.append(f"{f.file}:{f.line} [{f.rule}]")

    if remaining or new_severe:
        parts = []
        if remaining:
            parts.append("Unresolved targeted findings: " + ", ".join(remaining[:5]))
        if new_severe:
            parts.append("New high/critical findings introduced: " + ", ".join(new_severe[:5]))
        return False, "; ".join(parts)

    # Whole-repository check: ensure no unresolved vulnerabilities remain anywhere in the repo
    if after:
        other = [f"{f.file}:{f.line} [{f.rule}]" for f in after[:6]]
        return False, f"Remaining repository vulnerabilities ({len(after)}): " + ", ".join(other)

    resolved_count = sum(before_counts.values())
    return True, f"Semgrep security rescan passed ({resolved_count} targeted finding(s) resolved, 0 total remaining)."


async def _prepare_docker_deps(workdir: Path, name: str, image: str) -> str | None:
    """Optional Stage-1 dependency install into an isolated Docker volume before --network none tests."""
    if not config.ALLOW_DOCKER_DEPENDENCY_INSTALL:
        return None
    vol_name = f"conduit-deps-{workdir.parent.name}"
    if name == "pytest" and (workdir / "requirements.txt").exists():
        cmd = "pip install --no-cache-dir -q -r requirements.txt -t /deps"
        code, _ = await run_cmd(
            ["docker", "run", "--rm", "-v", f"{workdir.as_posix()}:/work:ro", "-v", f"{vol_name}:/deps", "-w", "/work", image, "sh", "-c", cmd],
            timeout=config.STEP_TIMEOUT,
        )
        return vol_name if code == 0 else None
    if name == "npm test" and (workdir / "package.json").exists():
        cmd = "cp package.json /deps/ && ([ -f package-lock.json ] && cp package-lock.json /deps/ || true) && cd /deps && npm install --no-audit --no-fund --silent"
        code, _ = await run_cmd(
            ["docker", "run", "--rm", "-v", f"{workdir.as_posix()}:/work:ro", "-v", f"{vol_name}:/deps", "-w", "/work", image, "sh", "-c", cmd],
            timeout=config.STEP_TIMEOUT,
        )
        return vol_name if code == 0 else None
    return None


async def _run_host_tests(workdir: Path, name: str) -> CheckResult:
    """Execute the repository's real test suite locally in workdir when Docker is unavailable in dev mode."""
    if name == "pytest":
        cmd_list = [sys.executable, "-m", "pytest", "-q"]
        env = {"PYTHONPATH": str(workdir)}
        code, out = await run_cmd(cmd_list, cwd=workdir, env=env, timeout=config.STEP_TIMEOUT)
        return CheckResult(
            name="pytest (local)",
            command="python -m pytest -q",
            status="passed" if code == 0 else "failed",
            exit_code=code,
            output=out or "pytest completed.",
        )

    if name == "npm test":
        npm_bin = shutil.which("npm") or shutil.which("npm.cmd")
        if not npm_bin:
            return CheckResult(name="npm test", command="npm test", status="skipped", output="npm not installed on host.")
        # Ensure node_modules never gets committed into remediation branch
        exclude = workdir / ".git" / "info" / "exclude"
        if exclude.parent.exists():
            cur = exclude.read_text(encoding="utf-8", errors="replace") if exclude.exists() else ""
            if "node_modules/" not in cur:
                exclude.write_text(cur.rstrip() + "\nnode_modules/\n**/node_modules/\n", encoding="utf-8")

        # Install dependencies in root and any direct subpackages (e.g. server/, client/)
        pkg_dirs = [workdir]
        for child in workdir.iterdir():
            if child.is_dir() and child.name not in ("node_modules", ".git") and (child / "package.json").is_file():
                pkg_dirs.append(child)

        for pdir in pkg_dirs:
            if not (pdir / "node_modules").exists() and (pdir / "package.json").exists():
                try:
                    pkg = json.loads((pdir / "package.json").read_text(encoding="utf-8", errors="replace"))
                    if pkg.get("dependencies") or pkg.get("devDependencies"):
                        ic, iout = await run_cmd([npm_bin, "install", "--no-audit", "--no-fund", "--silent"], cwd=pdir, timeout=config.STEP_TIMEOUT)
                        if ic != 0:
                            return CheckResult(name="npm install", command=f"npm install ({pdir.name})", status="failed", exit_code=ic, output=iout)
                except Exception:
                    pass
        code, out = await run_cmd([npm_bin, "test", "--silent"], cwd=workdir, timeout=config.STEP_TIMEOUT)
        return CheckResult(
            name="npm test (local)",
            command="npm test --silent",
            status="passed" if code == 0 else "failed",
            exit_code=code,
            output=out or "npm test completed.",
        )

    if name == "go test" and shutil.which("go"):
        code, out = await run_cmd(["go", "test", "./..."], cwd=workdir, timeout=config.STEP_TIMEOUT)
        return CheckResult(name="go test (local)", command="go test ./...", status="passed" if code == 0 else "failed", exit_code=code, output=out)

    if name == "cargo test" and shutil.which("cargo"):
        code, out = await run_cmd(["cargo", "test", "--quiet"], cwd=workdir, timeout=config.STEP_TIMEOUT)
        return CheckResult(name="cargo test (local)", command="cargo test --quiet", status="passed" if code == 0 else "failed", exit_code=code, output=out)

    return CheckResult(name="isolated tests", status="skipped", output=f"Docker unavailable and no local runner found for {name}.")


async def run_tests(workdir: Path, patch_diff: str, baseline_findings: list[Finding] | None = None) -> TestReport:
    checks: list[CheckResult] = []

    # 1. Patch Integrity Check (works whether Coder already edited workdir or workdir is clean)
    c_existing, out_existing = await run_cmd(["git", "diff", "--name-only"], cwd=workdir)
    already_modified = c_existing == 0 and bool(out_existing.strip())

    if not patch_diff.strip() or c_existing != 0:
        return TestReport(checks=[CheckResult(name="patch integrity", status="failed",
                                              output="Missing patch or unreadable worktree")])
    if already_modified:
        (workdir / ".conduit.patch").write_text(patch_diff, encoding="utf-8")
        code, out = await run_cmd(["git", "apply", "--reverse", "--check", "--recount", "--ignore-whitespace", ".conduit.patch"], cwd=workdir)
        (workdir / ".conduit.patch").unlink(missing_ok=True)
        if code != 0:
            return TestReport(checks=[CheckResult(name="patch integrity", command="git apply --reverse --check",
                                                  status="failed", exit_code=code, output="Reverse check failed")])
        else:
            checks.append(CheckResult(name="patch integrity", command="git apply --reverse --check", status="passed", exit_code=0, output="Coder's in-place modifications verified against unified diff."))
    else:
        (workdir / ".conduit.patch").write_text(patch_diff, encoding="utf-8")
        code, out = await run_cmd(["git", "apply", "--recount", "--ignore-whitespace", ".conduit.patch"], cwd=workdir)
        (workdir / ".conduit.patch").unlink(missing_ok=True)
        if code != 0:
            return TestReport(checks=[CheckResult(name="patch integrity", command="git apply", status="failed", exit_code=code, output=out)])
        checks.append(CheckResult(name="patch integrity", command="git apply", status="passed", exit_code=0, output="Remediation patch applies cleanly to repository."))

    # 2. Syntax Validation on Modified Files
    c_diff, out_diff = await run_cmd(["git", "diff", "--name-only"], cwd=workdir)
    modified = [l.strip() for l in out_diff.strip().splitlines() if l.strip()] if c_diff == 0 else []

    js_files = [f for f in modified if f.endswith((".js", ".cjs", ".mjs"))]
    py_files = [f for f in modified if f.endswith(".py")]

    if js_files and shutil.which("node"):
        js_errors = []
        for jf in js_files:
            fp = workdir / jf
            if fp.exists():
                c, out = await run_cmd(["node", "--check", str(fp)], cwd=workdir)
                if c != 0:
                    js_errors.append(f"{jf}: {out}")
        if js_errors:
            checks.append(CheckResult(name="syntax validation (node)", command="node --check", status="failed", exit_code=1, output="\n".join(js_errors)))
        else:
            checks.append(CheckResult(name="syntax validation (node)", command="node --check", status="passed", exit_code=0, output=f"JavaScript syntax verified for {len(js_files)} file(s)."))

    if py_files and (shutil.which("python") or sys.executable):
        py_bin = shutil.which("python") or sys.executable
        py_errors = []
        for pf in py_files:
            fp = workdir / pf
            if fp.exists():
                c, out = await run_cmd([py_bin, "-m", "py_compile", str(fp)], cwd=workdir)
                if c != 0:
                    py_errors.append(f"{pf}: {out}")
        if py_errors:
            checks.append(CheckResult(name="syntax validation (python)", command="python -m py_compile", status="failed", exit_code=1, output="\n".join(py_errors)))
        else:
            checks.append(CheckResult(name="syntax validation (python)", command="python -m py_compile", status="passed", exit_code=0, output=f"Python syntax verified for {len(py_files)} file(s)."))

    # 3. Security Rescan Verification (Semgrep)
    from app.agents import scanner
    rescan = await scanner.scan(workdir)
    remaining_findings: list[Finding] = []
    if rescan.status == "ok":
        remaining_findings = rescan.findings
        ok_rescan, rescan_msg = verify_rescan(baseline_findings or [], rescan.findings, modified)
        checks.append(
            CheckResult(
                name="security rescan",
                command="semgrep scan",
                status="passed" if ok_rescan else "failed",
                exit_code=0 if ok_rescan else 1,
                output=rescan_msg,
            )
        )
    elif rescan.status == "failed":
        checks.append(CheckResult(name="security rescan", command="semgrep scan", status="failed", exit_code=1, output=rescan.note))
    else:
        checks.append(CheckResult(name="security rescan", status="unavailable", output="No rescan evidence"))

    # 4. Isolated Docker Unit Tests (with dev host fallback if Docker daemon is unavailable)
    d = detect(workdir)
    if d and config.ALLOW_DOCKER_TESTS and shutil.which("docker"):
        name, image, cmd = d
        deps_vol = await _prepare_docker_deps(workdir, name, image)
        vol_args = ["-v", f"{workdir.as_posix()}:/work"]
        env_args: list[str] = []
        if deps_vol:
            if name == "pytest":
                vol_args += ["-v", f"{deps_vol}:/deps:ro"]
                env_args += ["-e", "PYTHONPATH=/deps"]
            elif name == "npm test":
                vol_args += ["-v", f"{deps_vol}/node_modules:/work/node_modules:ro"]
        args = ["docker", "run", *SANDBOX, *vol_args, *env_args, "-w", "/work", image, "sh", "-c", cmd]
        code, out = await run_cmd(args, timeout=config.STEP_TIMEOUT)
        if deps_vol:
            await run_cmd(["docker", "volume", "rm", "-f", deps_vol])
        if code == 0:
            checks.append(CheckResult(name=name, command=cmd, status="passed", exit_code=code, output=out))
        elif code == 127 or "not found" in out.lower():
            if config.ALLOW_HOST_TESTS:
                checks.append(await _run_host_tests(workdir, name))
            else:
                checks.append(CheckResult(name=name, command=cmd, status="skipped", exit_code=code, output=f"Test runner or dependencies not pre-installed in clean clone ({out.strip()[:200]}); isolated test execution skipped."))
        elif any(x in out.lower() for x in ("failed to connect to the docker", "cannot connect to the docker", "dockerdesktoplinuxengine", "is the docker daemon running")):
            if config.ALLOW_HOST_TESTS:
                checks.append(await _run_host_tests(workdir, name))
            else:
                checks.append(CheckResult(name=name, command=cmd, status="skipped", exit_code=code, output="Docker daemon unavailable on host; container test execution skipped."))
        else:
            checks.append(CheckResult(name=name, command=cmd, status="failed", exit_code=code, output=out))
    elif d:
        if config.ALLOW_HOST_TESTS:
            checks.append(await _run_host_tests(workdir, d[0]))
        else:
            checks.append(CheckResult(name="isolated tests", status="skipped", output="Docker isolation unavailable or disabled; unit tests skipped."))

    return TestReport(checks=checks, remaining_findings=remaining_findings)

