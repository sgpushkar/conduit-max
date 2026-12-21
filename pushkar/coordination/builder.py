import time

from langgraph.graph import END, START, StateGraph

from .edges import route
from .nodes import Port, node
from .state import Flow, Frame


def initial(frame: Frame) -> Flow:
    if frame != Frame(binding=frame.binding, base=frame.base, budget=frame.budget, deadline=frame.deadline):
        raise ValueError("new runs must start at clone")
    return {"frame": frame.model_dump(), "trace": []}


def compile_steps(schema, steps, router, *, saver=None, pause_after=None):
    """Shared control plane for the existing Run facade and the recovery adapter."""
    graph = StateGraph(schema)
    for name, operation in steps.items():
        graph.add_node(name, operation)
        graph.add_conditional_edges(name, router, [*steps, END])
    graph.add_edge(START, "clone")
    return graph.compile(checkpointer=saver, interrupt_before=["approval"] if "approval" in steps else None,
                         interrupt_after=pause_after).with_config({"recursion_limit": 64})


def build(port: Port, saver, *, clock=time.time, pause_after=None):
    names = ["clone", "analyze", "scan", "inspect", "correlate",
             "patch", "review", "test", "restore", "approval"]
    return compile_steps(Flow, {name: node(name, port, clock) for name in names}, route,
                         saver=saver, pause_after=pause_after)
