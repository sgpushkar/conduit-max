"""Accept literal synthetic route paths only. Never evaluate expressions."""
import re
from typing import Literal

from .snapshot import Model


class Route(Model):
    kind: Literal["static", "dynamic"]
    path: str | None = None


def literal_path(route: Route) -> str | None:
    """Keep dynamic and ambiguous routes out of declared static paths."""
    if route.kind == "dynamic":
        return None
    path = route.path
    if not path or not re.fullmatch(r"/(?:[A-Za-z0-9_.~-]+/)*[A-Za-z0-9_.~-]*", path):
        raise ValueError("Invalid static route")
    if any(part in {".", ".."} for part in path.split("/")):
        raise ValueError("Invalid static route")
    return path
