import asyncio, base64, inspect, os, re, shutil, stat, tempfile, time
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from app import config
from app.agents import attacker, coder, reviewer, scanner, tester
from app.models.schemas import ALLOWED, TERMINAL, PatchAttempt, Review, Run, RunCreate, RunState, ScanResult, StageEvent, TestReport
from app.security.validation import validate_ref
from app.services.events import event_bus
from app.services.github import GitHub, GitHubError
from app.services.proc import run_cmd
from app.services.store import MemoryStore
from app.services import local_commit, patches, team

KEEP = ".keep"  # marks a workspace the user chose to keep; outlives the in-memory run list
FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "vulnerable_app"
DEMO_URL = "https://github.com/conduit-demo/vulnerable-fixture"


class InvalidTransition(Exception): pass
class PolicyError(Exception):
    def __init__(self, status: int, msg: str): self.status, self.msg = status, msg


def _proven(review: Review | None, checks) -> bool:
    """Reviewer approved, the patch is intact, a real test suite ran and nothing new failed."""
    names = [c.name for c in checks]
    return bool(review and review.status == "ok" and review.verdict == "approved"
                and names.count("patch integrity") == 1
                and all(c.status == "passed" and (c.exit_code == 0 or (c.exit_code == 1 and c.known_failures > 0))
                        for c in checks)
                and any(name.split(" (")[0] in {"pytest", "npm test", "go test", "cargo test", "mvn test"}
                        for name in names))


def compute_verdict(review: Review | None, tests: TestReport | None) -> bool:
    """An approved review cannot override missing or failed execution evidence."""
    return bool(tests and not tests.remaining_findings and _proven(review, tests.checks)
                and [c.name for c in tests.checks].count("security rescan") == 1)


def compute_partial(review: Review | None, tests: TestReport | None) -> bool:
    """Some findings are gone and none are new, but the rescan is not clean. Never the same as verified."""
    return bool(tests and tests.partial and tests.remaining_findings
                and _proven(review, [c for c in tests.checks if c.name != "security rescan"]))


def fixed_findings(run: Run):
    left = Counter((f.file, f.rule) for f in (run.tests.remaining_findings if run.tests else []))
    fixed = []
    for f in run.scan.findings if run.scan else []:
        if left[f.file, f.rule]:
            left[f.file, f.rule] -= 1
        else:
            fixed.append(f)
    return fixed


def _auth_env(token: str):
    if not token:
        return {}
    b = base64.b64encode(f"x-access-token:{token}".encode()).decode()  # via env: not visible in argv
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader", "GIT_CONFIG_VALUE_0": f"Authorization: Basic {b}"}


class Pipeline:
    async def clone(self, run: Run, dest: Path, token: str = ""):
        if run.demo:
            shutil.copytree(FIXTURE, dest)
            for a in (["init", "-q", "-b", "main"], ["add", "."], ["-c", "user.name=c", "-c", "user.email=c@c", "commit", "-qm", "fixture"]):
                await run_cmd(["git", *a], cwd=dest)
            return
        if not config.REMOTE_RUNS_RELEASED:
            raise PermissionError("Remote runs are on security hold")
        args = ["git", "clone", "--no-tags", "--config", "core.hooksPath="]
        if config.SHALLOW_CLONE:
            args += ["--depth", "1"]
        if run.ref:
            args += ["--branch", run.ref]
        code, out = await run_cmd(args + ["--", run.repo_url, str(dest)], env=_auth_env(token))
        if code != 0:
            raise RuntimeError(f"clone failed: {out[-250:].strip()}")

    async def head_sha(self, work: Path) -> str:
        return (await run_cmd(["git", "rev-parse", "HEAD"], cwd=work))[1].strip()

    async def commit_push(self, work: Path, branch: str, msg: str, token: str, url: str, *, reviewed: Run):
        # Resolve once and use the exact object ID throughout, even if HEAD moves.
        commit = await self.head_sha(work)
        if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit):
            raise PolicyError(409, "Missing candidate commit")
        if not reviewed.patch or url != reviewed.repo_url:
            raise PolicyError(409, "Missing reviewed repository or patch")
        paths = await patches.candidate_paths(work, reviewed.patch.diff, committed=commit != reviewed.base_sha)
        if not paths:
            raise PolicyError(409, "Unsafe or changed candidate paths")
        if commit == reviewed.base_sha:
            code, _ = await run_cmd(["git", "--literal-pathspecs", "-c", "user.name=CONDUIT", "-c",
                                     "user.email=conduit@users.noreply.github.com",
                                     "commit", "--only", "-m", msg, "--", *paths], cwd=work)
            if code:
                raise PolicyError(409, "Cannot reconstruct candidate")
            commit = await self.head_sha(work)
        elif commit != reviewed.commit_sha:
            raise PolicyError(409, "Candidate commit changed")
        if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit):
            raise PolicyError(409, "Invalid commit")
        code, parents = await run_cmd(["git", "show", "-s", "--format=%P", commit], cwd=work)
        if code or parents.strip() != reviewed.base_sha:
            raise PolicyError(409, "Commit base changed")
        code, diff = await run_cmd(["git", "diff", reviewed.base_sha, commit, "--"], cwd=work)
        if (code or not reviewed.patch or diff != reviewed.patch.diff or len(diff) >= 5_000_000
                or team.digest(reviewed) != reviewed.artifact_digest):
            raise PolicyError(409, "Candidate diff changed")
        if reviewed.policy.get("repository_id") and commit != reviewed.commit_sha:
            raise PolicyError(409, "Reconstructed commit requires a new review")
        code, _ = await run_cmd(["git", "push", "--", url, f"{commit}:refs/heads/{branch}"],
                                cwd=work, env=_auth_env(token))
        if code != 0:
            raise PolicyError(502, "Push requires reconciliation")

    async def apply(self, work: Path, diff: str) -> bool:
        return (await patches.apply_checked(work, diff))[0] == 0

    scan = staticmethod(scanner.scan)
    patch = staticmethod(coder.patch)
    review = staticmethod(reviewer.review)
    test = staticmethod(tester.run_tests)
    attack = staticmethod(attacker.prepare)
    replay = staticmethod(attacker.replay)


def changed_files(diff: str) -> list[str]:
    files = []
    for l in diff.splitlines():
        if l.startswith("+++ b/"):
            files.append(l[6:].strip())
        elif l.startswith("+++ ") and not l.startswith("+++ /dev/null"):
            p = l[4:].strip()
            files.append(p[2:] if p.startswith("b/") else p)
    return list(dict.fromkeys(files))


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        return bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    except OSError:
        return False


def _rmtree(path: Path) -> None:
    """Remove a workspace tree, clearing read-only flags without following symlinks or junctions."""
    def _on_error(func, p, exc_info):
        try:
            target = Path(p)
            if _is_reparse_or_symlink(target):
                return
            st = os.lstat(p)
            os.chmod(p, st.st_mode | stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    try:
        if _is_reparse_or_symlink(path) or not path.exists():
            return
        shutil.rmtree(path, onerror=_on_error)
    except Exception:
        pass


def cleanup_workspaces(
    workspace_dir: Path | None = None,
    ttl_hours: int | None = None,
    max_count: int | None = None,
    protected_prefixes: Iterable[str] | None = None,
) -> int:
    """Prune expired or excess cloned workspaces from disk to bound storage growth."""
    root = workspace_dir or config.WORKSPACE_DIR
    if not root.exists():
        return 0
    ttl = config.WORKSPACE_TTL_HOURS if ttl_hours is None else ttl_hours
    cap = config.WORKSPACE_MAX_COUNT if max_count is None else max_count
    prefixes = {p[:8] for p in (protected_prefixes or ()) if p}
    now = time.time()

    def _mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    dirs = [d for d in root.iterdir() if d.is_dir() and not _is_reparse_or_symlink(d) and not (d / KEEP).exists()]
    if prefixes:
        dirs = [d for d in dirs if not ("_" in d.name and d.name.rsplit("_", 1)[-1] in prefixes)]
    dirs.sort(key=_mtime, reverse=True)
    removed = 0
    for idx, d in enumerate(dirs):
        age_hours = (now - _mtime(d)) / 3600.0
        if (ttl > 0 and age_hours > ttl) or (cap > 0 and idx >= cap):
            _rmtree(d)
            if not d.exists():
                removed += 1
    return removed


def _accepts_extra_args(fn, min_positional: int) -> bool:
    try:
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        return len(params) > min_positional or any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
    except (TypeError, ValueError):
        return False


class Orchestrator:
    def __init__(self, pipeline=None, gh=GitHub, store=None, queue=None):
        self.store, self.queue = store or MemoryStore(), queue
        self.runs: dict[str, Run] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self._tokens: dict[str, str] = {}  # never serialized
        self.pipe, self.gh = pipeline or Pipeline(), gh
        self._one = asyncio.Lock()  # one run at a time; others wait as queued

    def create(self, req: RunCreate, user_id="local", demo=False, token="") -> Run:
        run = Run(
            target_id=req.target_id,
            repo_url=DEMO_URL if demo else req.repo_url,
            ref=req.ref,
            user_id=user_id,
            demo=demo,
            max_attempts=config.MAX_ATTEMPTS,
            generate_regression_test=req.generate_regression_test,
            policy={"auto_pr": bool(config.AUTO_PUBLISH_RELEASED and req.auto_pr and not demo), "actions": []},
        )
        run.history.append(StageEvent(state=RunState.queued, at=datetime.now(timezone.utc)))
        self.runs[run.id], self._tokens[run.id] = run, token
        return run

    async def start(self, run: Run, token: str = ""):
        try:
            if not await self.store.reserve(run, max(1, config.MAX_ACTIVE_RUNS_PER_USER)):
                raise PolicyError(429, "Concurrent run limit reached")
        except BaseException:
            self.runs.pop(run.id, None)
            self._tokens.pop(run.id, None)
            raise
        event_bus.publish(run)
        if self.queue is not None:  # tokens cross Redis only encrypted
            from app.security import crypto
            try:
                job = await self.queue.enqueue_job("execute_run", run.id, crypto.encrypt(token) if token else "")
                if job is None:
                    raise RuntimeError("Queue refused job")
            except Exception:
                failed = run.model_copy(deep=True)
                failed.error = "Queue admission failed"
                self.transition(failed, RunState.failed, failed.error)
                await self.store.fail_queued(failed)
                self.runs.pop(run.id, None)
                self._tokens.pop(run.id, None)
                raise PolicyError(503, "Run dispatch unavailable") from None
            self._tokens.pop(run.id, None)  # the queue job carries its own encrypted copy
        else:
            self.tasks[run.id] = asyncio.create_task(self._alone(run))

    async def _alone(self, run: Run):
        try:
            async with self._one:
                await self._execute(run)
        except asyncio.CancelledError:  # cancelled while still waiting for its turn
            await self._fail(run, "cancelled", RunState.cancelled)
        finally:
            self._tokens.pop(run.id, None)

    async def load(self, run_id: str):
        return await self.store.get(run_id) or self.runs.get(run_id)

    async def list_runs(self, user_id: str, limit: int = 30) -> list[Run]:
        if hasattr(self.store, "list_runs"):
            return await self.store.list_runs(user_id, limit=limit)
        rows = [r for r in self.runs.values() if r.user_id == user_id]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return rows[:limit]

    async def count_active(self, user_id: str) -> int:
        if hasattr(self.store, "count_active"):
            return await self.store.count_active(user_id)
        return sum(1 for r in self.runs.values() if r.user_id == user_id and r.state not in TERMINAL)

    def transition(self, run: Run, new: RunState, note: str = ""):
        if new not in ALLOWED[run.state]:
            raise InvalidTransition(f"{run.state.value} -> {new.value}")
        run.state = new
        run.history.append(StageEvent(state=new, at=datetime.now(timezone.utc), note=note))

    async def _go(self, run: Run, new: RunState, note: str = ""):
        if new not in TERMINAL and await self.store.is_cancelled(run.id):
            raise team.RunCancelled()
        previous = run.state
        # A previous completed stage must never authorize replay of in-flight work.
        run.policy.pop("candidate_checkpoint", None)
        run.policy.pop("scan_checkpoint", None)
        run.policy.pop("local_commit", None)
        self.transition(run, new, note)
        try:
            await self.store.save(run)
        except Exception:
            run.state = previous
            run.history.pop()
            raise
        if new in TERMINAL or new == RunState.awaiting_approval:
            team.say(run, "Result", f"{new.value}. {note}")
        event_bus.publish(run)

    async def _fail(self, run: Run, msg: str, state=RunState.failed):
        if run.state not in TERMINAL:
            run.verified = run.partial = False
            run.error = msg
            await self._go(run, state, msg)

    async def _execute(self, run: Run, *, resume=False):
        # Persistent workspace directory for in-place cloning and inspection
        if not resume:
            try:
                protected = {rid[:8] for rid in await self.store.protected_run_ids()}
            except Exception:
                protected = None
            if protected is not None:
                cleanup_workspaces(protected_prefixes=protected)
        safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", run.repo_url.rstrip("/").split("/")[-1])
        repo_workspace = config.WORKSPACE_DIR / f"{safe_name}_{run.id[:8]}"
        repo_workspace.mkdir(parents=True, exist_ok=True)
        work = repo_workspace / "repo"

        try:
            effective_token = self._tokens.get(run.id, "")
            async def clone():
                if resume:
                    _, stage = await team.resume_boundary(run, work, self.pipe)
                    return stage
                if run.state == RunState.queued:
                    await self._go(run, RunState.cloning)
                elif run.state != RunState.cloning:
                    raise InvalidTransition("unclaimed job")
                await self.pipe.clone(run, work, effective_token)
                run.base_sha = await self.pipe.head_sha(work)
                run.local_path = str(work.resolve())

                await self._go(run, RunState.scanning)
                return "inventory"

            active_scan = None
            attempt_rec = None
            last_good_diff = ""
            restore_checkpoint = False
            feedback = None
            best = None  # the best partial fix so far

            async def settle(otherwise):
                """Out of attempts: keep the best partial fix if there is one, else end as asked."""
                if best is None or not await patches.restore(work, best.patch.diff):
                    return await otherwise
                otherwise.close()
                run.patch, run.review, run.tests, run.attacks = best.patch, best.review, best.tests, best.attacks
                run.files, run.attempts, run.partial = best.files, best.attempts, True
                run.artifact_digest = team.digest(run)
                return None

            if not 1 <= run.max_attempts <= 12:
                return await self._fail(run, "Invalid attempt limit")

            def review_record():
                return PatchAttempt(
                    attempt=run.attempts, diff=run.patch.diff, explanation=run.patch.explanation,
                    files=list(run.files), changes=list(run.patch.changes),
                    review_verdict=run.review.verdict, review_summary=run.review.summary,
                )

            if resume and run.policy.get("candidate_checkpoint"):
                previous = run.policy.get("last_good_attempt")
                if previous is not None and run.state != RunState.testing:
                    record = next(item for item in run.patch_history if item.attempt == previous)
                    if not record.diff or previous >= run.attempts:
                        raise ValueError("Invalid retry checkpoint")
                    last_good_diff = record.diff
                    if not run.tests or not run.tests.remaining_findings:
                        raise ValueError("Retry findings unavailable")
                    active_scan = ScanResult(status="ok", findings=run.tests.remaining_findings)
                if run.state == RunState.reviewing:
                    if not run.review or run.review.status != "ok" or not run.review.approved:
                        raise ValueError("Missing approved review")
                    attempt_rec = review_record()

            async def patch():
                nonlocal active_scan, feedback, restore_checkpoint
                if active_scan is None:
                    active_scan = run.scan
                attempt = run.attempts + 1
                if attempt > 1 and restore_checkpoint and (work / ".git").exists():
                    if not await patches.restore(work, last_good_diff):
                        return await self._fail(run, "Patch restore failed")
                run.attempts = attempt
                await self._go(run, RunState.patching, f"iteration {attempt}/{run.max_attempts} ({len(active_scan.findings)} finding(s))")
                if run.attacks is None and hasattr(self.pipe, "attack"):
                    # Before the Coder starts: the original code is still in place and no fix exists to fit it to.
                    run.attacks = await self.pipe.attack(work, run.scan)
                    team.say(run, "Attacker", run.attacks.note)
                    await self.store.save(run)
                    event_bus.publish(run)
                for item in run.attacks.attacks if run.attacks else []:
                    item.after = None
                if _accepts_extra_args(self.pipe.patch, 3):
                    run.patch = await self.pipe.patch(work, active_scan, feedback, run.generate_regression_test)
                else:
                    run.patch = await self.pipe.patch(work, active_scan, feedback)
                if run.patch.status == "unavailable":
                    return await settle(self._fail(run, f"Patch {run.patch.status}: {run.patch.note}"))
                if run.patch.status != "ok":
                    restore_checkpoint = True
                    feedback = run.patch.note or "Previous patch failed to apply cleanly; regenerate a minimal valid patch."
                    run.patch_history.append(PatchAttempt(attempt=attempt, diff="", explanation=feedback))
                    if run.patch.note.startswith(coder.NOTHING_TO_PATCH):
                        return await settle(self._go(run, RunState.completed, run.patch.note))
                    if attempt == run.max_attempts:
                        return await settle(self._fail(run, f"Patch {run.patch.status}: {run.patch.note}"))
                    return "patch"
                run.files = changed_files(run.patch.diff)
                run.artifact_digest = team.digest(run)
                if not run.artifact_digest:
                    return await self._fail(run, "Empty patch")

                await team.save_candidate(run, work, self.store, "patch")
                return "review"

            async def review():
                nonlocal attempt_rec, feedback, restore_checkpoint
                attempt = run.attempts
                await self._go(run, RunState.reviewing)
                if _accepts_extra_args(self.pipe.review, 2):
                    run.review = await self.pipe.review(run.scan, run.patch, work)
                else:
                    run.review = await self.pipe.review(run.scan, run.patch)
                if run.review.status != "ok":
                    return await settle(self._fail(run, f"Review {run.review.status}: {run.review.summary}"))

                attempt_rec = review_record()

                if run.review.verdict == "rejected":
                    run.patch_history.append(attempt_rec)
                    return await settle(self._go(run, RunState.rejected, "Reviewer rejected the patch"))
                if run.review.verdict == "changes_requested":
                    run.patch_history.append(attempt_rec)
                    restore_checkpoint = True
                    feedback = "; ".join(run.review.issues) or run.review.summary
                    if attempt == run.max_attempts:
                        return await settle(
                            self._go(run, RunState.completed, "Changes still requested at retry limit; not verified"))
                    return "patch"

                if run.review.approved:
                    await team.save_candidate(run, work, self.store, "review")
                return "test"

            async def test():
                nonlocal active_scan, last_good_diff, restore_checkpoint, feedback, best
                attempt = run.attempts
                await self._go(run, RunState.testing)
                if _accepts_extra_args(self.pipe.test, 2):
                    run.tests = await self.pipe.test(work, run.patch.diff, run.scan.findings)
                else:
                    run.tests = await self.pipe.test(work, run.patch.diff)
                if run.attacks and run.attacks.attacks and not any(
                        c.name == "patch integrity" and c.status != "passed" for c in run.tests.checks):
                    check = await self.pipe.replay(work, run.attacks, run.tests.remaining_findings)
                    if check:
                        run.tests.checks.append(check)
                passed = compute_verdict(run.review, run.tests)
                attempt_rec.tests_passed = passed
                run.patch_history.append(attempt_rec)
                if passed:
                    await team.save_candidate(run, work, self.store, "test")
                    return None

                stuck = False
                if compute_partial(run.review, run.tests):
                    stuck = best is not None and len(run.tests.remaining_findings) >= len(best.tests.remaining_findings)
                    if not stuck:
                        best = run.model_copy(deep=True)

                failed_checks = [c for c in run.tests.checks if c.status == "failed"]
                only_rescan_failed = (
                    bool(failed_checks)
                    and all(c.name == "security rescan" for c in failed_checks)
                    and bool(run.tests.remaining_findings)
                )
                if only_rescan_failed:
                    # Preserve working fixes in workdir and redirect back to Coder for remaining repo vulnerabilities
                    last_good_diff = run.patch.diff
                    if run.demo and hasattr(self.store, "claim_stale"):
                        run.policy["last_good_attempt"] = attempt
                    restore_checkpoint = False
                    active_scan = ScanResult(status="ok", findings=run.tests.remaining_findings)
                    remaining_desc = "\n".join(
                        f"- [{f.severity}] {f.file}:{f.line} ({f.rule}): {f.message}"
                        for f in run.tests.remaining_findings[:10]
                    )
                    feedback = (
                        "Previous fixes compiled and passed unit tests, but Tester's Semgrep rescan found remaining "
                        f"vulnerabilities across the repository ({len(run.tests.remaining_findings)} total). "
                        "Fix all remaining vulnerabilities without breaking existing functionality:\n"
                        + remaining_desc
                    )
                else:
                    restore_checkpoint = True
                    feedback = "\n".join(f"{c.name} {c.status}: {c.output[-1500:]}" for c in failed_checks)

                if not feedback or stuck or attempt == run.max_attempts:
                    missing = "; ".join(f"{c.name} unavailable ({c.output})"
                                        for c in run.tests.checks if c.status == "unavailable")
                    return await settle(self._go(run, RunState.completed,
                                                 f"Not verified: {missing}" if missing else "Not verified"))
                return "patch"

            await team.execute(run, work, self.pipe, self.store, clone=clone, patch=patch,
                               review=review, test=test, resume=resume)
            if run.state in TERMINAL:
                return
            if run.scan.status != "ok":
                return await self._fail(run, f"Scan {run.scan.status}: {run.scan.note}")
            if not run.scan.findings:
                return await self._go(run, RunState.completed, "No repository findings to patch"
                                      + (f". This is not a clean result: {run.scan.note}" if run.scan.note else ""))
            if await self.store.is_cancelled(run.id):
                raise team.RunCancelled()
            if not (compute_partial if run.partial else compute_verdict)(run.review, run.tests):
                return await self._fail(run, "Graph stopped without verification")

            # In-place remediation: Create dedicated branch and commit fixes locally
            branch_name = f"conduit/fix-{run.id[:8]}"
            commit_msg = (
                f"fix: automated security remediation by CONDUIT\n\n"
                f"Remediated {len(fixed_findings(run))} of {len(run.scan.findings)} vulnerability finding(s)."
            )
            if run.demo and run.policy.get("candidate_checkpoint"):
                if not run.policy.get("local_commit"):
                    paths = await patches.candidate_paths(work, run.patch.diff)
                    if not await self.store.heartbeat(run):
                        raise PermissionError("Superseded worker")
                    run.policy["local_commit"] = await local_commit.prepare(
                        work, run, branch_name, paths, commit_msg)
                    await team.save_candidate(run, work, self.store, "test")
                run.commit_sha = await local_commit.finish(work, run, branch_name, self.store)
                run.branch = branch_name
            elif (work / ".git").exists():
                paths = await patches.candidate_paths(work, run.patch.diff)
                if not paths:
                    run.verified = False
                    return await self._fail(run, "Candidate changed after testing")
                if hasattr(self.store, "heartbeat") and not await self.store.heartbeat(run):
                    raise PermissionError("Worker no longer owns this run")
                if await self.store.is_cancelled(run.id):
                    raise team.RunCancelled()
                if (await run_cmd(["git", "checkout", "-B", branch_name], cwd=work))[0] != 0:
                    run.verified = False
                    return await self._fail(run, "Could not create candidate branch")
                committed, _ = await run_cmd([
                    "git", "--literal-pathspecs", "-c", "user.name=CONDUIT", "-c", "user.email=conduit@users.noreply.github.com",
                    "commit", "--only", "-m", commit_msg, "--", *paths
                ], cwd=work)
                if committed != 0:
                    run.verified = False
                    return await self._fail(run, "Could not commit candidate")

                c_sha, sha_out = await run_cmd(["git", "rev-parse", "HEAD"], cwd=work)
                if c_sha or not sha_out.strip():
                    return await self._fail(run, "Cannot establish candidate identity")
                run.branch = branch_name
                run.commit_sha = sha_out.strip()
            else:
                run.branch = branch_name
                run.commit_sha = run.base_sha or "local"
            run.local_path = str(work.resolve())

            if "repository_id" in run.policy:
                run.artifact_digest = team.digest(run)
            run.verified = not run.partial
            await self._go(run, RunState.awaiting_approval,
                           f"Partially fixed, not verified: {len(run.tests.remaining_findings)} finding(s) remain"
                           if run.partial else "Verified; ready to raise Pull Request")

            if run.verified and config.AUTO_PUBLISH_RELEASED and run.policy["auto_pr"] and not run.demo and not run.target_id:
                latest = await self.store.get(run.id)
                if not latest or not latest.policy.get("auto_pr") or await self.store.is_cancelled(run.id):
                    return
                run.policy["actions"].append("auto-publish attempted under pre-authorized policy")
                try:
                    await self.publish(run, effective_token, action="pr", automatic=True)
                except PolicyError as e:
                    current = await self.store.get(run.id)
                    if current and current.policy.get("delivery_intent") and not run.policy.get("delivery_intent"):
                        return
                    run.error = e.msg
                    await self.store.save(run)
                    event_bus.publish(run)
        except (team.RunCancelled, asyncio.CancelledError):
            await self._fail(run, "cancelled", RunState.cancelled)
        except Exception as e:
            await self._fail(run, f"Internal error ({type(e).__name__})")
        finally:
            self._tokens.pop(run.id, None)
            # Preserve workspace on disk for user inspection unless failed and unverified
            if (run.state in (RunState.failed, RunState.cancelled) and not run.verified
                    and not run.policy.get("generation")):
                _rmtree(repo_workspace)
            else:
                run.local_path = str(work.resolve())

    async def reconcile(self, run: Run, token: str):
        """Resolve only an existing, exact delivery intent using provider reads."""
        if not token or run.demo or (self.gh is GitHub and not config.REMOTE_RUNS_RELEASED):
            raise PolicyError(403, "Remote reconciliation unavailable")
        intent = run.policy.get("delivery_intent") or {}
        action, branch = intent.get("action"), intent.get("branch")
        repository = run.policy.get("repository_id")
        if (run.state != RunState.awaiting_approval or not (run.verified or run.partial) or not run.ref
                or action not in {"branch", "pr"} or not isinstance(branch, str)
                or not branch.startswith("conduit/") or branch == run.ref
                or type(repository) is not int or repository <= 0 or not run.commit_sha
                or not run.base_sha or run.base_sha == run.commit_sha
                or not run.artifact_digest or run.artifact_digest != team.digest(run)
                or await self.store.is_cancelled(run.id)):
            raise PolicyError(409, "No matching approved delivery")
        owner, repo = run.repo_url.rstrip("/").split("/")[-2:]
        provider = self.gh(token)
        try:
            validate_ref(branch)
            validate_ref(run.ref)
            if run.target_id:
                team.selected(run)
            info = await provider.repo(owner, repo)
            if (info["id"] != repository or info["full_name"].casefold() != f"{owner}/{repo}".casefold()
                    or not info["permissions"]["push"]
                    or await provider.branch_sha(owner, repo, run.ref) != run.base_sha
                    or await provider.branch_sha(owner, repo, branch) != run.commit_sha):
                raise PolicyError(409, "Provider identity or branch changed")
            url = None
            if action == "pr":
                pr = await provider.find_pr(owner, repo, branch, run.ref, repository_id=repository,
                                            base_sha=run.base_sha, candidate=run.commit_sha)
                url = pr["html_url"]
            if run.target_id:
                team.selected(run)
        except (GitHubError, KeyError, ValueError, PermissionError, TypeError, AttributeError):
            raise PolicyError(409, "Delivery remains unresolved") from None
        current = await self.store.get(run.id)
        if (not current or current.state != RunState.awaiting_approval
                or current.user_id != run.user_id or not (current.verified or current.partial)
                or current.artifact_digest != run.artifact_digest or team.digest(current) != run.artifact_digest
                or current.policy.get("delivery_intent") != intent or await self.store.is_cancelled(run.id)):
            raise PolicyError(409, "Delivery claim changed")
        current.branch, current.pr_url, current.error = branch, url, ""
        current.policy["delivery_intent"]["branch_pushed"] = True
        await self._go(current, RunState.completed, "Existing delivery confirmed by provider reads")
        return current

    async def publish(
        self,
        run: Run,
        token: str,
        branch: str | None = None,
        message: str | None = None,
        action: str = "pr",
        automatic: bool = False,
    ) -> dict:
        if automatic and not config.AUTO_PUBLISH_RELEASED:
            raise PolicyError(403, "Automated publication is paused")
        if (run.state != RunState.awaiting_approval or not (run.verified or run.partial) or not run.patch
                or run.policy.get("delivery_intent")
                or not run.artifact_digest or team.digest(run) != run.artifact_digest
                or await self.store.is_cancelled(run.id)):
            raise PolicyError(409, "Run is not verified and awaiting approval")

        # 1. Action: Keep local only
        if action == "local":
            if run.local_path and Path(run.local_path).is_dir():
                (Path(run.local_path).parent / KEEP).touch()
            run.policy["actions"].append(f"changes kept in local workspace at {run.local_path} on branch {run.branch}")
            await self._go(run, RunState.completed, "Changes preserved in local repository workspace")
            return {"status": "saved_locally", "local_path": run.local_path, "branch": run.branch}

        # 2. Action: Discard local changes
        if action == "discard":
            await self.reject(run)
            return {"status": "discarded"}

        # 3. Action: Push branch or Push & Create PR
        if run.demo:
            raise PolicyError(403, "Demo mode performs no GitHub operations. Use 'Keep Local Only' or download the patch.")

        if self.gh is GitHub and not config.REMOTE_RUNS_RELEASED:
            raise PolicyError(403, "Remote delivery is on hold")
        if not token and self.gh is GitHub:
            raise PolicyError(401, "GitHub token required to push branch and raise a Pull Request.")

        o, r = run.repo_url.rstrip("/").split("/")[-2:]
        branch = branch or run.branch or f"conduit/fix-{run.id[:8]}"
        try:
            validate_ref(branch)
        except ValueError:
            raise PolicyError(422, "Invalid branch name")

        gh = self.gh(token)
        info = await gh.repo(o, r)
        repository_id = run.policy.get("repository_id")
        if (type(repository_id) is not int or repository_id <= 0 or info.get("id") != repository_id
                or info.get("full_name", "").casefold() != f"{o}/{r}".casefold() or not run.commit_sha):
            raise PolicyError(409, "Repository identity changed or missing. Start a new run.")
        base = run.ref or info["default_branch"]
        if branch in (info["default_branch"], base) or not branch.startswith("conduit/"):
            raise PolicyError(403, "Refusing to push to a default or base branch; use a conduit/* branch")
        if not info.get("permissions", {}).get("push"):
            raise PolicyError(403, "Your account lacks push permission on this repository")
        if await gh.branch_sha(o, r, base) != run.base_sha:
            raise PolicyError(409, "Base branch changed since the scan. Start a new run.")
        if hasattr(gh, "branch_protection"):
            prot = await gh.branch_protection(o, r, base)
            if prot:
                run.policy["branch_protected"] = True
                run.policy["actions"].append(f"detected branch protection on {base}; publishing via {branch}")

        # An existing workspace must contain the pinned commit. A fresh clone must match the original base.
        work = Path(run.local_path) if run.local_path and Path(run.local_path).exists() else None
        need_cleanup = False
        try:
            if not work:
                work = Path(tempfile.mkdtemp(prefix="conduit-pub-")) / "repo"
                need_cleanup = True
                await self.pipe.clone(run, work, token)
                if await self.pipe.head_sha(work) != run.base_sha or not await self.pipe.apply(work, run.patch.diff):
                    raise PolicyError(409, "Patch or base changed")
            msg = message or f"fix: automated security remediation by CONDUIT"
            if run.target_id:
                team.selected(run)
            if await self.store.is_cancelled(run.id):
                raise PolicyError(409, "Run cancelled")
            kwargs = {"reviewed": run} if "reviewed" in inspect.signature(self.pipe.commit_push).parameters else {}
            if not await self.store.claim_delivery(run, action, branch, automatic):
                raise PolicyError(409, "Delivery already claimed or approval revoked")
            await self.pipe.commit_push(work, branch, msg, token, run.repo_url, **kwargs)
            if (await gh.branch_sha(o, r, branch) != run.commit_sha
                    or await gh.branch_sha(o, r, base) != run.base_sha):
                raise PolicyError(409, "Provider branch requires reconciliation")
            run.branch = branch
            run.policy["delivery_intent"]["branch_pushed"] = True
            await self.store.save(run)

            if action == "branch":
                run.policy["actions"].append(f"pushed branch {branch} to remote origin")
                await self._go(run, RunState.completed, f"Pushed branch {branch} to remote")
                return {"pushed": True, "branch": branch}

            # Action: PR
            body = "\n".join([
                "### Automated Security Remediation by CONDUIT",
                "",
                *(["**Partially fixed. This is not a verified fix.** Findings that remain:", "",
                   *(f"- `{f.severity.upper()}` {f.rule} in `{f.file}:{f.line}`" for f in run.tests.remaining_findings),
                   ""] if run.partial else []),
                f"**Branch**: `{branch}`",
                "",
                "#### Identified Findings Remediated:",
                *(f"- `{f.severity.upper()}` {f.rule} in `{f.file}:{f.line}`: {f.message}" for f in fixed_findings(run)),
                "",
                f"**Reviewer Audit**: {run.review.verdict if run.review else 'approved'}",
                "",
                "#### Test Suite Verification:",
                *(f"- {c.name}: `{c.status}`" for c in (run.tests.checks if run.tests else [])),
                *attacker.pr_lines(run.attacks),
            ])
            current = await self.store.get(run.id)
            if (not current or await self.store.is_cancelled(run.id)
                    or (automatic and not current.policy.get("auto_pr"))):
                raise PolicyError(409, "Branch pushed but PR permission was revoked")
            if run.target_id:
                team.selected(run)
            pr = await gh.create_pr(o, r, branch, base, message or "Security remediation (CONDUIT)", body,
                                    repository_id=repository_id, base_sha=run.base_sha, candidate=run.commit_sha,
                                    **({"draft": True} if run.partial else {}))
            run.pr_url = pr["html_url"]
            run.policy["actions"].append(f"pushed {branch}, opened PR")
            await self._go(run, RunState.completed, "Pull request created")
            return {"pr_url": run.pr_url, "branch": branch}
        except PolicyError:
            raise
        except Exception as e:
            raise PolicyError(502, f"Commit or pull request failed ({type(e).__name__})")
        finally:
            if need_cleanup and work:
                _rmtree(work.parent)

    async def reject(self, run: Run):
        if run.state != RunState.awaiting_approval or run.policy.get("delivery_intent"):
            raise PolicyError(409, "Nothing to reject")
        work = Path(run.local_path) if run.local_path else None
        # Without its own .git, Git would walk up and act on whatever repository contains the folder.
        if work and (work / ".git").exists():
            commands = [["git", "checkout", run.ref or "main"]]
            if run.branch:
                commands.append(["git", "branch", "-D", run.branch])
            for command in commands:
                if (await run_cmd(command, cwd=work))[0] != 0:
                    raise PolicyError(409, "Could not discard the local changes")
        await self._go(run, RunState.rejected, "Rejected by user")

    async def cancel(self, run_id: str) -> bool:
        if self.queue is not None:
            return await self.store.request_cancel(run_id)
        t = self.tasks.get(run_id)
        if t and not t.done():
            t.cancel()
            return True
        return False

    def report(self, run: Run) -> dict:
        return {
            "run_id": run.id,
            "repo_url": run.repo_url,
            "base_sha": run.base_sha,
            "state": run.state,
            "verified": run.verified,
            "partial": run.partial,
            "limitations": [run.scan.note] if run.scan and run.scan.note else [],
            "models": {"coder": run.patch.model if run.patch else "", "reviewer": run.review.model if run.review else ""},
            "attempts": run.attempts,
            "files": run.files,
            "local_path": run.local_path,
            "branch": run.branch,
            "commit_sha": run.commit_sha,
            "findings": run.scan.findings if run.scan else [],
            "diff": run.patch.diff if run.patch else "",
            "rationale": run.patch.explanation if run.patch else "",
            "review": run.review,
            "tests": run.tests,
            "attacks": run.attacks,
            "history": run.history,
            "policy": run.policy,
            "error": run.error,
            "pr_url": run.pr_url,
            "demo": run.demo,
        }


orchestrator = Orchestrator()
