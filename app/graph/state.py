from __future__ import annotations

from typing import Annotated, TypedDict

ARTIFACT_KEYS = ["mentor", "notebook", "repo", "deployment", "n8n"]
ARTIFACT_LABELS = {
    "mentor": "Mentor Callouts and Supporting Files",
    "notebook": "Jupyter Notebook",
    "repo": "Structured Repository ZIP (separate .py files)",
    "deployment": "Deployment Files",
    "n8n": "n8n Workflow",
}


def merge(a: dict | None, b: dict | None) -> dict:
    return {**(a or {}), **(b or {})}


class PipelineState(TypedDict, total=False):
    run_dir: str
    md_path: str
    zip_path: str
    understanding: dict
    data_profile: dict
    research_notes: str
    plan: dict
    plan_round: int
    plan_validation: dict
    revision_feedback: str
    decision: str  # approve | revise
    approved: bool
    approved_plan_hash: str
    selected: list
    approval_note: str
    artifacts: Annotated[dict, merge]
    notebook_validation: dict
    issues: list
    attempt: int
    checklist_report: dict
    checklist_round: int
    checklist_stop: bool
    status: str  # RUNNING | COMPLETED | FAILED
    failure_reason: str
