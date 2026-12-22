from langgraph.graph import END

from .state import Flow, Frame


def route(flow: Flow) -> str:
    target = Frame.model_validate(flow["frame"]).route
    return END if target == "end" else target
