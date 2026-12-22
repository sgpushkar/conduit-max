"""Swap secret values for placeholders before a model call and put them back in the reply."""
import re

from app import config

PLACEHOLDER = re.compile(r"__CONDUIT_SECRET_\d+__")
_KEY = (r"(?:password|passwd|pwd|secret|token|cookie|credentials?|authorization|"
        r"(?:api|access|private|signing|encryption|session)[_-]?key)")

# Values that are secret wherever they appear. Group 1 is the part to hide.
_TOKENS = [re.compile(p) for p in (
    r"(-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z))",
    r"(?i)\b[a-z][a-z0-9+.-]{0,31}://[^:\s/@\"']*:([^@\s/\"'{}$<>]+)@",
    r"(?i)\b(?:bearer|basic)\s+([A-Za-z0-9._~+/=-]{12,})",
    r"\b((?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{16,})",
    r"\b((?:AKIA|ASIA)[0-9A-Z]{16})\b",
    r"\b(AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,})",
    r"\b(sk[-_][A-Za-z0-9_-]{16,})",
    r"\b(xox[baprs]-[A-Za-z0-9-]{10,})",
    r"\b(eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,})",
)]
# name = value, name: value, "name": "value". Code such as req.body.password is not a value.
_ASSIGNED = re.compile(
    r"(?i)" + _KEY + r"[\w.-]*[\"'`]?\s*(?::=|=>|={1,3}|:)\s*"
    r"(?:\"([^\"\r\n]+)\"|'([^'\r\n]+)'|`([^`\r\n]+)`|([^\s,;\"'`(){}\[\]]+))")
_CODE = re.compile(r"[A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*)*")


def _assigned(match):
    group = match.lastindex
    value = match.group(group)
    if group < 4:
        # password='" + pw + "' is string building, not a password.
        return None if re.match(r"\s*[\"'`]\s*[+.%,)]", value) else group
    looks_like_code = _CODE.fullmatch(value) and not (len(value) >= 8 and "." not in value and re.search(r"\d", value))
    return None if looks_like_code or len(value) < 6 else group


def hide(texts):
    """Return the masked texts and {placeholder: value}. The same value keeps one placeholder."""
    if any(PLACEHOLDER.search(text) for text in texts):
        raise ValueError("Input already contains a placeholder")
    known = {}

    def token(value):
        return known.setdefault(value, f"__CONDUIT_SECRET_{len(known) + 1}__")

    def swap(match, group):
        if group is None or PLACEHOLDER.search(match.group(group)):
            return match.group(0)
        start, end = (n - match.start() for n in match.span(group))
        whole = match.group(0)
        return whole[:start] + token(whole[start:end]) + whole[end:]

    masked = []
    for text in texts:
        for own in (config.LLM_API_KEY, config.GITHUB_CLIENT_SECRET, config.GITHUB_TOKEN,
                    config.TOKEN_ENCRYPTION_KEY):
            if own:
                text = text.replace(own, token(own))
        for pattern in _TOKENS:
            text = pattern.sub(lambda m: swap(m, 1), text)
        masked.append(_ASSIGNED.sub(lambda m: swap(m, _assigned(m)), text))
    return masked, {name: value for value, name in known.items()}


def restore(reply, values):
    """Put values back. A placeholder that was never issued means the reply cannot be trusted."""
    def value(match):
        if match.group(0) not in values:
            raise ValueError("Unknown placeholder")
        return values[match.group(0)]
    restored = PLACEHOLDER.sub(value, reply)
    if "CONDUIT_SECRET" in PLACEHOLDER.sub("", reply):
        raise ValueError("Damaged placeholder")
    return restored
