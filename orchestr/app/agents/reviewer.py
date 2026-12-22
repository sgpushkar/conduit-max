import json
from pathlib import Path
from app.models.schemas import Patch, Review, ScanResult
from app.services import llm
from app.security.disclosure import restricted_source

ALLOWED_VERDICTS = {"approved", "changes_requested", "rejected"}

SYS = (
    llm.UNTRUSTED
    + ' You are an independent reviewer. Decide if the diff fixes the findings without unrelated changes '
    'or regressions. Be skeptical. Reply with JSON only: '
    '{"verdict": "approved"|"changes_requested"|"rejected", "issues": [str], "summary": str}'
)


def _changed_file_excerpts(workdir: Path | None, diff: str, max_chars: int = 4000) -> str:
    if not workdir or not workdir.exists():
        return ""
    files: list[str] = []
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            files.append(line[6:].strip())
    excerpts: list[str] = []
    root = workdir.resolve()
    used = 0
    for rel in dict.fromkeys(files):
        p = (root / rel).resolve()
        if restricted_source(p):
            raise llm.LLMUnavailable("Sensitive source excluded from model context")
        if root in p.parents and p.is_file():
            snippet = p.read_text(encoding="utf-8", errors="replace")[:1500]
            block = f"FILE {rel}:\n{snippet}"
            if used + len(block) > max_chars:
                break
            excerpts.append(block)
            used += len(block)
    return "\n\n".join(excerpts)


async def review(scan: ScanResult, patch: Patch, workdir: Path | None = None) -> Review:
    try:
        findings_txt = "\n".join(
            f"{f.id} [{f.severity}] {f.rule} {f.file}:{f.line} {f.message}"
            for f in scan.findings
        )
        prompt = "FINDINGS:\n" + findings_txt + "\n\nDIFF:\n" + patch.diff
        excerpts = _changed_file_excerpts(workdir, patch.diff)
        if excerpts:
            prompt += "\n\nTARGET FILE CONTEXT:\n" + excerpts
        raw = await llm.complete(SYS, prompt)
        d = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
        verdict = d.get("verdict")
        if verdict not in ALLOWED_VERDICTS:
            return Review(status="failed", summary=f"Invalid reviewer verdict: {verdict!r}")
        return Review(
            status="ok",
            verdict=verdict,
            issues=list(d.get("issues", [])),
            summary=str(d.get("summary", "")),
        )
    except llm.LLMUnavailable as e:
        return Review(status="unavailable", summary=str(e))
    except Exception as e:
        return Review(status="failed", summary=f"Review could not be completed: {type(e).__name__}")
