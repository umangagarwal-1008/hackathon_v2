"""Steps 1-2 agents: analysis, research, planning, plan validation, plan revision."""
from __future__ import annotations

from ..tools import TOOLS
from .base import AgentSpec

ANALYZER = AgentSpec("ANALYZER", "analyzer", "Understands the business problem MD and dataset.",
                     skills=("domain_analysis",), tools=("profile_dataset",))
RESEARCHER = AgentSpec("RESEARCHER", "research_queries", "Decides web queries; Tavily tool executes them.",
                       tools=("tavily_search",))
PLANNER = AgentSpec("PLANNER", "planner", "Designs the notebook/artifact plan.", skills=("plan_design", "domain_analysis"))
PLAN_VALIDATOR = AgentSpec("PLAN_VALIDATOR", "plan_validator", "LLM layer of plan validation.", skills=("plan_design",))
PLAN_REVISER = AgentSpec("PLAN_REVISER", "plan_reviser", "Revises the plan from validator or human feedback.",
                         skills=("plan_design",))


def analyze(problem_md: str, data_profile: dict) -> dict:
    return ANALYZER.run(problem_md=problem_md, data_profile=data_profile)


def research(purpose: str, context: dict) -> str:
    """Best-effort: model proposes queries, the Tavily tool runs them. Never blocks the pipeline."""
    try:
        queries = RESEARCHER.run(purpose=purpose, context=context).get("queries", [])[:4]
        return "\n".join(filter(None, (TOOLS["tavily_search"]["fn"](q) for q in queries)))
    except Exception:
        return ""


def make_plan(understanding: dict, data_profile: dict, research_notes: str) -> dict:
    return PLANNER.run(understanding=understanding, data_profile=data_profile,
                       research_notes=research_notes or "(none)")


def revise_plan(understanding: dict, data_profile: dict, plan: dict, feedback: str, source: str) -> dict:
    return PLAN_REVISER.run(understanding=understanding, data_profile=data_profile, plan=plan,
                            feedback=feedback, feedback_source=source)
