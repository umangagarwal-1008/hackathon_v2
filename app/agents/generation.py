"""Step 3 agents: one sub-agent per artifact."""
from __future__ import annotations

from .base import AgentSpec

NOTEBOOK_GEN = AgentSpec("NOTEBOOK_GEN", "notebook_generator", "Writes the teaching notebook cells.",
                         skills=("notebook_authoring",), tools=("write_artifacts",))
NOTEBOOK_VALIDATOR = AgentSpec("NOTEBOOK_VALIDATOR", "notebook_validator", "LLM layer of notebook validation.",
                               skills=("notebook_authoring",))
REPO_GEN = AgentSpec("REPO_GEN", "repo_generator", "Writes the modular repository.",
                     skills=("repo_structure",), tools=("write_artifacts",))
DEPLOYMENT_GEN = AgentSpec("DEPLOYMENT_GEN", "deployment_generator", "Writes Docker/API deployment files.",
                           skills=("deployment_basics",), tools=("write_artifacts", "lint_deployment"))
N8N_GEN = AgentSpec("N8N_GEN", "n8n_generator", "Writes the n8n workflow JSON.",
                    skills=("n8n_authoring",), tools=("validate_n8n",))
MENTOR = AgentSpec("MENTOR", "mentor_callouts", "Writes mentor callouts and supporting files.",
                   skills=("mentor_facilitation",))


def gen_notebook(understanding, data_profile, plan, research_notes, issues=None, previous=None) -> dict:
    return NOTEBOOK_GEN.run(understanding=understanding, data_profile=data_profile, plan=plan,
                            research_notes=research_notes or "(none)", issues_to_fix=issues or [],
                            previous_notebook=previous or {})


def gen_repo(understanding, data_profile, plan, notebook_cells) -> dict:
    return REPO_GEN.run(understanding=understanding, data_profile=data_profile, plan=plan,
                        notebook_cells=notebook_cells)


def gen_deployment(plan, repo_files) -> dict:
    return DEPLOYMENT_GEN.run(plan=plan, repo_files=repo_files)


def gen_n8n(understanding, plan, repo_files, deployment_files) -> dict:
    return N8N_GEN.run(understanding=understanding, plan=plan, repo_files=repo_files,
                       deployment_files=deployment_files)


def gen_mentor(understanding, plan, notebook_cells) -> dict:
    return MENTOR.run(understanding=understanding, plan=plan, notebook_cells=notebook_cells)
