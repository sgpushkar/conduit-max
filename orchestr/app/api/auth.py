import base64, hashlib, secrets
from urllib.parse import urlencode
import httpx
from app.security.egress import provider_request
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from app import config
from app.security.sessions import (
    COOKIE,
    Session,
    csrf,
    current,
    delete_session,
    consume_oauth,
    finish_oauth,
    new_session,
    save_session,
    set_cookie,
)
from app.services.github import GitHub, GitHubError

router = APIRouter(tags=["auth"])


@router.get("/auth/github/login")
async def login(request: Request):
    if not config.GITHUB_CONFIGURED:
        accept = request.headers.get("accept", "")
        if "text/html" in accept:
            return RedirectResponse(f"{config.FRONTEND_URL}?auth_error=oauth_not_configured")
        raise HTTPException(503, "GitHub OAuth is not configured. Use demo mode.")
    sid, s = new_session()
    s.oauth_state, s.verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    await save_session(sid, s)
    ch = base64.urlsafe_b64encode(hashlib.sha256(s.verifier.encode()).digest()).rstrip(b"=").decode()
    q = urlencode({"client_id": config.GITHUB_CLIENT_ID, "redirect_uri": config.OAUTH_REDIRECT_URI, "scope": "repo read:user",
                   "state": s.oauth_state, "code_challenge": ch, "code_challenge_method": "S256"})
    resp = RedirectResponse(f"https://github.com/login/oauth/authorize?{q}")
    set_cookie(resp, sid)
    return resp


@router.get("/auth/github/callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    sid = request.cookies.get(COOKIE, "")
    claim = await consume_oauth(sid, state)
    if not claim:
        raise HTTPException(400, "Invalid OAuth state")
    pending, verifier = claim
    if error or not code:
        await finish_oauth(sid, pending)
        return RedirectResponse(f"{config.FRONTEND_URL}?auth_error=access_denied")
    try:
        r = await provider_request("github.com", "POST", "/login/oauth/access_token", headers={"Accept": "application/json"},
                         data={"client_id": config.GITHUB_CLIENT_ID, "client_secret": config.GITHUB_CLIENT_SECRET, "code": code,
                               "redirect_uri": config.OAUTH_REDIRECT_URI, "code_verifier": verifier})
        tok = r.json().get("access_token") if r.status_code == 200 else None
        if not isinstance(tok, str) or not tok:
            raise HTTPException(400, "GitHub sign-in failed")
        me = await GitHub(tok).me()
        if not isinstance(me, dict) or not me.get("id") or not me.get("login"):
            raise ValueError("Invalid provider identity")
    except (ValueError, AttributeError, TimeoutError, httpx.HTTPError, GitHubError):
        raise HTTPException(502, "GitHub sign-in unavailable") from None
    finally:
        active = await finish_oauth(sid, pending)
    if not active:
        raise HTTPException(400, "Sign-in expired or revoked")
    sid, s = new_session()
    s.token, s.login, s.user_id, s.verifier = tok, me["login"], str(me["id"]), ""
    s.avatar_url = me.get("avatar_url", "")
    await save_session(sid, s)
    response = RedirectResponse(config.FRONTEND_URL)
    set_cookie(response, sid)
    return response


from pydantic import BaseModel
from fastapi.responses import JSONResponse


def own_page(request: Request):
    """Sign-in has no CSRF token yet. Browsers name the calling site, so refuse any other one."""
    origin = request.headers.get("origin")
    if origin and origin not in config.CORS_ORIGINS and origin.partition("://")[2] != request.headers.get("host"):
        raise HTTPException(403, "Sign in from the CONDUIT page")


class TokenLogin(BaseModel):
    token: str


@router.post("/auth/token", dependencies=[Depends(own_page)])
async def token_login(body: TokenLogin):
    tok = body.token.strip()
    if not tok:
        raise HTTPException(400, "Token is required")
    try:
        user_info = await GitHub(tok).me()
    except Exception:
        raise HTTPException(401, "Invalid GitHub token or missing permissions")
    
    sid, s = new_session()
    s.token = tok
    s.login = user_info.get("login", "github-user")
    s.user_id = str(user_info.get("id", "user"))
    s.avatar_url = user_info.get("avatar_url", "")
    s.demo = False
    await save_session(sid, s)

    resp = JSONResponse({"login": s.login, "user_id": s.user_id, "avatar_url": s.avatar_url, "demo": False, "csrf": s.csrf, "has_token": True})
    set_cookie(resp, sid)
    return resp


@router.post("/auth/guest", dependencies=[Depends(own_page)])
async def guest_login():
    sid, s = new_session()
    s.login = "Workspace Analyst"
    s.user_id = f"analyst_{secrets.token_hex(8)}"
    s.demo = False
    s.token = ""
    await save_session(sid, s)
    resp = JSONResponse({"login": s.login, "user_id": s.user_id, "demo": False, "csrf": s.csrf, "has_token": False})
    set_cookie(resp, sid)
    return resp


@router.post("/auth/demo", dependencies=[Depends(own_page)])
async def demo(request: Request):
    if config.GITHUB_CONFIGURED:
        raise HTTPException(403, "Demo mode is disabled when GitHub OAuth is configured")
    sid, s = new_session()
    s.login, s.user_id, s.demo = "demo-user (local demo, not a GitHub account)", f"demo:{secrets.token_hex(16)}", True
    await save_session(sid, s)
    resp = JSONResponse({"demo": True})
    set_cookie(resp, sid)
    return resp


@router.post("/auth/logout")
async def logout(request: Request, s: Session = Depends(csrf)):
    await delete_session(request.cookies.get(COOKIE, ""))
    return {"ok": True}


@router.get("/api/me")
async def me(s: Session = Depends(current)):
    return {"login": s.login, "user_id": s.user_id, "avatar_url": s.avatar_url, "demo": s.demo, "has_token": bool(s.token), "csrf": s.csrf}


@router.get("/api/auth-config")
async def auth_config():
    return {
        "github_configured": config.GITHUB_CONFIGURED,
        "pat_supported": True,
        "direct_scan": config.REMOTE_RUNS_RELEASED,
        "auto_publish": config.AUTO_PUBLISH_RELEASED,
        "demo_available": not config.GITHUB_CONFIGURED,
        "server_token_configured": False,
    }
