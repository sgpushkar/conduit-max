"""S02 · Target-side secret redaction and field minimization.

All scrubbing runs locally inside the target boundary before serialization or egress.
Patterns are idempotent against ``[REDACTED:...]`` placeholders.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

_MAX_DEPTH = 16
_MAX_ERROR_LEN = 256
_ALREADY_REDACTED_RE = re.compile(r"^\[REDACTED:[A-Z0-9_]+\]$")

# Ordered from multi-line blocks and structured headers down to token prefixes and generic KV pairs.
_TEXT_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
            r"[\s\S]*?"
            r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
        ),
        "[REDACTED:PRIVATE_KEY]",
    ),
    (
        re.compile(
            r"(?i)(\b(?:postgres(?:ql)?|mysql|mariadb|redis|rediss|mongodb(?:\+srv)?|amqp|amqps|https?|ftp)://)"
            r"(?!\[REDACTED:[A-Z0-9_]+\]@)"
            r"[^:\s/@]+:[^@\s/]+@"
        ),
        r"\1[REDACTED:URI_CREDENTIALS]@",
    ),
    (
        re.compile(
            r"(?im)(\bproxy_set_header\s+authorization\s+)"
            r"(?!\s*\[REDACTED:[A-Z0-9_]+\](?:\s*;|\s*$))"
            r"[^;\r\n]+"
        ),
        r"\1[REDACTED:AUTH_HEADER]",
    ),
    (
        re.compile(
            r"(?im)(\bauthorization\s*[:=]\s*)"
            r"(?!\s*\[REDACTED:[A-Z0-9_]+\](?:\s|[,;]|$))"
            r"(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]+"
        ),
        r"\1[REDACTED:AUTH_HEADER]",
    ),
    (
        re.compile(
            r"(?im)(\b(?:set-)?cookie\s*[:=]\s*)"
            r"(?!\s*\[REDACTED:[A-Z0-9_]+\]\s*$)"
            r"[^\r\n]+"
        ),
        r"\1[REDACTED:COOKIE]",
    ),
    (
        re.compile(
            r"(?im)(\bssl_certificate_key\s+)"
            r"(?!\s*\[REDACTED:[A-Z0-9_]+\](?:\s*;|\s*$))"
            r"[^;\r\n]+"
        ),
        r"\1[REDACTED:KEY_PATH]",
    ),
    (
        re.compile(
            r"(?im)(\bauth_basic_user_file\s+)"
            r"(?!\s*\[REDACTED:[A-Z0-9_]+\](?:\s*;|\s*$))"
            r"[^;\r\n]+"
        ),
        r"\1[REDACTED:AUTH_FILE]",
    ),
    (
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
        "[REDACTED:GITHUB_TOKEN]",
    ),
    (
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "[REDACTED:AWS_KEY_ID]",
    ),
    (
        re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
        "[REDACTED:GOOGLE_API_KEY]",
    ),
    (
        re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
        "[REDACTED:API_KEY]",
    ),
    (
        re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
        "[REDACTED:SLACK_TOKEN]",
    ),
    (
        re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
        "[REDACTED:JWT]",
    ),
)

_SENSITIVE_KV_RE = re.compile(
    r"(?i)"
    r"((?:[\"'])?\b(?:[a-z0-9_.-]{0,40}(?:password|passwd|secret|api_?key|access_?key|"
    r"private_?key|client_?secret|auth_?token|access_?token|refresh_?token|token|"
    r"credential|encryption_?key|signing_?key|session_?key))(?:[\"'])?\s*([:=])\s*)"
    r"(?!\s*[\"']?\[REDACTED:[A-Z0-9_]+\][\"']?(?:\s|[,;}]|$))"
    r"(?:\"([^\r\n\"]*)\"|'([^\r\n']*)'|([^\s,;\"'{}]+))"
)

_SENSITIVE_KEY_NAME_RE = re.compile(
    r"(?i)^(?:[a-z0-9_.-]*_)?(?:"
    r"password|passwd|secret|api_?key|access_?key|private_?key|client_?secret|"
    r"auth_?token|access_?token|refresh_?token|token|credentials?|"
    r"encryption_?key|signing_?key|session_?key|cookie|set_cookie|"
    r"authorization|ssl_certificate_key|auth_basic_user_file"
    r")$"
)

_NON_SECRET_YAML_LITERALS = frozenset({"true", "false", "null", "none"})


def _replace_kv(match: re.Match[str], counter: list[int]) -> str:
    prefix = match.group(1)
    sep = match.group(2)
    dq_val = match.group(3)
    sq_val = match.group(4)
    bare_val = match.group(5)

    if dq_val is not None:
        if not dq_val:
            return match.group(0)
        counter[0] += 1
        return f'{prefix}"[REDACTED:SECRET]"'
    if sq_val is not None:
        if not sq_val:
            return match.group(0)
        counter[0] += 1
        return f"{prefix}'[REDACTED:SECRET]'"
    if bare_val is not None:
        if sep == ":" and bare_val.lower() in _NON_SECRET_YAML_LITERALS:
            return match.group(0)
        counter[0] += 1
        return f"{prefix}[REDACTED:SECRET]"
    return match.group(0)


def redact_text(text: str) -> tuple[str, int]:
    """Scrub secret material from text and return ``(redacted_text, redaction_count)``."""
    if not text:
        return "", 0
    total = 0
    scrubbed = text
    for pattern, replacement in _TEXT_RULES:
        scrubbed, count = pattern.subn(replacement, scrubbed)
        total += count
    kv_counter = [0]
    scrubbed = _SENSITIVE_KV_RE.sub(lambda m: _replace_kv(m, kv_counter), scrubbed)
    total += kv_counter[0]
    return scrubbed, total


def contains_secret(text: str) -> bool:
    """Return True if ``text`` matches any configured secret pattern."""
    return redact_text(text)[1] > 0


def _is_sensitive_key(key: Any) -> bool:
    return isinstance(key, str) and bool(_SENSITIVE_KEY_NAME_RE.fullmatch(key))


def redact_value(value: Any, *, _depth: int = 0) -> tuple[Any, int]:
    """Recursively redact secret strings and sensitive-key values in JSON-like structures."""
    if _depth > _MAX_DEPTH:
        return "[REDACTED:DEPTH_LIMIT]", 1

    if isinstance(value, str):
        return redact_text(value)

    if isinstance(value, (bytes, bytearray)):
        decoded = bytes(value).decode("utf-8", errors="replace")
        return redact_text(decoded)

    if isinstance(value, list):
        out_list: list[Any] = []
        total = 0
        for item in value:
            clean_item, count = redact_value(item, _depth=_depth + 1)
            out_list.append(clean_item)
            total += count
        return out_list, total

    if isinstance(value, tuple):
        out_tuple: list[Any] = []
        total = 0
        for item in value:
            clean_item, count = redact_value(item, _depth=_depth + 1)
            out_tuple.append(clean_item)
            total += count
        return out_tuple, total

    if isinstance(value, Mapping):
        out_dict: dict[str, Any] = {}
        total = 0
        for key, item in value.items():
            key_str = str(key)
            if _is_sensitive_key(key_str) and isinstance(item, (str, bytes, bytearray)):
                text_val = item.decode("utf-8", errors="replace") if isinstance(item, (bytes, bytearray)) else item
                if text_val and not _ALREADY_REDACTED_RE.fullmatch(text_val):
                    out_dict[key_str] = "[REDACTED:SENSITIVE_FIELD]"
                    total += 1
                else:
                    out_dict[key_str] = text_val
                continue
            clean_item, count = redact_value(item, _depth=_depth + 1)
            out_dict[key_str] = clean_item
            total += count
        return out_dict, total

    return value, 0


def minimize_fields(
    data: Mapping[str, Any],
    allowed_fields: Iterable[str],
) -> tuple[dict[str, Any], int]:
    """Filter ``data`` to allowlisted keys only; return ``(filtered, dropped_field_count)``."""
    allow = frozenset(allowed_fields)
    filtered: dict[str, Any] = {}
    dropped = 0
    for key, value in data.items():
        if key in allow:
            filtered[key] = value
        else:
            dropped += 1
    return filtered, dropped


def redact_and_minimize(
    data: Mapping[str, Any],
    allowed_fields: Iterable[str],
) -> tuple[dict[str, Any], int, int]:
    """Drop unauthorized keys first, then redact remaining values locally."""
    minimized, dropped_count = minimize_fields(data, allowed_fields)
    redacted, redaction_count = redact_value(minimized)
    return redacted, redaction_count, dropped_count


def redact_error_message(message: str, *, fallback: str = "Operation failed safely.") -> str:
    """Scrub secrets, strip control chars, and cap length for Contract 1.0.0 error messages."""
    scrubbed, _ = redact_text(message)
    cleaned = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in scrubbed).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return fallback
    return cleaned[:_MAX_ERROR_LEN]
