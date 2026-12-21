import time

from langgraph.graph import END, START, StateGraph

from .edges import route
from .nodes import Port, node
from .state import Flow, Frame


def initial(frame: Frame) -> Flow:
    if frame != Frame(binding=frame.binding, base=frame.base, budget=frame.budget, deadline=frame.deadline):
        raise ValueError("new runs must start at clone")
    return {"frame": frame.model_dump(), "trace": []}


def build(port: Port, saver, *, clock=time.time, pause_after=None):
    graph = StateGraph(Flow)
    names = ["clone", "analyze", "scan", "inspect", "correlate",
             "patch", "review", "test", "restore", "approval"]
    for name in names:
        graph.add_node(name, node(name, port, clock))
        graph.add_conditional_edges(name, route, names + [END])
    graph.add_edge(START, "clone")
    return graph.compile(checkpointer=saver, interrupt_before=["approval"], interrupt_after=pause_after).with_config(
        {"recursion_limit": 64})
