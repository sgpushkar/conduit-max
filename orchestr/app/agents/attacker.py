"""Attack the original code, then replay the same attack on the fix.

The model writes the attacks before the Coder starts and only code decides the outcome (services/attack_harness.py).
An attack counts only if it broke the original code. One that did not is dropped and proves nothing either way.
"""
import ast
import json
import re
import shutil
import tempfile
from pathlib import Path

from app import config
from app.agents import tester
from app.agents.coder import extract_windowed_context
from app.models.schemas import Attack, AttackOutcome, AttackReport, CheckResult, Finding, ScanResult
from app.security.disclosure import filtered, restricted_source
from app.services import attack_harness, coderun, llm, patches
from app.services.sandbox import identity

MAX_ATTACKS = 3
SCRIPT = ".conduit-attack.py"
SUITE = "attack", "conduit-python:3.12", f"python {SCRIPT}"  # sandbox/python.Dockerfile
KINDS = {
    "SQL injection": r"(?<!no)sql",
    "Command injection": r"subprocess|os-system|command|shell|os-exec|spawn-process",
    "Path traversal": r"path-traversal|tainted-path|path-join|directory-traversal",
}

SYS = (
    llm.UNTRUSTED + " You write security regression checks for the owner of this code. They run in a sandbox without "
    "internet. For each numbered target write one self-contained Python script that proves whether the reported flaw "
    "can be exploited. Each script defines exactly:\n"
    'PAYLOAD = "..."  # the hostile input, as text\n'
    "def normal():  # returns (True, what_came_back) when ordinary input still gives the right result\n"
    "def attack():  # returns (True, evidence) when the hostile input succeeds, (False, what_came_back) when it does not\n"
    "Rules:\n"
    "- Both functions must call the real code in the target file, by importing it or through the web framework's test "
    "client. Never copy, mock or patch that code.\n"
    "- The working directory is the repository root and it is importable. Set needed environment variables first.\n"
    "- Both functions always return a tuple of (bool, str).\n"
    "- SQL injection: success means that rows come back which the ordinary input does not return.\n"
    "- Command injection: inject echo AT''TACKED and look for ATTACKED in the output. The shell joins the two halves, so "
    "seeing it proves that the command ran and was not just repeated back. End with # to drop the rest of the line.\n"
    "- Path traversal: attack() first writes a file containing a marker just outside the allowed folder, works out the "
    "relative path to it from the folder used in the code, and looks for that marker in the answer. Never guess what an "
    "existing file contains.\n"
    "- Stay harmless: only echo a marker, or read a file you created in a temporary folder. Never delete or change data.\n"
    "- For web routes, look at the status code first. Any 3xx or 4xx answer means the attack was refused: return False. "
    "Read text with get_data(as_text=True), and never assume that the body is JSON.\n"
    "- Do not catch exceptions raised by the application. Use only the standard library and packages the code uses.\n"
    "Reply with nothing but one block per target, in this format:\n"
    "ATTACK <number>: <short title>\n<<<<<<< CODE\n<script>\n>>>>>>> END"
)
BLOCK = re.compile(r"ATTACK (\d+):[ \t]*([^\r\n]*)\r?\n<<<<<<< \w+\r?\n([\s\S]*?)\r?\n>>>>>>> \w+")


def kind_of(rule: str) -> str:
    name = rule.rsplit(".", 1)[-1].lower()
    return next((kind for kind, pattern in KINDS.items() if re.search(pattern, name)), "")


def targets(findings: list[Finding]) -> list[Finding]:
    """One finding per file and kind, Python only."""
    chosen = {}
    for f in findings:
        if f.file.endswith(".py") and not f.manual and kind_of(f.rule):
            chosen.setdefault((f.file, kind_of(f.rule)), f)
    return list(chosen.values())[:MAX_ATTACKS]


def _context(files, chosen: list[Finding]) -> str:
    parts = []
    for number, f in enumerate(chosen, 1):
        source = files.path(f.file).read_text(encoding="utf-8", errors="replace")
        parts.append(f"### Target {number}: {kind_of(f.rule)} in {f.file}, line {f.line}\n{f.message}\n"
                     f"```\n{extract_windowed_context(source, [f])}\n```")
    # How the project starts its app and calls its own code.
    helpers = [n for n in sorted(files.names) if n.endswith(("__init__.py", "conftest.py", "app.py", "database.py", "db.py"))
               or patches.NEW_TEST.fullmatch(n.rsplit("/", 1)[-1]) and n.endswith(".py")]
    parts.append("### Files in the repository\n" + "\n".join(sorted(files.names)[:200]))
    room = 24000
    for name in helpers:
        path = files.path(name)
        text = "" if restricted_source(path) else path.read_text(encoding="utf-8", errors="replace")[:4000]
        if name not in {f.file for f in chosen} and text.strip() and len(text) < room:
            room -= len(text)
            parts.append(f"### Helper: {name}\n```\n{text}\n```")
    return "\n\n".join(parts)


def _parse(raw: str, chosen: list[Finding]) -> list[Attack]:
    found = {}
    for number, title, code in BLOCK.findall(raw):
        index = int(number) - 1
        if not 0 <= index < len(chosen) or index in found or len(code) > 12000:
            continue
        code = re.sub(r"\A```\w*\n|\n```\s*\Z", "", code)
        payload = re.search(r"^PAYLOAD\s*=\s*(.+)$", code, re.M)
        f = chosen[index]
        found[index] = Attack(title=title.strip()[:120] or kind_of(f.rule), kind=kind_of(f.rule), file=f.file,
                              line=f.line, payload=_literal(payload[1]) if payload else "", code=code)
    return [found[i] for i in sorted(found)]


def _literal(source: str) -> str:
    try:
        value = ast.literal_eval(source.strip())
        return value[:300] if isinstance(value, str) else ""
    except (ValueError, SyntaxError):
        return ""  # built at run time


async def _run(work: Path, attacks: list[Attack]) -> tuple[list[AttackOutcome], str]:
    """Run every attack on a copy of the current files. Returns no outcomes and a reason if nothing could run."""
    with tempfile.TemporaryDirectory(prefix="conduit-attack-") as folder:
        copy = Path(folder).resolve() / "source"
        copy.mkdir(mode=0o755)
        await identity(work, copy)
        script, data = copy / SCRIPT, copy / ".conduit-attack.json"
        if script.exists() or data.exists():
            return [], "The repository uses a file name reserved for the attack"
        problem = await coderun.install(copy, "pytest", config.STEP_TIMEOUT) if coderun.ENABLED else ""
        shutil.copyfile(attack_harness.__file__, script)
        data.write_text(json.dumps([{"file": a.file, "code": a.code} for a in attacks]), encoding="utf-8")
        check = await tester._suite(copy, SUITE, [])
        try:
            if check.status != "passed":
                raise ValueError
            rows = json.loads(check.output.strip().splitlines()[-1])
            outcomes = [AttackOutcome.model_validate(row) for row in rows]
            if len(outcomes) != len(attacks):
                raise ValueError
        except (ValueError, IndexError):
            return [], problem or "The sandbox gave no result for the attack"
    for outcome in outcomes:
        outcome.observed = filtered(outcome.observed)[:300]
    return outcomes, ""


async def prepare(work: Path, scan: ScanResult) -> AttackReport:
    """Write attacks and keep those that work on the original code. Never raises: a run can go on without them."""
    chosen = targets(scan.findings)
    if not chosen:
        return AttackReport(status="unavailable", note="No attack available: CONDUIT can attack SQL injection, "
                                                       "command injection and path traversal in Python code")
    try:
        files = await patches.manifest(work)
        chosen = [f for f in chosen if not restricted_source(files.path(f.file))]
        prompt, proven, reasons = _context(files, chosen), {}, {}
        for _ in range(2):
            missing = "".join(f"\n- Target {i}: {reasons[i]}" for i in reasons if i not in proven)
            raw = await llm.complete(SYS, prompt + (f"\n\nThese earlier scripts did not work. Write new ones for these "
                                                    f"targets only:{missing}" if missing else ""))
            wanted = [a for a in _parse(raw, chosen) if _number(a, chosen) not in proven]
            for i in range(1, len(chosen) + 1):
                reasons.setdefault(i, "no usable script")
            if wanted:
                outcomes, problem = await _run(work, wanted)
                if problem:
                    return AttackReport(status="unavailable", note=f"No attack available: {filtered(problem)[:300]}")
                for attack, outcome in zip(wanted, outcomes):
                    number = _number(attack, chosen)
                    reasons[number] = (f"{outcome.observed or 'it did not succeed'}\n```\n{attack.code[:3000]}\n```")
                    if outcome.normal == "works" and outcome.attack == "breached":
                        attack.before = outcome
                        proven[number] = attack
            if len(proven) == len(chosen):
                break
    except llm.LLMUnavailable as error:
        return AttackReport(status="unavailable", note=f"No attack available: {error}")
    except (OSError, ValueError):
        return AttackReport(status="unavailable", note="No attack available: the code could not be prepared")
    return AttackReport(status="ok", attacks=[proven[i] for i in sorted(proven)],
                        note=f"{len(proven)} of {len(chosen)} attack(s) worked on the original code")


def _number(attack: Attack, chosen: list[Finding]) -> int:
    return next(i for i, f in enumerate(chosen, 1) if (f.file, kind_of(f.rule)) == (attack.file, attack.kind))


async def replay(work: Path, report: AttackReport, remaining: list[Finding]) -> CheckResult | None:
    """Run the proven attacks on the patched code. Anything but a clear block with normal use intact is not a pass."""
    try:
        outcomes, problem = await _run(work, report.attacks)
    except (OSError, ValueError):
        outcomes, problem = [], "The patched code could not be copied"
    if problem:
        return CheckResult(name="attack replay", status="unavailable", output=filtered(problem))
    still_open = {(f.file.replace("\\", "/"), kind_of(f.rule)) for f in remaining}
    lines, bad, judged = [], False, 0
    for attack, outcome in zip(report.attacks, outcomes):
        attack.after = outcome
        where = f"{attack.kind} in {attack.file}:{attack.line}"
        if outcome.normal == "broken":
            text, failed = f"normal use no longer works. {outcome.observed}", True
        elif outcome.attack == "blocked":
            text, failed = "blocked. Normal use still works.", False
        elif (attack.file, attack.kind) in still_open:
            continue  # the rescan already reports this one as not fixed
        elif outcome.attack == "breached":
            text, failed = f"the attack still works. {outcome.observed}", True
        else:
            text, failed = f"could not confirm that the attack is blocked. {outcome.observed}", True
        judged += 1
        bad |= failed
        lines.append(f"{where}: {text}")
    if not judged:
        return None
    return CheckResult(name="attack replay", command=SUITE[2], status="failed" if bad else "passed",
                       exit_code=int(bad), output="\n".join(lines))


def pr_lines(report: AttackReport | None) -> list[str]:
    """Outcomes only. A pull request may be public, so it never includes the payload."""
    if not report or not report.attacks:
        return []
    words = {"breached": "still works", "blocked": "blocked", "unknown": "not confirmed"}
    return ["", "#### Attack Replay:", "", "| Attack | Before | After | Normal use after |", "|---|---|---|---|",
            *(f"| {a.kind} in `{a.file}:{a.line}` | worked | {words[a.after.attack] if a.after else 'not run'} "
              f"| {a.after.normal if a.after else 'not run'} |" for a in report.attacks)]
