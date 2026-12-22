"""Small, inert fixture grammars. Nothing here reads files or expands variables."""
import json
import re
from typing import Literal

from .inventory import _unique_object
from .snapshot import Model

# Fixture-only file names bound to approved inventory entries by secrets_adapter.
FORMATS = {"example.env": "environment", "Dockerfile": "dockerfile",
           "compose.yaml": "compose_metadata", "proxy.conf": "proxy",
           "settings.json": "json", "settings.yaml": "yaml"}
FIXTURE_PATHS = {"demo/" + name: kind for name, kind in FORMATS.items()}


class Declaration(Model):
    file: str
    format: str
    intent: Literal["declared"] = "declared"
    status: Literal["recognized", "unknown", "malformed", "unsupported"]
    ports: tuple[int, ...] = ()
    masked_lines: tuple[int, ...] = ()


def _port(value: object) -> int:
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError("Invalid port")
    return value


def _contains_marker(value: object) -> bool:
    if isinstance(value, str):
        return "SYNTHETIC_CANARY" in value
    if isinstance(value, dict):
        return any(_contains_marker(k) or _contains_marker(v) for k, v in value.items())
    return isinstance(value, tuple) and any(_contains_marker(v) for v in value)


def _reject_constant(value: str) -> None:
    raise ValueError("Invalid JSON constant")


def _object(text: str, compose: bool) -> tuple[set[int], bool, bool]:
    """Single-line JSON fixtures keep line provenance exact, including escaped strings."""
    data = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    if not isinstance(data, dict) or not data or len(text.splitlines()) != 1:
        raise ValueError("Expected a single fixture object")
    marked = _contains_marker(data)
    if compose:
        # Pre-projected service metadata, never parse a Compose YAML document.
        values = data.get("ports", ())
        if not isinstance(values, tuple):
            raise ValueError("Invalid ports")
        return {_port(p) for p in values}, bool(data.keys() - {"ports"}), marked
    ports = {_port(data["port"])} if "port" in data else set()
    if "debug" in data and type(data["debug"]) is not bool:
        raise ValueError("Invalid flag")
    return ports, bool(data.keys() - {"port", "debug"}), marked


def _directive(kind: str, line: str) -> tuple[int | None, bool]:
    if kind == "environment":
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", key):
            raise ValueError("Invalid assignment")
        if key != "PORT":
            return None, key not in {"MODE", "DEMO_VALUE"}
        number = value
    else:
        keyword = "EXPOSE" if kind == "dockerfile" else "listen"
        if line.split(maxsplit=1)[0] != keyword:
            return None, True
        suffix = "" if kind == "dockerfile" else ";"
        match = re.fullmatch(keyword + r"\s+([0-9]{1,5})" + suffix, line)
        if not match:
            raise ValueError("Invalid directive")
        number = match[1]
    if not re.fullmatch(r"[0-9]{1,5}", number):
        raise ValueError("Invalid number")
    return _port(int(number)), False


def check(file: str, text: object) -> Declaration:
    """Project only fixed classifications, ports and synthetic marker line numbers."""
    kind = FIXTURE_PATHS.get(file)
    if kind is None:
        raise ValueError("Unapproved configuration reference")
    if kind == "yaml" or (kind == "compose_metadata" and isinstance(text, str)
                          and text.strip() and not text.lstrip().startswith(("{", "["))):
        return Declaration(file=file, format=kind, status="unsupported")
    if not isinstance(text, str) or not text.strip():
        return Declaration(file=file, format=kind, status="malformed")
    lines = text.splitlines()
    marked = {i for i, line in enumerate(lines, 1) if _contains_marker(line)}
    ports: set[int] = set()
    unknown = malformed = False
    if kind in {"json", "compose_metadata"}:
        try:
            ports, unknown, detected = _object(text, kind == "compose_metadata")
            if detected:
                marked.add(1)
        except (ValueError, RecursionError):
            malformed = True
    else:
        count = 0
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            count += 1
            try:
                port, unrecognized = _directive(kind, line)
                unknown |= unrecognized
                if port is not None:
                    ports.add(port)
            except ValueError:
                malformed = True
        malformed |= not count
    status = "malformed" if malformed else "unknown" if unknown else "recognized"
    return Declaration(file=file, format=kind, status=status, ports=tuple(sorted(ports)),
                       masked_lines=tuple(sorted(marked)))
