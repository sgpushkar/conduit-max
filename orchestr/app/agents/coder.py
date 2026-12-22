import json
import re
import sys
from pathlib import Path
from app import config
from app.models.schemas import FileChange, Finding, Patch, ScanResult
from app.services import llm
from app.services.proc import run_cmd

NODE_BUILTINS = set(getattr(sys, "stdlib_module_names", set())) | {
    "assert", "buffer", "child_process", "cluster", "console", "constants", "crypto", "dgram",
    "dns", "domain", "events", "fs", "http", "http2", "https", "module", "net", "os", "path",
    "perf_hooks", "process", "punycode", "querystring", "readline", "repl", "stream", "string_decoder",
    "timers", "tls", "tty", "url", "util", "v8", "vm", "worker_threads", "zlib",
}


def _declared_npm_packages(workdir: Path) -> set[str]:
    pkgs: set[str] = set()
    for pjson in [workdir / "package.json", *[d / "package.json" for d in workdir.iterdir() if d.is_dir() and d.name not in ("node_modules", ".git")]]:
        if pjson.is_file():
            try:
                data = json.loads(pjson.read_text(encoding="utf-8", errors="replace"))
                for sec in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                    pkgs.update((data.get(sec) or {}).keys())
            except Exception:
                pass
    return pkgs


def _find_uninstalled_npm_imports(workdir: Path, diff: str) -> list[str]:
    if not any((workdir / sub).is_file() or (workdir / sub / "package.json").is_file() for sub in ["package.json", *[d.name for d in workdir.iterdir() if d.is_dir()]]):
        return []
    declared = _declared_npm_packages(workdir)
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
    "After all file modifications, write a line '---EXPLANATION---' followed by a concise explanation of the security remediation."
)


def _safe_target_path(workdir: Path, file_rel: str) -> Path | None:
    """Resolve a relative path inside workdir and reject traversal outside it."""
    root = workdir.resolve()
    rel = file_rel.strip().strip("`").strip("'").strip('"').strip()
    if not rel:
        return None
    candidate = (root / rel).resolve()
    if root in candidate.parents and candidate.is_file():
        return candidate
    if not Path(rel).is_absolute():
        matches = [p.resolve() for p in workdir.glob(f"**/{Path(rel).name}") if p.is_file()]
        for m in matches:
            if root in m.parents:
                return m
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
        snippet = "\n".join(f"{i}: {lines[i - 1]}" for i in range(start, end + 1))
        chunks.append(f"--- Lines {start}-{end} of {total} ---\n{snippet}")
    joined = "\n\n".join(chunks)
    return joined[:max_chars]


def apply_search_replace_blocks(workdir: Path, text: str) -> list[Path]:
    """Applies SEARCH/REPLACE blocks to files in workdir with exact and whitespace-tolerant matching."""
    pattern = r"(?:FILE|File):\s*([^\n\r]+)[\r\n]+<<<<<<< SEARCH[\r\n]+([\s\S]*?)[\r\n]+=======[\r\n]+([\s\S]*?)[\r\n]+>>>>>>> REPLACE"
    blocks = re.findall(pattern, text)
    if not blocks:
        return []

    modified: list[Path] = []
    for file_rel, search_block, replace_block in blocks:
        f_path = _safe_target_path(workdir, file_rel)
        if f_path and f_path.is_file():
            content = f_path.read_text(encoding="utf-8", errors="replace")
            norm_content = content.replace("\r\n", "\n")
            norm_search = search_block.replace("\r\n", "\n").strip("\n")
            norm_replace = replace_block.replace("\r\n", "\n").strip("\n")

            if norm_search in norm_content:
                new_content = norm_content.replace(norm_search, norm_replace, 1)
                f_path.write_text(new_content, encoding="utf-8")
                modified.append(f_path)
            else:
                # Whitespace-tolerant match
                search_lines = [l.strip() for l in norm_search.splitlines() if l.strip()]
                content_lines = norm_content.splitlines()
                match_start = -1
                for i in range(len(content_lines) - len(search_lines) + 1):
                    if all(content_lines[i + j].strip() == search_lines[j] for j in range(len(search_lines))):
                        match_start = i
                        break
                if match_start != -1:
                    new_lines = content_lines[:match_start] + norm_replace.splitlines() + content_lines[match_start + len(search_lines):]
                    f_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
                    modified.append(f_path)
    return modified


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

    ctx = []
    for rel_file, f_list in files_to_findings.items():
        p = workdir / rel_file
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
        user_prompt += "\nAdditionally, include a targeted unit/regression test verifying the security fix if tests exist in the repository."
    if feedback:
        user_prompt += f"\n\nPREVIOUS ATTEMPT REVIEWER FEEDBACK (you MUST fix these specific issues):\n{feedback}"

    raw = await llm.complete(SYS, user_prompt)
    diff_part, _, why = raw.partition("---EXPLANATION---")
    why = why.strip()

    # Strategy 1: SEARCH/REPLACE blocks applied directly inside workdir
    if "<<<<<<< SEARCH" in diff_part:
        modified = apply_search_replace_blocks(workdir, diff_part)
        if modified:
            c, git_diff = await run_cmd(["git", "diff"], cwd=workdir)
            if c == 0 and git_diff.strip():
                return True, why, ""

    # Strategy 2: Standard or fuzzy unified diff applied in-place
    diff, extracted_why = extract_diff(raw)
    why = why or extracted_why
    patch_file = workdir / ".conduit.patch"
    patch_file.write_text(diff, encoding="utf-8")
    code, out = await run_cmd(["git", "apply", "--recount", "--ignore-whitespace", ".conduit.patch"], cwd=workdir)
    patch_file.unlink(missing_ok=True)
    if code == 0:
        return True, why, ""
    return False, diff, out


async def _collect_file_changes(workdir: Path, rel_files: list[str]) -> list[FileChange]:
    """Capture exact before (HEAD) and after (in-place workdir) file contents for UI display."""
    changes: list[FileChange] = []
    root = workdir.resolve()
    for rel in rel_files:
        target = (root / rel).resolve()
        if root not in target.parents:
            continue
        c_before, before_txt = await run_cmd(["git", "show", f"HEAD:{rel}"], cwd=workdir)
        # Match Path.read_text newline handling in the display model only.
        before = before_txt.replace("\r\n", "\n") if c_before == 0 else ""
        after = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        changes.append(FileChange(file=rel, before=before, after=after))
    return changes


async def patch(
    workdir: Path,
    scan: ScanResult,
    feedback: str | None = None,
    generate_regression_test: bool = False,
) -> Patch:
    # Prioritize application source code files over test harness files
    def is_test(fpath: str) -> bool:
        low = fpath.lower().replace("\\", "/")
        return any(x in low for x in ("/test/", "/tests/", ".test.", ".spec.", "_test.", "security-tests"))

    SEV = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
    src_findings = [f for f in scan.findings if not is_test(f.file)]
    test_findings = [f for f in scan.findings if is_test(f.file)]
    src_findings.sort(key=lambda f: SEV.get(f.severity.lower(), 1), reverse=True)
    test_findings.sort(key=lambda f: SEV.get(f.severity.lower(), 1), reverse=True)
    targets = (src_findings + test_findings)[:config.MAX_FINDINGS_PER_RUN]
    if not targets:
        return Patch(status="failed", note="No actionable target findings to patch")

    explanations: list[str] = []
    last_diff = ""
    last_err = ""
    batch_size = 5
    _, initial_diff = await run_cmd(["git", "diff"], cwd=workdir)
    try:
        for i in range(0, len(targets), batch_size):
            batch = targets[i:i + batch_size]
            _, pre_batch_diff = await run_cmd(["git", "diff"], cwd=workdir)
            ok, payload, err = await _patch_batch(
                workdir,
                batch,
                feedback=feedback if i == 0 else None,
                generate_regression_test=generate_regression_test and i == 0,
            )
            if ok:
                if payload:
                    explanations.append(payload)
            else:
                last_diff = payload
                last_err = err
                # Roll back only the failed batch while keeping prior valid edits
                await run_cmd(["git", "checkout", "--", "."], cwd=workdir)
                if pre_batch_diff.strip():
                    pf = workdir / ".conduit.pre.patch"
                    pf.write_text(pre_batch_diff, encoding="utf-8")
                    await run_cmd(["git", "apply", "--recount", "--ignore-whitespace", ".conduit.pre.patch"], cwd=workdir)
                    pf.unlink(missing_ok=True)
                if i == 0 and not pre_batch_diff.strip():
                    return Patch(status="failed", diff=last_diff, note=f"Generated diff does not apply: {last_err[-300:]}")
    except llm.LLMUnavailable as e:
        await run_cmd(["git", "checkout", "--", "."], cwd=workdir)
        return Patch(status="unavailable", note=str(e))
    except Exception as e:
        await run_cmd(["git", "checkout", "--", "."], cwd=workdir)
        if initial_diff.strip():
            pf = workdir / ".conduit.init.patch"
            pf.write_text(initial_diff, encoding="utf-8")
            await run_cmd(["git", "apply", "--recount", "--ignore-whitespace", ".conduit.init.patch"], cwd=workdir)
            pf.unlink(missing_ok=True)
        return Patch(status="failed", note=f"LLM call failed: {type(e).__name__}: {str(e)[:150]}")

    c_diff, combined_diff = await run_cmd(["git", "diff"], cwd=workdir)
    if c_diff != 0 or not combined_diff.strip():
        await run_cmd(["git", "checkout", "--", "."], cwd=workdir)
        return Patch(status="failed", diff=last_diff, note=f"Generated diff does not apply: {last_err[-300:]}")

    # Reject edits that introduce uninstalled npm packages
    missing_pkgs = _find_uninstalled_npm_imports(workdir, combined_diff)
    if missing_pkgs:
        await run_cmd(["git", "checkout", "--", "."], cwd=workdir)
        if initial_diff.strip():
            pf = workdir / ".conduit.init.patch"
            pf.write_text(initial_diff, encoding="utf-8")
            await run_cmd(["git", "apply", "--recount", "--ignore-whitespace", ".conduit.init.patch"], cwd=workdir)
            pf.unlink(missing_ok=True)
        return Patch(
            status="failed",
            diff=combined_diff,
            note=f"Do NOT import uninstalled npm package(s): {', '.join(missing_pkgs)}. Use only Node built-ins or packages in package.json.",
        )

    # Verify patch reverses cleanly back to HEAD while keeping real-time edits on disk in workdir
    patch_file = workdir / ".conduit.patch"
    patch_file.write_text(combined_diff, encoding="utf-8")
    code, out = await run_cmd(["git", "apply", "--reverse", "--check", "--recount", "--ignore-whitespace", ".conduit.patch"], cwd=workdir)
    patch_file.unlink(missing_ok=True)
    if code == 0:
        c_names, out_names = await run_cmd(["git", "diff", "--name-only"], cwd=workdir)
        rel_files = [l.strip() for l in out_names.splitlines() if l.strip()] if c_names == 0 else []
        changes = await _collect_file_changes(workdir, rel_files)
        return Patch(status="ok", diff=combined_diff, explanation="\n\n".join(explanations), changes=changes)

    await run_cmd(["git", "checkout", "--", "."], cwd=workdir)
    return Patch(status="failed", diff=combined_diff, note=f"Generated diff does not apply: {out[-300:]}")
