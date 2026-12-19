"""Steps 4-5 agents: debugging, observations/recommendations, checklist review and fix."""
from __future__ import annotations

from .base import AgentSpec

DEBUGGER = AgentSpec("DEBUGGER", "debugger", "Fixes execution/validation issues at the root cause.",
                     skills=("debugging_playbook",), tools=("execute_notebook", "run_repo"))
OBSERVATIONS = AgentSpec("OBSERVATIONS", "observations", "Writes grounded observations and business recommendations.",
                         skills=("observations_writing",))
CHECKLIST_REVIEWER = AgentSpec("CHECKLIST_REVIEWER", "checklist_reviewer", "Reviews the notebook against the final checklist.",
                               skills=("qa_review",))
CHECKLIST_FIXER = AgentSpec("CHECKLIST_FIXER", "checklist_fixer", "Fixes failed checklist items.",
                            skills=("qa_review", "notebook_authoring"))


def debug(issues, artifacts, plan, data_profile, history) -> dict:
    return DEBUGGER.run(issues=issues, artifacts=artifacts, plan=plan, data_profile=data_profile, history=history)


def observations(understanding, plan, executed_sections) -> dict:
    return OBSERVATIONS.run(understanding=understanding, plan=plan, executed_sections=executed_sections)


def review_checklist(checklist, understanding, plan, notebook) -> dict:
    return CHECKLIST_REVIEWER.run(checklist=checklist, understanding=understanding, plan=plan, notebook=notebook)


def fix_checklist(plan, cells, failed_items, requirements) -> dict:
    return CHECKLIST_FIXER.run(plan=plan, cells=cells, failed_items=failed_items, requirements=requirements)
