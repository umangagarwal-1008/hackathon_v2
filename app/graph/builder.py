"""Graph definitions: the main pipeline graph and the generation sub-graph."""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from . import nodes as n
from .state import PipelineState


def build_generation_graph():
    """notebook -> (repo -> deployment -> n8n) || mentor -> join. Unselected artifacts are skipped."""
    g = StateGraph(PipelineState)
    for name, fn in [("gen_notebook", n.gen_notebook), ("gen_repo", n.gen_repo), ("gen_mentor", n.gen_mentor),
                     ("gen_deployment", n.gen_deployment), ("gen_n8n", n.gen_n8n), ("gen_join", n.gen_join)]:
        g.add_node(name, fn)
    g.add_edge(START, "gen_notebook")
    g.add_edge("gen_notebook", "gen_repo")
    g.add_edge("gen_notebook", "gen_mentor")
    g.add_edge("gen_repo", "gen_deployment")
    g.add_edge("gen_deployment", "gen_n8n")
    g.add_edge(["gen_n8n", "gen_mentor"], "gen_join")
    g.add_edge("gen_join", END)
    return g.compile()


def build_graph(checkpointer):
    g = StateGraph(PipelineState)
    g.add_node("ingest", n.ingest)
    g.add_node("analyze", n.analyze)
    g.add_node("draft_plan", n.draft_plan)
    g.add_node("validate_plan", n.validate_plan)
    g.add_node("auto_revise", n.auto_revise)
    g.add_node("approval", n.approval)
    g.add_node("human_revise", n.human_revise)
    g.add_node("generate_gate", n.generate_gate)
    g.add_node("generate", build_generation_graph())
    g.add_node("run_checks", n.run_checks)
    g.add_node("debug", n.debug)
    g.add_node("observations", n.observations)
    g.add_node("checklist", n.checklist)
    g.add_node("checklist_fix", n.checklist_fix)
    g.add_node("package", n.package)

    g.add_edge(START, "ingest")
    g.add_edge("ingest", "analyze")
    g.add_edge("analyze", "draft_plan")
    g.add_edge("draft_plan", "validate_plan")
    g.add_conditional_edges("validate_plan", n.route_after_validation, {"approval": "approval", "auto_revise": "auto_revise"})
    g.add_edge("auto_revise", "validate_plan")
    g.add_conditional_edges("approval", n.route_after_approval, {"generate_gate": "generate_gate", "human_revise": "human_revise"})
    g.add_edge("human_revise", "validate_plan")
    g.add_edge("generate_gate", "generate")
    g.add_edge("generate", "run_checks")
    g.add_conditional_edges("run_checks", n.route_after_checks,
                            {"observations": "observations", "debug": "debug", "package": "package"})
    g.add_edge("debug", "run_checks")
    g.add_edge("observations", "checklist")
    g.add_conditional_edges("checklist", n.route_after_checklist, {"package": "package", "checklist_fix": "checklist_fix"})
    g.add_edge("checklist_fix", "observations")
    g.add_edge("package", END)
    return g.compile(checkpointer=checkpointer)
