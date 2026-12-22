import json
import shutil
import sys
from pathlib import Path
from app import config
from app.models.schemas import Finding, ScanResult
from app.services.proc import run_cmd

SEV = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}


def _resolve_semgrep() -> str | None:
    """Locate semgrep on PATH or next to the active Python interpreter (.venv/Scripts)."""
    found = shutil.which("semgrep")
    if found:
        return found
    exe_dir = Path(sys.executable).resolve().parent
    for name in ("semgrep.exe", "semgrep", "pysemgrep.exe", "pysemgrep"):
        candidate = exe_dir / name
        if candidate.is_file():
            return str(candidate)
    return None


def parse_semgrep(raw: str) -> list[Finding]:
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1:
        data = json.loads(raw[start:end+1])
    else:
        data = json.loads(raw)
    out = []
    for i, r in enumerate(data.get("results", [])):
        x = r.get("extra", {})
        out.append(Finding(id=f"F{i+1}", rule=r.get("check_id", "unknown"),
                           severity=SEV.get(x.get("severity", ""), "info"),
                           file=r.get("path", "").replace("\\", "/"),  # Git names use "/"; Windows Semgrep does not
                           line=r.get("start", {}).get("line", 0), message=x.get("message", ""),
                           evidence=(x.get("lines") or "")[:500]))
    return out


async def scan(workdir: Path, run=None) -> ScanResult:
    semgrep_bin = _resolve_semgrep()
    if not semgrep_bin:
        return ScanResult(status="unavailable", note="semgrep is not installed; no scan was performed")
    cfg = config.SEMGREP_CONFIG or "p/default"
    # Ignore nosemgrep comments: a patch must not be able to silence a finding.
    cmd = [semgrep_bin, "--config", cfg, "--json", "--quiet", "--disable-nosem", "--jobs", "2"]
    if cfg != "auto":
        cmd.append("--metrics=off")
    cmd.append(".")
    code, out = await run_cmd(cmd, cwd=workdir)
    if code is None:
        return ScanResult(status="unavailable", note="semgrep is not installed; no scan was performed")
    if code != 0:
        return ScanResult(status="failed", note="Scan did not finish successfully")
    try:
        parsed = json.loads(out[out.index("{"):out.rindex("}") + 1])
        errors = parsed.get("errors") or []
        # An error about one file is a gap to report. Anything else means the scan itself broke.
        if not isinstance(parsed.get("results"), list) or not all(e.get("path") for e in errors):
            return ScanResult(status="failed", note="Incomplete scanner results")
        unparsed = sorted({e["path"].replace("\\", "/") for e in errors})
        note = f"{len(unparsed)} file(s) could not be fully read: {', '.join(unparsed[:5])}" if unparsed else ""
        return ScanResult(status="ok", findings=parse_semgrep(out), unparsed=unparsed, note=note)
    except Exception:
        return ScanResult(status="failed", note="Unreadable scanner output")
