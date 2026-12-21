"""Owner-scoped evidence identifiers and a separate encrypted patch boundary."""
import base64
import hashlib
import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import Annotated

from pydantic import Field

from .contracts import Id, Record, UTC


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
MASK = "[REDACTED]"

# Suppress the entire affected line, including quoted values containing spaces.
# This is defense in depth for approved excerpts, not permission to send raw files.
_SENSITIVE = re.compile(
    r"(?i)(?:authorization|set-cookie|cookie|password|passwd|secret|token|api[_-]?key|"
    r"access[_-]?key|private[_-]?key|ssl_certificate_key|auth_basic_user_file)"
    r"""[\w.-]*["']?\s*[:= ]|(?:bearer|basic)\s+\S+|"""
    r"(?:gh[pousr]_|github_pat_|AKIA|ASIA|AIza|AQ\.|sk[-_]|xox[baprs]-)\S+|"
    r"\b[a-z][a-z0-9+.-]{0,31}://[^\s/]*@|-----BEGIN [^-]*PRIVATE KEY-----"
)


def mask_excerpt(text: str) -> str:
    """Preserve line positions and withhold the rest of an unterminated PEM block."""
    if len(text) > 65536:
        return MASK
    lines = []
    private = False
    for line in text.split("\n"):
        if "-----BEGIN " in line and "PRIVATE KEY-----" in line:
            private = True
        lines.append(MASK if private or _SENSITIVE.search(line) else line)
        if "-----END " in line and "PRIVATE KEY-----" in line:
            private = False
    return "\n".join(lines)


class Scope(Record):
    """Trusted row identity from an already authorized read."""

    owner_id: Id
    run_id: Id

    def opaque_id(self, kind: str, source_id: str) -> str:
        data = json.dumps([self.owner_id, self.run_id, kind, source_id], separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()


class ArtifactRef(Record):
    id: Digest
    expires_at: UTC


class SealedPatch(Record):
    """Only the reference belongs in an ordinary snapshot."""

    ref: ArtifactRef
    ciphertext: str = Field(exclude=True, repr=False)


def seal_patch(scope: Scope, patch: bytes, expires_at: datetime,
               encrypt: Callable[[str], str]) -> SealedPatch:
    """Use an injected authenticated encryption service with a dedicated artifact key."""
    if not patch.strip():
        raise ValueError("empty patch")
    digest = hashlib.sha256(patch).hexdigest()
    ref = ArtifactRef(id=scope.opaque_id("patch", digest), expires_at=expires_at)
    envelope = {
        "scope": scope.model_dump(),
        "ref": ref.model_dump(mode="json"),
        "patch": base64.b64encode(patch).decode("ascii"),
    }
    try:
        ciphertext = encrypt(json.dumps(envelope))
    except Exception:
        raise ValueError("artifact encryption unavailable") from None
    return SealedPatch(ref=ref, ciphertext=ciphertext)


def open_patch(scope: Scope, sealed: SealedPatch, expected: ArtifactRef,
               now: datetime, decrypt: Callable[[str], str]) -> bytes:
    """Resolve only a separately authorized, pinned artifact. Never apply a display diff."""
    try:
        if sealed.ref != expected or now >= expected.expires_at:
            raise ValueError
        envelope = json.loads(decrypt(sealed.ciphertext))
        if envelope["scope"] != scope.model_dump() or envelope["ref"] != expected.model_dump(mode="json"):
            raise ValueError
        patch = base64.b64decode(envelope["patch"], validate=True)
        if scope.opaque_id("patch", hashlib.sha256(patch).hexdigest()) != expected.id:
            raise ValueError
        return patch
    except Exception:
        raise PermissionError("artifact unavailable") from None
