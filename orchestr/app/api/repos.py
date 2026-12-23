import re
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from app import config
from app.security.sessions import Session, current
from app.services.github import GitHub, GitHubError
from app.services.orchestrator import DEMO_URL, orchestrator
from app.security.validation import validate_repo_url

router = APIRouter(prefix="/api/repositories", tags=["repositories"])
NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


async def get_local_workspaces(owner: str) -> list[dict]:
    """Discovery uses owned history, never an enumeration of other users' checkouts."""
    workspaces = []
    root = config.WORKSPACE_DIR.resolve()
    for run in await orchestrator.list_runs(owner, limit=30):
        if run.user_id != owner or not run.local_path or run.target_id:
            continue
        repo = Path(run.local_path).resolve()
        if repo.parent.parent != root or not repo.is_dir() or repo.name != "repo":
            continue
        if not repo.parent.name.endswith("_" + run.id[:8]):
            continue
        workspaces.append(dict(full_name=f"local/{repo.parent.name}", html_url=run.repo_url,
                               description="Your retained run workspace", language="Local",
                               default_branch=run.ref or "main", private=True, updated_at="On Disk",
                               source="workspace", local_path=str(repo)))
    return workspaces


@router.get("")
async def repositories(page: int = 1, q: str = "", s: Session = Depends(current)):
    results = []
    
    # 1. GitHub Repositories (if token available)
    if config.REMOTE_RUNS_RELEASED and s.token:
        try:
            rows = await GitHub(s.token).repos(max(page, 1))
            keep = ("full_name", "html_url", "description", "language", "default_branch", "private", "updated_at")
            for r in rows:
                item = {k: r.get(k) for k in keep}
                item["source"] = "github"
                results.append(item)
        except GitHubError:
            pass
            
    # 2. Local Workspaces on Disk
    if s.user_id and not s.demo and s.token:
        results.extend(await get_local_workspaces(s.user_id))
    
    # 3. Curated Security Testbeds / Benchmarks
    if config.REMOTE_RUNS_RELEASED:
        curated = [
            {
                "full_name": "sgpushkar/Vulnerability-repo_test",
                "html_url": "https://github.com/sgpushkar/Vulnerability-repo_test",
                "description": "Benchmark Node/Express security testbed (Path Traversal, Eval, NoSQLi)",
                "language": "JavaScript",
                "default_branch": "main",
                "private": False,
                "updated_at": "Benchmark",
                "source": "benchmark",
            },
            {
                "full_name": "OWASP/NodeGoat",
                "html_url": "https://github.com/OWASP/NodeGoat",
                "description": "OWASP NodeGoat security testbed project (Top 10 vulnerabilities)",
                "language": "JavaScript",
                "default_branch": "master",
                "private": False,
                "updated_at": "Benchmark",
                "source": "benchmark",
            },
            {
                "full_name": "pallets/flask",
                "html_url": "https://github.com/pallets/flask",
                "description": "The Python micro framework for building web applications",
                "language": "Python",
                "default_branch": "main",
                "private": False,
                "updated_at": "Popular",
                "source": "benchmark",
            },
            {
                "full_name": "gin-gonic/gin",
                "html_url": "https://github.com/gin-gonic/gin",
                "description": "Gin HTTP web framework written in Go",
                "language": "Go",
                "default_branch": "master",
                "private": False,
                "updated_at": "Popular",
                "source": "benchmark",
            },
        ]
        results.extend(curated)
    
    if not config.REMOTE_RUNS_RELEASED or (s.demo and not results):
        results.append({
            "full_name": "conduit-demo/vulnerable-fixture",
            "html_url": DEMO_URL,
            "description": "Local fixture repository",
            "language": "Python",
            "default_branch": "main",
            "private": False,
            "updated_at": None,
            "source": "benchmark",
        })

    if q:
        query = q.lower()
        return [
            r for r in results
            if query in r.get("full_name", "").lower()
            or query in (r.get("description") or "").lower()
            or query in (r.get("language") or "").lower()
        ]
    return results


@router.get("/branches-by-url")
async def branches_by_url(repo_url: str, s: Session = Depends(current)):
    if repo_url in ("", "local://fixture"):
        return ["main"]
    try:
        validated = validate_repo_url(repo_url)
    except ValueError:
        raise HTTPException(422, "Invalid repository URL") from None
    owner, repo = validated.split("/")[-2:]
    return await branches(owner, repo, s)


@router.get("/{owner}/{repo}/branches")
async def branches(owner: str, repo: str, s: Session = Depends(current)):
    if (not NAME.fullmatch(owner) or not NAME.fullmatch(repo)
            or owner in (".", "..") or repo in (".", "..")):
        raise HTTPException(422, "Invalid repository name")
    if s.demo or f"https://github.com/{owner}/{repo}" == DEMO_URL:
        return ["main"]
    if not config.REMOTE_RUNS_RELEASED:
        raise HTTPException(403, "Remote branch discovery is paused")
    if not s.token:  # a guest lookup would spend this server's own GitHub allowance
        raise HTTPException(403, "Sign in with GitHub to list branches")
    try:
        return [b["name"] for b in await GitHub(s.token).branches(owner, repo)]
    except GitHubError:
        raise HTTPException(404, "Repository not found or not accessible") from None
