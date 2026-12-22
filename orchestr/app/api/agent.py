"""Single-process fixture channel. Only operator-provisioned records can be enrolled."""
from datetime import datetime, timezone
from threading import RLock
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from inspection.enrollment import EnrollmentRegistry
from inspection.policy import ActorContext, PolicyScope
from app import config
from app.security.sessions import Session, csrf, current
from app.services.team import records


class Clock:
    def now(self):
        return datetime.now(timezone.utc)


class Channel:
    def __init__(self):
        self.registry = EnrollmentRegistry(Clock())
        self.bindings = {}
        self.lock = RLock()


def channel(request: Request):
    if not config.ENABLE_AGENT_PREVIEW or config.PRODUCTION or config.USE_QUEUE:
        raise HTTPException(404)
    if request.url.scheme != "https" and (not request.client or request.client.host not in ("127.0.0.1", "::1")):
        raise HTTPException(403, "HTTPS required")
    return request.app.state.fixture_channel


router = APIRouter(prefix="/api/agent", tags=["fixture agent"])
Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class Installation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    installation_id: Identifier


class Enrollment(Installation):
    target_id: Identifier
    install_proof: str = Field(pattern=r"^[a-f0-9]{64}$")


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target_id: Identifier
    policy_revision: int = Field(ge=1)


def allowed(owner, target):
    try:
        record = records(owner).get(target)
    except PermissionError:
        raise HTTPException(503, "Target policy unavailable") from None
    if record is None:
        raise HTTPException(404)
    return record


def owner_record(session, target):
    if session.demo or not session.token:
        raise HTTPException(404)
    return ActorContext(actor_id=session.user_id), allowed(session.user_id, target)


def bound(state, target):
    binding = state.bindings.get(target)
    if not binding:
        raise HTTPException(403)
    owner, pin, installation = binding
    row = allowed(owner, target)
    if row.pin() != pin:
        raise HTTPException(403)
    return row, installation


def credential(header):
    if not header.startswith("Bearer ") or not 8 < len(header) <= 256 or not header.isascii():
        raise HTTPException(403)
    return header[7:]


def response(outcome):
    if not getattr(outcome, "ok", True):
        raise HTTPException(403, "Operation denied")
    return JSONResponse(outcome.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@router.post("/targets/{target}/register")
async def register(target: str, body: Installation, state=Depends(channel), s: Session = Depends(csrf)):
    actor, row = owner_record(s, target)
    with state.lock:
        view = state.registry.get_target_view(actor, target)
        if target in state.bindings and (view is None or view.enrollment_status != "revoked"):
            raise HTTPException(409, "Already registered")
        issued = state.registry.register_target(
            actor, target_id=target, host_label=target, consent_expires_at=row.expires,
            policy_revision=row.revision, scope=PolicyScope(mode="read_only", domains=row.domains))
        state.bindings[target] = (s.user_id, row.pin(), body.installation_id)
        return response(issued)


@router.post("/targets/{target}/confirm")
async def confirm(target: str, body: Installation, state=Depends(channel), s: Session = Depends(csrf)):
    actor, _ = owner_record(s, target)
    with state.lock:
        row, installation = bound(state, target)
        if row.owner != s.user_id or installation != body.installation_id:
            raise HTTPException(403)
        return response(state.registry.confirm_enrollment(actor, target, expected_installation_id=installation))


@router.post("/enroll")
async def enroll(body: Enrollment, authorization: str = Header(""), state=Depends(channel)):
    with state.lock:
        _, installation = bound(state, body.target_id)
        if installation != body.installation_id:
            raise HTTPException(403)
        return response(state.registry.complete_enrollment(
            target_id=body.target_id, enrollment_token=credential(authorization),
            installation_id=installation, install_proof=body.install_proof))


@router.get("/targets/{target}")
async def status(target: str, state=Depends(channel), s: Session = Depends(current)):
    actor, _ = owner_record(s, target)
    with state.lock:
        bound(state, target)
        view = state.registry.get_target_view(actor, target)
        if view is None:
            raise HTTPException(404)
        return response(view)


@router.post("/targets/{target}/rotate")
async def rotate(target: str, state=Depends(channel), s: Session = Depends(csrf)):
    actor, _ = owner_record(s, target)
    with state.lock:
        bound(state, target)
        return response(state.registry.rotate_machine_credential(actor, target))


@router.post("/targets/{target}/revoke")
async def revoke(target: str, state=Depends(channel), s: Session = Depends(csrf)):
    actor, _ = owner_record(s, target)
    with state.lock:
        return response(state.registry.revoke(actor, target))


@router.post("/heartbeat")
@router.post("/poll")
async def machine(request: Request, body: Message, authorization: str = Header(""), state=Depends(channel)):
    with state.lock:
        row, _ = bound(state, body.target_id)
        if body.policy_revision != row.revision:
            raise HTTPException(403)
        token = credential(authorization)
        if request.url.path.endswith("/heartbeat"):
            return response(state.registry.record_heartbeat(body.target_id, token))
        if not state.registry.verify_machine_session(body.target_id, token).ok:
            raise HTTPException(403)
        # A heartbeat is not authorization to dispatch host operations.
        return {"operation": None}
