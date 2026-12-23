from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from app import config
from app.models.schemas import Run, RunCreate, RunState, TERMINAL
from app.security.ratelimit import RateLimiter
from app.security.validation import validate_ref
from app.security.sessions import Session, csrf, current
from app.services.events import event_bus, durable_events
from app.services.github import GitHub, GitHubError
from app.services.orchestrator import DEMO_URL, PolicyError, orchestrator as orch
from app.services import team, reports

router = APIRouter(prefix="/api/runs", tags=["runs"])
run_limiter = RateLimiter(config.RUN_RATE_LIMIT_PER_MINUTE, window_seconds=60)


class Approval(BaseModel):
    confirm: bool = False
    action: Literal["pr", "branch", "local", "discard"] = "pr"
    branch: str | None = None
    message: str | None = None
    token: str | None = None
    commit_sha: str | None = None
    diff_hash: str | None = None
    attempt: int | None = None


def _records(s):
    if s.demo or not s.token:
        return {}
    try:
        return team.servers(s.user_id)
    except PermissionError:
        raise HTTPException(503, "Target records unavailable") from None


@router.get("/targets")
async def targets(s: Session = Depends(current)):
    sample = dict(target_id=team.SAMPLE, label="Sample server (made-up data)", repo_url=DEMO_URL,
                  mode="read_only", status="active", policy_revision=1,
                  allowed_domains=["os_services", "network_ports"], allowed_ports=[], allowed_config_paths=[],
                  last_heartbeat_at=None, token_generation=0)
    checks = {} if s.demo or not s.token else team.server_checks(s.user_id)
    rows = _records(s)
    listed = [dict(sample, target_id=name, repo_url=None,
                   **(dict(label=name, last_heartbeat_at=check.check.taken_at, gaps=check.check.gaps,
                           installed=check.check.deployed and check.check.deployed[0],
                           allowed_domains=sample["allowed_domains"] + ["reverse_proxy"] * bool(check.check.proxies))
                      if isinstance(check, team.ServerCheck) else dict(label=f"{name}: {check}", status="offline")))
              for name, check in checks.items() if not isinstance(rows.get(name), team.Recording)]
    return [sample] + listed + [dict(target_id=r.target_id, label=r.target_id, repo_url=r.repo_url,
                 mode=r.mode, status="active", policy_revision=r.revision,
                 allowed_domains=r.domains, allowed_ports=[], allowed_config_paths=[],
                 last_heartbeat_at=None, token_generation=0)
                for r in rows.values() if isinstance(r, team.Recording)]


def _own_past_run(run, s):
    """The owner may still read a finished run after its server check expires or is replaced. Actions may not use it."""
    return (run.policy.get("server_check") is True and run.user_id == s.user_id == config.OWNER_ID
            and run.state in TERMINAL | {RunState.awaiting_approval})


def _check_target(run, s):
    if run.target_id and not team.is_sample(run):
        row = _records(s).get(run.target_id)
        if not row or row.pin() != run.target_pin or row.repo_url not in (None, run.repo_url):
            raise HTTPException(403, "Target access expired or revoked")


async def _get(run_id: str, s: Session, *, read=False) -> Run:
    r = await orch.load(run_id)
    if not r or r.user_id != s.user_id:
        raise HTTPException(404, "Run not found")
    if not (read and _own_past_run(r, s)):
        _check_target(r, s)
    return r


@router.get("", response_model=list[Run])
async def list_runs(limit: int = 30, s: Session = Depends(current)):
    rows = await orch.list_runs(s.user_id, limit=max(1, min(limit, 100)))
    allowed = _records(s) if any(r.target_id and not team.is_sample(r) for r in rows) else {}
    return [r for r in rows if not r.target_id or team.is_sample(r) or _own_past_run(r, s) or
            (r.target_id in allowed and allowed[r.target_id].pin() == r.target_pin)]


@router.post("", status_code=202, response_model=Run)
async def create_run(req: RunCreate, s: Session = Depends(csrf)):
    guest = s.demo or not s.token
    allowed, retry = await run_limiter.allow("runs:guests" if guest else f"runs:user:{s.user_id}")
    if not allowed:
        raise HTTPException(429, f"Rate limit exceeded. Try again in {retry}s.", headers={"Retry-After": str(retry)})

    record = None
    use_sample = req.target_id == team.SAMPLE and req.repo_url == DEMO_URL
    if req.target_id and not use_sample:
        record = _records(s).get(req.target_id)
        if not record or record.repo_url not in (None, req.repo_url) or req.auto_pr:
            raise HTTPException(403, "Read-only target requires explicit permission and manual delivery")
    fixture = s.demo or req.repo_url == DEMO_URL
    if guest and not fixture:
        raise HTTPException(403, "Guests can run only the bundled fixture")
    if fixture and req.target_id and not use_sample:
        raise HTTPException(403, "Fixture runs cannot inspect targets")
    if not fixture and not config.REMOTE_RUNS_RELEASED:
        raise HTTPException(403, "Remote runs are on security hold. Use the bundled fixture.")
    if req.auto_pr and not config.AUTO_PUBLISH_RELEASED:
        raise HTTPException(403, "Automated publication is paused. Select manual approval.")
    effective_token = "" if fixture else s.token
    if not fixture:
        o, r = req.repo_url.rstrip("/").split("/")[-2:]
        try:
            info = await GitHub(effective_token).repo(o, r)
            if (type(info.get("id")) is not int or info["id"] <= 0
                    or info.get("full_name", "").casefold() != f"{o}/{r}".casefold()):
                raise ValueError("Repository mismatch")
            req.ref = validate_ref(req.ref or info["default_branch"])
            if req.auto_pr and not info.get("permissions", {}).get("push"):
                req.auto_pr = False
        except (GitHubError, ValueError, KeyError, AttributeError, TypeError):
            raise HTTPException(403, "Repository identity unavailable") from None
    run = orch.create(req, s.user_id, fixture, effective_token)
    if not fixture:
        run.policy["repository_id"] = info["id"]
    if record:
        run.target_pin = record.pin()
        run.policy["server_check"] = isinstance(record, team.ServerCheck)
    run.policy["guest"] = guest
    try:
        await orch.start(run, effective_token)
    except PolicyError as exc:
        raise HTTPException(exc.status, exc.msg) from None
    return run


@router.get("/{run_id}", response_model=Run)
async def get_run(run_id: str, s: Session = Depends(current)):
    return await _get(run_id, s, read=True)


@router.get("/{run_id}/events")
async def stream_run_events(run_id: str, request: Request, s: Session = Depends(current)):
    r = await _get(run_id, s)

    async def authorize(snapshot):
        try:
            session = await current(request)
            if session.user_id != s.user_id or snapshot.user_id != s.user_id:
                return False
            _check_target(snapshot, session)
            return True
        except HTTPException:
            return False

    async def _gen():
        if orch.queue is not None:
            async for event in durable_events(orch.store, run_id, authorize,
                                              request.headers.get("last-event-id", "")):
                yield event
            return
        async for payload in event_bus.subscribe(run_id, initial=r):
            if not await authorize(r):
                return
            if payload:
                yield f"event: run\ndata: {payload}\n\n"
            else:
                yield ": keepalive\n\n"

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{run_id}/report")
async def report(run_id: str, version: Literal["legacy", "1.0.0"] = "legacy", s: Session = Depends(current)):
    r = await _get(run_id, s, read=True)
    if r.state not in TERMINAL | {RunState.awaiting_approval}:
        raise HTTPException(409, "Run not finished")
    if version == "1.0.0":
        try:
            return reports.bundle(r)
        except ValueError:
            raise HTTPException(409, "Report history unavailable") from None
    return orch.report(r)


@router.get("/{run_id}/diff")
async def diff(run_id: str, download: bool = False, s: Session = Depends(current)):
    r = await _get(run_id, s, read=True)
    if not r.patch or not r.patch.diff:
        raise HTTPException(404, "No patch")
    if download:
        return Response(r.patch.diff, media_type="text/x-diff", headers={"Content-Disposition": f'attachment; filename="conduit-{r.id[:8]}.patch"'})
    return {"diff": r.patch.diff, "files": r.files, "verified": r.verified}


@router.post("/{run_id}/approve")
@router.post("/{run_id}/approval")
async def approve(run_id: str, body: Approval, s: Session = Depends(csrf)):
    r = await _get(run_id, s)
    if not body.confirm:
        raise HTTPException(422, "Explicit confirmation required")
    if (not r.artifact_digest or body.commit_sha != r.base_sha or body.attempt != r.attempts
            or body.diff_hash != r.artifact_digest or body.diff_hash != team.digest(r)):
        raise HTTPException(409, "Approval does not match the current reviewed artifact")
    token = (body.token or "").strip() or s.token
    if body.action in ("branch", "pr") and not token:
        raise HTTPException(401, "Account credential required")
    try:
        return await orch.publish(r, token, body.branch, body.message, action=body.action)
    except PolicyError as e:
        raise HTTPException(e.status, e.msg)


@router.post("/{run_id}/reconcile", response_model=Run)
async def reconcile(run_id: str, s: Session = Depends(csrf)):
    run = await _get(run_id, s)
    if s.demo or not s.token or not config.REMOTE_RUNS_RELEASED:
        raise HTTPException(403, "Remote reconciliation unavailable")
    try:
        return await orch.reconcile(run, s.token)
    except PolicyError as exc:
        raise HTTPException(exc.status, exc.msg) from None


@router.post("/{run_id}/reject")
async def reject(run_id: str, s: Session = Depends(csrf)):
    try:
        await orch.reject(await _get(run_id, s))
    except PolicyError as e:
        raise HTTPException(e.status, e.msg)
    return {"ok": True}


@router.post("/{run_id}/revoke-automation")
async def revoke(run_id: str, s: Session = Depends(csrf)):
    r = await _get(run_id, s)
    if hasattr(orch.store, "revoke"):
        return await orch.store.revoke(run_id, s.user_id)
    r.policy["auto_pr"] = False
    r.policy["actions"].append("automation revoked by user")
    await orch.store.save(r)
    return r.policy


@router.post("/{run_id}/cancel")
async def cancel(run_id: str, s: Session = Depends(csrf)):
    r = await _get(run_id, s)
    if r.state in TERMINAL:
        raise HTTPException(409, f"Run already {r.state.value}")
    return {"cancelled": await orch.cancel(run_id)}


@router.get("/{run_id}/pull-request")
async def pull_request(run_id: str, s: Session = Depends(current)):
    r = await _get(run_id, s, read=True)
    if not r.pr_url:
        raise HTTPException(404, "No pull request was created")
    return {"pr_url": r.pr_url}
