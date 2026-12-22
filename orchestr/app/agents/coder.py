import json
import re
import sys
import tempfile
from pathlib import Path
from app import config
from app.agents import scanner
from app.security.disclosure import restricted_source
from app.models.schemas import FileChange, Finding, Patch, ScanResult
from app.services import llm, patches
from app.services.proc import run_cmd

NODE_BUILTINS = set(getattr(sys, "stdlib_module_names", set())) | {
    "assert", "buffer", "child_process", "cluster", "console", "constants", "crypto", "dgram",
    "dns", "domain", "events", "fs", "http", "http2", "https", "module", "net", "os", "path",
    "perf_hooks", "process", "punycode", "querystring", "readline", "repl", "stream", "string_decoder",
    "timers", "tls", "tty", "url", "util", "v8", "vm", "worker_threads", "zlib",
}


def _find_uninstalled_npm_imports(files: patches.TrackedFiles, diff: str) -> list[str]:
    manifests = [name for name in files.names if name == "package.json"
                 or (name.count("/") == 1 and name.endswith("/package.json"))]
    if not manifests:
        return []
    declared: set[str] = set()
    for name in manifests:
        data = json.loads(files.path(name).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Invalid manifest")
        for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            if isinstance(data.get(section), dict):
                declared.update(data[section])
    missing: list[str] = []
    for line in diff.splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        for m in re.finditer(r"""(?:require\s*\(\s*|from\s+)['"]([^'"]+)['"]""", line):
            spec = m.group(1).strip()
            if spec.startswith((".", "/", "node:")):
                continue
            pkg_name = "/".join(spec.split("/")[:2]) if spec.startswith("@") else spec.split("/")[0]
            if pkg_name in NODE_BUILTINS or pkg_name in declared:
                continue
            if pkg_name not in missing:
                missing.append(pkg_name)
    return missing

SYS = (
    llm.UNTRUSTED + " You are an expert automated security engineer. "
    "Fix ALL reported security vulnerabilities in the provided target files with minimal, robust changes that eliminate both the vulnerability and static analysis (Semgrep) findings. "
    "Focus on fixing application source code (e.g. routes, controllers, app logic) and any flagged files cleanly without breaking existing tests. "
    "IMPORTANT: Do NOT import uninstalled third-party packages. Rely on standard built-in language APIs (e.g., fs.readdirSync allowlist lookup instead of passing request strings into path.join/path.resolve, boundary containment checks, parameterized SQL queries). "
    "Note for Express path traversal rules: Semgrep flags path.join/path.resolve with request-derived variables even after path.basename(); prefer allowlist lookup via fs.readdirSync(baseDir).find(...) or validated static mapping so Semgrep rescan passes cleanly. "
    "FORMAT REQUIREMENT: Provide your code modifications in either of the following two standard formats:\n\n"
    "FORMAT OPTION A (SEARCH/REPLACE blocks - recommended):\n"
    "FILE: <relative_path>\n"
    "<<<<<<< SEARCH\n"
    "<exact original lines to replace>\n"
    "=======\n"
    "<remediated replacement lines>\n"
    ">>>>>>> REPLACE\n\n"
    "FORMAT OPTION B (Unified Git Diff):\n"
    "--- a/<relative_path>\n"
    "+++ b/<relative_path>\n"
    "@@ ... @@\n"
    "-<removed line>\n"
    "+<added line>\n\n"
    "Existing test files are read-only. Never add comments that silence a scanner (nosemgrep, noqa, nosec, eslint-disable). "
    "Tokens such as __CONDUIT_SECRET_<number>__ stand for hidden values: copy them exactly and never invent one. "
    "After all file modifications, write a line '---EXPLANATION---' followed by a concise explanation of the security remediation."
)


# Models often reuse the SEARCH/REPLACE markers here, with an empty SEARCH part.
NEW_FILE = re.compile(r"NEW FILE:[ \t]*([^\r\n]+)\r?\n<<<<<<< (?:CONTENT|SEARCH)\r?\n(?:\s*=======\r?\n)?"
                      r"([\s\S]*?)\r?\n>>>>>>> (?:END|REPLACE)")
BAD_EDIT = ("The edit could not be used. Start every edit with its FILE line, copy the SEARCH lines exactly, "
            "and edit only the target file")


def _safe_target_path(workdir: Path, file_rel: str) -> Path | None:
    try:
        return patches.TrackedFiles.read(workdir).path(file_rel)
    except (OSError, ValueError):
        return None


def extract_windowed_context(content: str, findings: list[Finding], radius: int = 45, max_chars: int = 8000) -> str:
    """Return full file content if small, or merged line windows around findings for large files."""
    if len(content) <= max_chars:
        return content
    lines = content.splitlines()
    total = len(lines)
    ranges: list[tuple[int, int]] = []
    for f in findings:
        center = max(1, f.line or 1)
        start = max(1, center - radius)
        end = min(total, center + radius)
        if ranges and start <= ranges[-1][1] + 5:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))
    if not ranges:
        return content[:max_chars]

    chunks = []
    for start, end in ranges:
        snippet = "\n".join(lines[start - 1:end])  # no line numbers: the model copies this text exactly
        chunks.append(f"--- Lines {start}-{end} of {total} ---\n{snippet}")
    joined = "\n\n".join(chunks)
    return joined[:max_chars]


def apply_search_replace_blocks(workdir: Path, text: str, *, files=None, allowed=None) -> list[Path]:
    """Applies SEARCH/REPLACE blocks to files in workdir with exact and whitespace-tolerant matching."""
    pattern = r"(?:(?:FILE|File):\s*([^\n\r]+)[\r\n]+)?<<<<<<< SEARCH[\r\n]+([\s\S]*?)[\r\n]+=======[\r\n]+([\s\S]*?)[\r\n]+>>>>>>> REPLACE"
    blocks = re.findall(pattern, text)
    if not blocks:
        return []

    if len(blocks) != text.count("<<<<<<< SEARCH") or len(blocks) != text.count(">>>>>>> REPLACE"):
        return []
    try:
        files = files or patches.TrackedFiles.read(workdir)
        originals = {}
        edits = {}
        # Models often drop the FILE label. That is only safe to fill in when one file was asked about.
        current = next(iter(allowed)) if allowed and len(allowed) == 1 else ""
        for name, search_block, replace_block in blocks:
            name = current = name or current  # a second edit may leave out the FILE line
            path = files.path(name, allowed)
            if name not in originals:
                originals[name] = path.read_bytes()
                edits[name] = originals[name].decode("utf-8").replace("\r\n", "\n")
            content = edits[name]
            search = search_block.replace("\r\n", "\n").strip("\n")
            replace = replace_block.replace("\r\n", "\n").strip("\n")
            if not search.strip():
                return []
            if search in content:
                edits[name] = content.replace(search, replace, 1)
                continue
            wanted = [line.strip() for line in search.splitlines()]
            lines = content.splitlines()
            offsets = [i for i in range(len(lines) - len(wanted) + 1)
                       if [line.strip() for line in lines[i:i+len(wanted)]] == wanted]
            if len(offsets) != 1:
                return []
            i = offsets[0]
            edits[name] = "\n".join(lines[:i] + replace.splitlines() + lines[i+len(wanted):]) + "\n"
        for name, content in edits.items():
            if b"\r\n" in originals[name]:
                content = content.replace("\n", "\r\n")
            files.write(name, originals[name], content.encode())
        return [files.path(name) for name in edits]
    except (OSError, ValueError):
        return []


def extract_diff(raw: str) -> tuple[str, str]:
    diff_part, _, why = raw.partition("---EXPLANATION---")

    m = re.search(r"```(?:diff|patch)?\s*\n(.*?)\n```", diff_part, re.DOTALL)
    if m:
        extracted = m.group(1).strip()
    else:
        start_idx = -1
        for marker in ("diff --git", "--- a/", "--- "):
            idx = diff_part.find(marker)
            if idx != -1 and (start_idx == -1 or idx < start_idx):
                start_idx = idx
        if start_idx != -1:
            extracted = diff_part[start_idx:].strip()
        else:
            extracted = diff_part.strip().strip("`").removeprefix("diff").strip()

    extracted = re.sub(r"```+$", "", extracted).strip()
    return extracted + "\n", why.strip()


async def _patch_batch(
    workdir: Path,
    batch_findings: list[Finding],
    feedback: str | None = None,
    generate_regression_test: bool = False,
) -> tuple[bool, str, str]:
    """Generate and apply a single batch of remediations in workdir."""
    files_to_findings: dict[str, list[Finding]] = {}
    for f in batch_findings:
        files_to_findings.setdefault(f.file, []).append(f)

    try:
        files = await patches.manifest(workdir)
        allowed = set(files_to_findings)
        for name in allowed:
            files.path(name)
    except (ValueError, OSError):
        return False, "", "Unapproved finding path"
    ctx = []
    for rel_file, f_list in files_to_findings.items():
        p = files.path(rel_file)
        if restricted_source(p):
            return False, "", "Sensitive source excluded from model context"
        if p.is_file() and workdir.resolve() in p.resolve().parents:
            raw_content = p.read_text(encoding="utf-8", errors="replace")
            content = extract_windowed_context(raw_content, f_list)
            findings_summary = "\n".join(
                f"- Finding [{f.id}] [{f.severity}] Rule '{f.rule}' (line {f.line}): {f.message}"
                for f in f_list
            )
            ctx.append(
                f"### Target File: {rel_file}\nVulnerabilities to remediate:\n{findings_summary}\n\n"
                f"File context:\n```\n{content}\n```"
            )

    user_prompt = (
        "\n\n".join(ctx)
        + "\n\nCRITICAL: Provide clear, working remediations for all target files with actionable vulnerabilities. Do NOT add uninstalled packages."
    )
    if generate_regression_test:
        user_prompt += (
            "\nAdditionally, add ONE new regression test file for the fix, with a new name such as "
            "tests/test_fix_x.py or tests/fix_x.test.js, in exactly this format:\n"
            "NEW FILE: <relative_path>\n<<<<<<< CONTENT\n<whole file>\n>>>>>>> END\n")
    if feedback:
        user_prompt += f"\n\nPREVIOUS ATTEMPT REVIEWER FEEDBACK (you MUST fix these specific issues):\n{feedback}"

    raw = await llm.complete(SYS, user_prompt)
    diff_part, _, why = raw.partition("---EXPLANATION---")
    why = why.strip()
    new_test = NEW_FILE.search(diff_part) if generate_regression_test else None
    diff_part = NEW_FILE.sub("", diff_part)

    # Strategy 1: SEARCH/REPLACE blocks applied directly inside workdir
    if "<<<<<<< SEARCH" in diff_part:
        modified = apply_search_replace_blocks(workdir, diff_part, files=files, allowed=allowed)
        if modified:
            c, git_diff = await run_cmd(["git", "diff"], cwd=workdir)
            if c == 0 and git_diff.strip():
                return True, why + await _add_test(workdir, new_test), ""

        return False, "", BAD_EDIT

    # Strategy 2: Git text edits within this batch.
    diff, extracted_why = extract_diff(NEW_FILE.sub("", raw))
    why = why or extracted_why
    code, out = await patches.apply_checked(workdir, diff, allowed=allowed)
    if code == 0:
        return True, why + await _add_test(workdir, new_test), ""
    return False, diff, out


async def _flagged(name, content) -> bool:
    """Scan a proposed test on its own: a finding in it would count as a new problem and sink the fix."""
    with tempfile.TemporaryDirectory(prefix="conduit-test-") as folder:
        root = Path(folder).resolve()
        (root / name).write_bytes(content.encode())
        return bool((await scanner.scan(root)).findings)


async def _add_test(workdir, match) -> str:
    """Create the proposed regression test. A bad proposal is dropped; the fix still stands."""
    if not match:
        return ""
    name, content = match[1].strip(), match[2] + "\n"
    try:
        path = (await patches.manifest(workdir)).new_test(name)
        if len(content) > 20000:
            raise ValueError("Test too large")
        if await _flagged(path.name, content):
            return "\n\nThe proposed regression test had a security finding of its own and was left out."
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(content.encode())
        if not await patches.track_new(workdir, [name]):
            path.unlink()
            raise ValueError("Cannot track test")
        return f"\n\nAdded regression test {name}."
    except (ValueError, OSError):
        return "\n\nThe proposed regression test was not a valid new test file and was left out."


async def _collect_file_changes(workdir: Path, rel_files: list[str]) -> list[FileChange]:
    """Capture exact before (HEAD) and after (in-place workdir) file contents for UI display."""
    changes: list[FileChange] = []
    files = await patches.manifest(workdir)
    for rel in rel_files:
        target = files.path(rel)
        c_before, before_txt = await run_cmd(["git", "show", f"HEAD:{rel}"], cwd=workdir)
        # Match Path.read_text newline handling in the display model only.
        before = before_txt.replace("\r\n", "\n") if c_before == 0 else ""
        after = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        changes.append(FileChange(file=rel, before=before, after=after))
    return changes


def _is_test(name: str) -> bool:
    path = "/" + name.lower()
    return any(marker in path for marker in ("/test/", "/tests/", ".test.", ".spec.", "/test_", "_test."))


NOTHING_TO_PATCH = "Nothing here that CONDUIT can fix"
# Semgrep only accepts a CSRF package here, and the Coder may not add packages. Asking anyway produced fake middleware.
NEEDS_PACKAGE = "express-check-csurf-middleware-usage"


def why_manual(finding: Finding) -> str:
    """Why no patch from CONDUIT can clear this finding, or "" if one can."""
    if _is_test(finding.file):
        return "existing tests are read-only"
    if finding.rule.endswith(NEEDS_PACKAGE):
        return "check by hand whether it needs a CSRF package; CONDUIT does not add packages"
    return ""


async def patch(
    workdir: Path,
    scan: ScanResult,
    feedback: str | None = None,
    generate_regression_test: bool = False,
) -> Patch:
    # Prioritize application source code files over test harness files
    SEV = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
    src_findings = [f for f in scan.findings if not why_manual(f)]
    src_findings.sort(key=lambda f: SEV.get(f.severity.lower(), 1), reverse=True)
    targets = src_findings[:config.MAX_FINDINGS_PER_RUN]
    skipped = list(dict.fromkeys(f"{f.file} ({why_manual(f)})" for f in scan.findings if why_manual(f)))
    if not targets:
        return Patch(status="failed", note=f"{NOTHING_TO_PATCH}. {len(scan.findings)} finding(s) need a manual check: "
                                           + "; ".join(skipped[:5]))
    by_file: dict[str, list[Finding]] = {}
    for f in targets:
        by_file.setdefault(f.file, []).append(f)

    explanations: list[str] = []
    last_diff = ""
    last_err = ""
    code, initial_diff = await run_cmd(["git", "diff", "--no-ext-diff"], cwd=workdir)
    if code != 0:
        return Patch(status="failed", note="Cannot establish initial candidate")
    try:
        need_test = generate_regression_test
        batches = [(name, rows[i:i + 5]) for name, rows in by_file.items() for i in range(0, len(rows), 5)]
        for name, batch in batches:
            code, pre_batch_diff = await run_cmd(["git", "diff", "--no-ext-diff"], cwd=workdir)
            if code != 0:
                return Patch(status="failed", note="Cannot establish batch checkpoint")
            ok, payload, err = await _patch_batch(
                workdir,
                batch,
                feedback=feedback,
                generate_regression_test=need_test,
            )
            if ok:
                code, batch_diff = await run_cmd(["git", "diff"], cwd=workdir)
                if code != 0:
                    raise ValueError("Cannot read candidate")
                missing = _find_uninstalled_npm_imports(await patches.manifest(workdir), batch_diff)
                if missing:
                    ok, payload, err = False, batch_diff, (
                        f"Do NOT import uninstalled npm package(s): {', '.join(missing)}. "
                        "Use only Node built-ins or packages in package.json.")
            if ok:
                need_test = False
                if payload:
                    explanations.append(payload)
            else:
                last_diff = payload
                last_err = err
                skipped.append(f"{name} ({err.strip()[:160] or 'no usable edit'})")
                # Roll back only this file while keeping prior valid edits
                if not await patches.restore(workdir, pre_batch_diff):
                    return Patch(status="failed", note="Batch recovery rejected")
    except llm.LLMUnavailable:
        if not await patches.restore(workdir, initial_diff):
            return Patch(status="failed", note="Recovery rejected")
        return Patch(status="unavailable", note="Model unavailable")
    except Exception:
        await patches.restore(workdir, initial_diff)
        return Patch(status="failed", note="Generation failed")

    c_diff, combined_diff = await run_cmd(["git", "diff"], cwd=workdir)
    if c_diff != 0 or not combined_diff.strip():
        await patches.restore(workdir, initial_diff)
        return Patch(status="failed", diff=last_diff, note=f"No usable edit: {last_err[:300]}")

    if patches.suppresses(combined_diff):
        await patches.restore(workdir, initial_diff)
        return Patch(status="failed", note="Do NOT silence the scanner with comments or ignore files. Fix the code.")

    # Verify patch reverses cleanly back to HEAD while keeping real-time edits on disk in workdir
    code, out = await patches.apply_checked(workdir, combined_diff, reverse_check=True)
    if code == 0:
        rel_files = (await patches.manifest(workdir)).targets(combined_diff)
        changes = await _collect_file_changes(workdir, rel_files)
        if skipped:
            explanations.append("Not fixed: " + "; ".join(skipped))
        return Patch(status="ok", diff=combined_diff, explanation="\n\n".join(explanations), changes=changes,
                     model=llm.last_model)

    await patches.restore(workdir, initial_diff)
    return Patch(status="failed", diff=combined_diff, note=f"Generated diff does not apply: {out[-300:]}")
