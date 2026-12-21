"""Independent release checks. No deployment, migrations or provider writes."""
from collections import Counter
from typing import Literal

from pydantic import Field

from .contracts import Id, Record
from .evidence import Digest


REQUIRED = frozenset({
    "pushkar", "yash", "soham", "sukant", "legacy_parity", "memory_shutdown",
    "queue_restart", "postgres_upgrade_restore", "rollback", "version_skew",
    "labels", "authorization", "isolated_runner", "redaction", "delivery_reconciliation",
    "A1", "A3", "A9", "A10", "A14", "A15", "A16",
})


class Evidence(Record):
    name: Id
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    artifact: Digest
    result: Literal["passed", "failed", "untested", "skipped"]
    environment: Literal["fixture", "integrated"]


class Outcome(Record):
    finding: Id
    expected_finding: bool
    detected: bool
    expected_fixed: bool
    verified: bool
    regression: bool
    attempts: int = Field(ge=0)
    elapsed_ms: int = Field(ge=0)


def metrics(rows: tuple[Outcome, ...]):
    counts = Counter((o.expected_finding, o.detected) for o in rows)
    tp, fp = counts[True, True], counts[False, True]
    tn, fn = counts[False, False], counts[True, False]
    return dict(tp=tp, fp=fp, tn=tn, fn=fn,
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None,
                verified_share=sum(o.verified and o.expected_finding for o in rows) / (tp + fn)
                if tp + fn else None,
                regressions=sum(o.regression for o in rows),
                attempts=sum(o.attempts for o in rows), elapsed_ms=sum(o.elapsed_ms for o in rows))


def blockers(revision: str, manifest: tuple[Evidence, ...], outcomes: tuple[Outcome, ...],
             effects: tuple[str, ...], unreadable: int) -> list[str]:
    """Inputs must come from reviewed, revision-bound release records."""
    counts = Counter(row.name for row in manifest)
    issues = {key for key in REQUIRED if counts[key] != 1}
    for row in manifest:
        if (row.name not in REQUIRED or row.revision != revision or row.result != "passed"
                or row.environment != "integrated"):
            issues.add(row.name)
    if not outcomes or len(set(o.finding for o in outcomes)) != len(outcomes):
        issues.add("labels")
    if any(o.verified and not (o.expected_fixed and o.expected_finding and o.detected) for o in outcomes):
        issues.add("false_verification")
    if any(o.regression for o in outcomes):
        issues.add("regression")
    if not effects or any(not key.strip() for key in effects) or len(set(effects)) != len(effects):
        issues.add("delivery_reconciliation")
    if type(unreadable) is not int or unreadable != 0:
        issues.add("unreadable_history")
    return sorted(issues)


PARITY = {
    "empty": ("clone", "scan", "completed"),
    "unavailable": ("clone", "scan", "failed"),
    "reject": ("clone", "scan", "patch", "review", "rejected"),
    "approve": ("clone", "scan", "patch", "review", "test", "awaiting_approval"),
}


async def legacy_traces():
    from tests.test_conduit import APPROVE, Fake, OKS, Review, ScanResult, chk, go

    names = {"cloning": "clone", "scanning": "scan", "patching": "patch",
             "reviewing": "review", "testing": "test"}
    for case, expected in PARITY.items():
        scan = ScanResult(status="ok", findings=[]) if case == "empty" else OKS
        if case == "unavailable":
            scan = ScanResult(status="unavailable")
        review = Review(status="ok", approved=False) if case == "reject" else APPROVE
        run = await go(Fake(review, chk("passed"), scan=scan))
        states = [event.state.value for event in run.history[1:]]
        if tuple(names.get(s, s) for s in states) != expected:
            raise RuntimeError(f"legacy parity mismatch {case}")
        print("legacy parity passed", case)


def legacy():
    """Run only in a fresh interpreter from pushkar/. Never load the local .env."""
    import asyncio
    import os
    from pathlib import Path
    import sys
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    import pytest

    root = Path(__file__).resolve().parents[1]
    backend = root.parent / "orchestr"
    if "app.config" in sys.modules:
        raise RuntimeError("fresh interpreter required")
    sys.path.insert(0, str(backend))
    with TemporaryDirectory(dir=root) as directory:
        original = Path.exists
        def isolated(path):
            return False if path == backend / ".env" else original(path)
        env = {k: v for k, v in os.environ.items()
               if k.upper() in {"PATH", "SYSTEMROOT", "TEMP", "TMP", "WINDIR", "COMSPEC"}}
        env.update(WORKSPACE_DIR=directory, ALLOW_DOCKER_TESTS="false", ALLOW_HOST_TESTS="false")
        with patch.dict(os.environ, env, clear=True):
            with patch.object(Path, "exists", isolated):
                from app import config
            if config.USE_QUEUE or config.WORKSPACE_DIR != Path(directory):
                raise RuntimeError("unexpected backend configuration")
            paths = [str(backend / "tests" / f"test_{name}.py") for name in ("conduit", "store", "v2")]
            code = pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short", *paths])
            from app.main import app, lifespan

            async def shutdown():
                async with lifespan(app):
                    pass

            asyncio.run(legacy_traces())
            try:
                asyncio.run(shutdown())
            except Exception as exc:
                print("A16 memory lifecycle failed", type(exc).__name__)
                return int(code) or 1
            print("A16 memory lifecycle passed")
            return int(code)


if __name__ == "__main__":
    raise SystemExit(legacy())
