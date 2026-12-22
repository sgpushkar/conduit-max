import json
import secrets
import time
from threading import Lock
from dataclasses import asdict, dataclass, field
from fastapi import Depends, HTTPException, Request
from app import config
from app.security import crypto


@dataclass
class Session:
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    expires: float = field(default_factory=lambda: time.time() + config.SESSION_TTL)
    oauth_state: str = ""
    verifier: str = ""
    token: str = ""  # GitHub token: server-side only, never sent to the browser
    login: str = ""
    avatar_url: str = ""
    user_id: str = ""
    demo: bool = False


SESSIONS: dict[str, Session] = {}
COOKIE = "conduit_sid"
_REDIS = None
_OAUTH_LOCK = Lock()
_CHANGE_PENDING = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
if ARGV[2] == '' then return redis.call('DEL', KEYS[1]) end
redis.call('SET', KEYS[1], ARGV[2], 'KEEPTTL')
return 1
"""


async def _change_pending(sid, before, after):
    if _REDIS is not None:
        changed = await _REDIS.eval(_CHANGE_PENDING, 1, f"session:{sid}",
                                    _serialize_session(before), _serialize_session(after) if after else "")
        SESSIONS.pop(sid, None)
        return bool(changed)
    with _OAUTH_LOCK:
        if SESSIONS.get(sid) is not before or before.expires <= time.time():
            return False
        if after:
            SESSIONS[sid] = after
        else:
            SESSIONS.pop(sid)
        return True


async def consume_oauth(sid, state):
    """Return a single-use, anonymous exchange marker and the original PKCE verifier."""
    s = await load_session(sid)
    if (not s or s.user_id or s.token or not s.verifier or not s.oauth_state
            or not state.isascii() or not secrets.compare_digest(state, s.oauth_state)):
        return None
    pending = Session(expires=s.expires)
    if await _change_pending(sid, s, pending):
        return pending, s.verifier
    return None


async def finish_oauth(sid, pending):
    return pending.expires > time.time() and await _change_pending(sid, pending, None)


def set_session_redis(redis_client) -> None:
    """Attach an async Redis client for cross-worker persistent sessions."""
    global _REDIS
    _REDIS = redis_client


def _serialize_session(s: Session) -> str:
    data = asdict(s)
    if data.get("token") and config.TOKEN_ENCRYPTION_KEY:
        data["token"] = "enc:" + crypto.encrypt(data["token"])
    elif data.get("token") and _REDIS is not None:
        # Never store plaintext tokens in Redis when encryption key is unavailable
        data["token"] = ""
    return json.dumps(data)


def _deserialize_session(raw: str | bytes) -> Session | None:
    try:
        data = json.loads(raw)
        tok = data.get("token", "")
        if isinstance(tok, str) and tok.startswith("enc:"):
            data["token"] = crypto.decrypt(tok[4:]) if config.TOKEN_ENCRYPTION_KEY else ""
        return Session(**data)
    except Exception:
        return None


def new_session() -> tuple[str, Session]:
    sid = secrets.token_urlsafe(32)
    SESSIONS[sid] = Session()
    return sid, SESSIONS[sid]


async def save_session(sid: str, s: Session) -> None:
    SESSIONS[sid] = s
    if _REDIS is not None:
        ttl = max(60, int(s.expires - time.time()))
        await _REDIS.set(f"session:{sid}", _serialize_session(s), ex=ttl)


async def load_session(sid: str) -> Session | None:
    if not sid:
        return None
    s = SESSIONS.get(sid)
    if _REDIS is not None:
        raw = await _REDIS.get(f"session:{sid}")
        if not raw:
            SESSIONS.pop(sid, None)
            return None
        if raw:
            s = _deserialize_session(raw)
            if s is not None:
                SESSIONS[sid] = s
    if s and s.expires < time.time():
        await delete_session(sid)
        return None
    return s


async def delete_session(sid: str) -> None:
    SESSIONS.pop(sid, None)
    if _REDIS is not None and sid:
        await _REDIS.delete(f"session:{sid}")


def set_cookie(resp, sid: str):
    resp.set_cookie(COOKIE, sid, httponly=True, samesite="lax", secure=config.PRODUCTION, max_age=config.SESSION_TTL, path="/")


async def current(request: Request) -> Session:
    s = await load_session(request.cookies.get(COOKIE, ""))
    if not s or s.expires < time.time() or not s.user_id:
        raise HTTPException(401, "Sign in required")
    return s


async def csrf(request: Request, s: Session = Depends(current)) -> Session:
    if not secrets.compare_digest(request.headers.get("X-CSRF-Token", ""), s.csrf):
        raise HTTPException(403, "Missing or invalid CSRF token")
    return s
