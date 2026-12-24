import json
import re
import tempfile
import shutil
from collections import Counter
from pathlib import Path
from app import config
from app.models.schemas import CheckResult, Finding, TestReport
from app.services.proc import run_cmd
from app.services import coderun
from app.services.patches import apply_checked, suppresses
from app.services.sandbox import check_copy, identity

SANDBOX = ["--rm", "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--memory", "1g", "--cpus", "1", "--pids-limit", "256", "--pull=never", "--read-only",
           "--user", "65534:65534", "--tmpfs", "/work:rw,nosuid,nodev,size=192m,mode=1777",
           "--tmpfs", "/tmp:rw,nosuid,nodev,size=64m,mode=1777", "-e", "HOME=/tmp"]


# What each runner prints when at least one test really passed. Exit code 0 alone also covers `echo ok` and skipped suites.
# shortcut: a repository can still print a false count. Only a person reading its tests can rule that out.
PASSED = {
    "pytest": r"\b[1-9]\d* passed\b",
    # Jest, Vitest, Mocha, Playwright, AVA; then node:test, tap and tape. Suite and file counts are not tests.
    "npm test": r"^(?!\s*Test (?:Suites|Files)\b).*\b[1-9]\d* (?:tests? )?(?:passed|passing)\b|^\W*pass +[1-9]",
    "go test": r"^--- PASS: ",
    "cargo test": r"^test result: ok\. [1-9]",
    "mvn test": r"Tests run: (\d+), Failures: 0, Errors: 0, Skipped: (?!\1\b)\d+",
}


def ran_a_test(suite: str, output: str) -> bool:
    return bool(re.search(PASSED[suite], re.sub(r"\x1b\[[\d;]*m", "", output), re.M))


def detect(workdir: Path):
    npm = "npm test", "node:20-slim", "npm test --silent"
    pytest = "pytest", "conduit-python:3.12", "python -m pytest -q"  # sandbox/python.Dockerfile
    node = (workdir / "package.json").is_file()
    if node:
        try:
            script = json.loads((workdir / "package.json").read_text(encoding="utf-8"))["scripts"]["test"]
            if "no test specified" not in script:
                return npm
        except (ValueError, KeyError, TypeError):
            pass
    if (workdir / "pytest.ini").exists() or any(
            "node_modules" not in p.parts for pattern in ("test_*.py", "*_test.py") for p in workdir.rglob(pattern)):
        return pytest
    if node:
        return npm
    if (workdir / "pyproject.toml").exists():
        return pytest
    if (workdir / "go.mod").exists():
        return "go test", "golang:1.22-alpine", "go test -v ./..."
    if (workdir / "Cargo.toml").exists():
        return "cargo test", "rust:1.78-slim", "cargo test --quiet"
    if (workdir / "pom.xml").exists():
        return "mvn test", "maven:3.9-eclipse-temurin-21", "mvn -B test"
    return None


def only_known_failures(before: str, after: str) -> bool:
    """True when pytest shows no new failure and no fewer passing tests than before the patch."""
    def read(output):
        passed = re.findall(r"(\d+) passed", output)
        return set(re.findall(r"^(?:FAILED|ERROR) (\S+)", output, re.M)), int(passed[-1]) if passed else 0
    (old, old_passed), (new, new_passed) = read(before), read(after)
    return bool(old and new and new <= old and new_passed >= old_passed > 0)


def is_partial(before: list[Finding], after: list[Finding]) -> bool:
    """Fewer findings than before the patch and none of a kind that was not there already."""
    count = lambda rows: Counter((f.file.replace("\\", "/"), f.rule) for f in rows)
    return 0 < len(after) < len(before) and not count(after) - count(before)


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


async def _suite(snapshot, suite, javascript):
    name, image, cmd = suite
    if coderun.ENABLED:
        if name not in ("pytest", "npm test", "attack"):
            return CheckResult(name=name, status="unavailable", output="The sandbox runs Node and Python tests only")
        code, out = await coderun.suite(snapshot, name, javascript, config.STEP_TIMEOUT)
        if code in (125, 126, 127):
            return CheckResult(name=name, command=cmd, status="unavailable", exit_code=code, output=out[-500:])
        return CheckResult(name=name, command=cmd, status="passed" if code == 0 else "failed", exit_code=code, output=out)
    if not config.ALLOW_DOCKER_TESTS or not shutil.which("docker") or "," in str(snapshot):
        return CheckResult(name=name, status="unavailable", output="Isolated execution unavailable")
    # Fixed bootstrap only. Filenames are separate positional arguments, never shell source.
    bootstrap = 'set -eu; cp -R /source/. /work/; '
    if name == "npm test" and javascript:
        bootstrap += 'for file in "$@"; do node --check "$file"; done; '
    bootstrap += "exec " + cmd  # detect() returns literal commands only
    mount = f"type=bind,src={snapshot.as_posix()},dst=/source,readonly"
    args = ["docker", "run", *SANDBOX, "--mount", mount, "-w", "/work",
            "--entrypoint", "/bin/sh", image, "-c", bootstrap, "conduit", *javascript]
    code, out = await run_cmd(args, timeout=config.STEP_TIMEOUT)
    if code in (None, 125, 126, 127):
        return CheckResult(name=name, command=cmd, status="unavailable", exit_code=code,
                           output=f"Sandbox, image {image} or test runner unavailable")
    return CheckResult(name=name, command=cmd, status="passed" if code == 0 else "failed",
                       exit_code=code, output=out)


async def _tested(snapshot, suite, javascript, patch_diff):
    """Run the suite. If it fails, run it without the patch too: only new failures count against the fix."""
    problem = await coderun.install(snapshot, suite[0], config.STEP_TIMEOUT) if coderun.ENABLED else ""
    check = await _suite(snapshot, suite, javascript)
    if check.status == "failed" and problem:
        check.status = "unavailable"
        check.output = f"{problem}\n{check.output}"
    elif check.status == "failed" and check.exit_code == 1:
        with tempfile.TemporaryDirectory(prefix="conduit-before-") as folder:
            root = Path(folder).resolve()
            (root / "patch.diff").write_bytes(patch_diff.encode())
            shutil.copytree(snapshot, root / "source")
            code, _ = await run_cmd(["git", "apply", "--reverse", str(root / "patch.diff")], cwd=root / "source")
            before = await _suite(root / "source", suite, []) if code == 0 else None
        if before and before.status == "failed" and before.exit_code == 1:
            if suite[0] == "pytest" and only_known_failures(before.output, check.output):
                known = len(set(re.findall(r"^(?:FAILED|ERROR) (\S+)", check.output, re.M)))
                check.status, check.known_failures = "passed", known
                check.output = f"{known} test(s) already failed before the patch. No new failures.\n{check.output}"
            elif suite[0] != "pytest":
                check.status = "unavailable"
                check.output = f"Tests already failed before the patch, so they prove nothing.\n{check.output}"
    if check.status == "passed" and not ran_a_test(suite[0], check.output):
        check.status = "unavailable"
        check.output = f"The test command succeeded but did not show that any test passed.\n{check.output}"
    check.output = check.output[-config.MAX_OUTPUT_CHARS:]  # summaries are at the end
    return check


async def run_tests(workdir: Path, patch_diff: str, baseline_findings: list[Finding] | None = None) -> TestReport:
    checks: list[CheckResult] = []

    def failed(message, code=None):
        return TestReport(checks=[CheckResult(name="patch integrity", status="failed", exit_code=code, output=message)])

    if not patch_diff.strip():
        return failed("Missing patch")
    if suppresses(patch_diff):
        return failed("The patch silences the scanner instead of fixing the code")
    try:
        with tempfile.TemporaryDirectory(prefix="conduit-check-") as directory:
            scratch = Path(directory).resolve()
            if scratch.is_relative_to(workdir.resolve()):
                return failed("Unsafe scratch directory")
            code, diff = await run_cmd(["git", "diff", "--no-ext-diff"], cwd=workdir)
            if code != 0 or (diff and diff != patch_diff):
                return failed("Worktree does not match reviewed diff")
            code, _ = await apply_checked(workdir, patch_diff, reverse_check=bool(diff), command=run_cmd)
            if code != 0:
                return failed("Patch application or reverse check failed", code)
            code, diff = await run_cmd(["git", "diff", "--no-ext-diff"], cwd=workdir)
            if code != 0 or diff != patch_diff:
                return failed("Candidate diff changed")
            snapshot = scratch / "source"
            snapshot.mkdir(mode=0o755)
            before = await identity(workdir, snapshot)
            checks.append(CheckResult(name="patch integrity", status="passed", exit_code=0,
                                      output="Tracked snapshot matches the candidate diff"))
            code, names = await run_cmd(["git", "diff", "--name-only", "-z"], cwd=workdir)
            if code != 0 or not names.endswith("\x00"):
                return failed("No modified paths")
            modified = names[:-1].split("\x00")
            javascript = []
            for name in modified:
                path = (snapshot / name).resolve(strict=True)
                if not path.is_relative_to(snapshot) or not path.is_file():
                    return failed("Untracked or unsafe candidate path")
                if name.endswith(".py"):
                    # Compile bytes without importing repository modules or writing bytecode.
                    try:
                        compile(path.read_bytes(), name, "exec", dont_inherit=True)
                    except (SyntaxError, ValueError, RecursionError):
                        checks.append(CheckResult(name="syntax validation (python)", status="failed",
                                                  exit_code=1, output="Invalid Python syntax"))
                        return TestReport(checks=checks)
                elif name.endswith((".js", ".mjs", ".cjs")):
                    javascript.append("./" + name)
            if any(name.endswith(".py") for name in modified):
                checks.append(CheckResult(name="syntax validation (python)", status="passed", exit_code=0))
            report = await _verify_snapshot(snapshot, baseline_findings, modified, javascript, checks, before, patch_diff)
            await check_copy(snapshot, before)
            if before != await identity(workdir):
                return failed("Candidate changed during verification")
            code, final = await run_cmd(["git", "diff", "--no-ext-diff"], cwd=workdir)
            if code != 0 or final != patch_diff:
                return failed("Candidate diff changed during verification")
            return report
    except (ValueError, OSError):
        return failed("Cannot establish an isolated tracked snapshot")


async def _verify_snapshot(snapshot, baseline_findings, modified, javascript, checks, before, patch_diff):
    # 3. Security Rescan Verification (Semgrep)
    from app.agents import scanner
    rescan = await scanner.scan(snapshot)
    remaining_findings: list[Finding] = []
    partial = False
    # A new test may sit in a folder Semgrep skips. A file that had findings must be read again.
    had_findings = {f.file for f in baseline_findings or []}
    unread = sorted(set(modified) & (set(rescan.unparsed) | set(rescan.skipped) & had_findings))
    if rescan.status == "ok" and unread:
        checks.append(CheckResult(name="security rescan", command="semgrep scan", status="failed", exit_code=1,
                                  output=f"Semgrep did not fully read the patched file(s): {', '.join(unread[:5])}"))
    elif rescan.status == "ok":
        remaining_findings = rescan.findings
        partial = is_partial(baseline_findings or [], rescan.findings)
        ok_rescan, rescan_msg = verify_rescan(baseline_findings or [], rescan.findings, modified)
        if rescan.note:
            rescan_msg += f" Not covered: {rescan.note}"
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

    await check_copy(snapshot, before)
    suite = detect(snapshot)
    if suite:
        checks.append(await _tested(snapshot, suite, javascript, patch_diff))
    else:
        checks.append(CheckResult(name="isolated tests", status="unavailable",
                                  output="No supported test suite detected"))
    return TestReport(checks=checks, remaining_findings=remaining_findings, partial=partial)

