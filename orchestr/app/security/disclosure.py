"""Shared filtering at model and telemetry boundaries. Never mutate stored patches."""
import json
import re

from coordination.evidence import mask_excerpt
from inspection.redactor import redact_text

from app import config

SENSITIVE_FIELD = re.compile(
    r"(?i)(?:password|passwd|cookie|authorization|api[_-]?key|private[_-]?key|secret|token)$"
)


def restricted_source(path):
    name = path.name.casefold()
    return (name.startswith(".env") or name.endswith((".pem", ".key", ".p12", ".pfx"))
            or name in {"id_rsa", "id_ed25519", ".npmrc", ".netrc", "credentials", "credentials.json"})


def filtered(text: str) -> str:
    for value in (config.LLM_API_KEY, config.GITHUB_CLIENT_SECRET, config.GITHUB_TOKEN,
                  config.TOKEN_ENCRYPTION_KEY):
        if value:
            text = text.replace(value, "[REDACTED]")
    return redact_text(mask_excerpt(text))[0]


def _public(value):
    if isinstance(value, dict):
        return {filtered(k): "[REDACTED]" if SENSITIVE_FIELD.search(k) else _public(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [_public(v) for v in value]
    return filtered(value) if isinstance(value, str) else value


def stream_snapshot(run):
    data = run.model_dump(mode="json")
    data["local_path"] = None
    return json.dumps(_public(data), separators=(",", ":"))
