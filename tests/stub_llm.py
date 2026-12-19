"""Scripted stand-in for the real model. Used ONLY to record fixture cassettes and in unit tests.
Scenarios: happy (one fixable notebook bug), unfixable (debugger never fixes), checklist_fix."""
from collections import defaultdict

SCENARIO = {"name": "happy"}
_calls: dict = defaultdict(int)

UNDERSTANDING = {
    "business_problem": "bp", "objective": "o", "learner_profile": {"level": "beginner"},
    "topics": [{"topic": "loading", "subtopics": []}],
    "learning_outcomes": [{"id": "LO1", "text": "Load a CSV"}],
}
def _sec(id, stage, title, steps, outs, **kw):
    return {"id": id, "stage": stage, "title": title, "objective": f"{title} objective", "los": [], "topics": [],
            "datasets": [], "libraries": [], "steps": steps, "expected_outputs": outs, **kw}


PLAN = {
    "title": "Loading Data", "summary": "Load a CSV and report its size.", "agentic": False,
    "sections": [
        _sec("problem_statement", "problem_framing", "Problem Statement", ["State the sizing question"], ["problem recap"]),
        _sec("setup", "setup", "Setup", ["Import pandas"], ["imports run clean"], libraries=["pandas"]),
        _sec("data_loading", "data_access", "Data Loading", ["Read a.csv with pandas read_csv"], ["shape"],
             los=["LO1"], topics=["loading"], datasets=["a.csv"], libraries=["pandas"]),
        _sec("preprocessing", "preprocessing", "Preprocessing", ["Not needed: sample is clean"], ["no changes"]),
        _sec("t1", "eda", "Size Check", ["Report row count"], ["row count"], los=["LO1"], datasets=["a.csv"]),
        _sec("evaluation", "evaluation", "Evaluation", ["Compare shape with expected size"], ["match flag"]),
        _sec("business_recommendations", "interpretation", "Business Recommendations", ["Summarise"], ["recs"]),
    ],
    "tech_stack": [{"library": "pandas", "purpose": "tabular loading", "why_current": "default dataframe library",
                    "rejected_alternative": "csv module: no dataframe ops"}],
    "data_access": {"files": [{"path": "a.csv", "format": "csv", "reader": "pandas.read_csv", "key_columns": []}],
                    "preprocessing_needed": False, "reason": "tiny clean sample"},
    "agents": [], "tools": [],
    "evaluation": {"metrics": [{"name": "Row count match", "definition": "rows loaded equals rows expected",
                                "business_kpi": "data completeness", "why_it_bridges": "missing rows distort sales sizing",
                                "target": "100% rows loaded"}],
                   "baseline": "expected row count from file", "method": "direct comparison", "leakage_guards": ["no model"]},
    "method_justification": [{"technique": "pandas read_csv", "solves": "sizing the sales sample",
                              "alternatives_considered": ["csv module"]}],
    "artifact_notes": {"repo": "main.py"}, "assumptions": [], "risks": [],
}
PLAN_BAD = {k: v for k, v in PLAN.items() if k != "evaluation"}
PLAN_BAD = {**PLAN_BAD, "sections": [dict(s) for s in PLAN["sections"]]}
PLAN_BAD["sections"][4] = {**PLAN["sections"][4], "steps": ["Combine rows with DataFrame.append"]}
PLAN_REVIEW = {"rubric": {k: {"verdict": "pass", "evidence": "ok"} for k in (
    "modern_tech_stack", "metric_business_alignment", "solution_lifecycle", "data_to_decision", "method_justification")},
    "issues": [{"criterion": "metric_business_alignment", "severity": "minor", "section_id": "evaluation",
                "problem": "Target could cite a business threshold", "fix": "Add a threshold"}],
    "summary": "ok"}


def _cells(code_src):
    md = lambda sid, t: {"type": "markdown", "section_id": sid, "source": t}  # noqa: E731
    return [
        md("problem_statement", "# Loading Data\nWhy: we start by loading the CSV."),
        md("setup", "We use pandas."),
        md("data_loading", "We load with pandas."),
        {"type": "code", "section_id": "data_loading", "source": code_src},
        md("preprocessing", "Not needed: the sample is clean."),
        md("t1", "Size check."),
        md("evaluation", "Shape matches the file."),
        md("business_recommendations", "## Business Recommendations"),
    ]


_CODE = ("import os\nfrom pathlib import Path\nimport pandas as pd\nDATA_DIR = Path(os.environ['DATA_DIR'])\n"
         "df = pd.read_csv(DATA_DIR / 'a.csv')\nprint(df.shape)")
GOOD = _cells(_CODE)
BAD = _cells(_CODE.replace("a.csv", "missing.csv"))
REPO = {
    "main.py": "import os, pandas as pd\nfrom pathlib import Path\nd = Path(os.environ.get('DATA_DIR', '../data'))\n"
               "print(pd.read_csv(d / 'a.csv').shape)\n",
    "requirements.txt": "pandas\n",
    "tests/test_main.py": "def test_ok():\n    assert 1 + 1 == 2\n",
}
DEPLOY = {"Dockerfile": "FROM python:3.12-slim\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\nCOPY main.py .\nCMD [\"python\", \"main.py\"]\n",
          "DEPLOYMENT.md": "# Deploy\n`docker build .`\n"}
N8N = {"name": "wf", "nodes": [
    {"id": "1", "name": "Trigger", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1, "position": [0, 0], "parameters": {}},
    {"id": "2", "name": "Run", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4, "position": [200, 0], "parameters": {}}],
    "connections": {"Trigger": {"main": [[{"node": "Run", "type": "main", "index": 0}]]}}}
MENTOR = {"mentor_callouts.md": "| Time | Section | Part | Callout |\n|---|---|---|---|\n| 5m | data_loading | load | ask why |\n",
          "faq_and_common_pitfalls.md": "faq", "discussion_and_assessment.md": "qs"}
CHECK_PASS = {"items": [{"id": "C1", "item": "i", "status": "pass", "evidence": "data_loading"}]}
CHECK_FAIL = {"items": [{"id": "C1", "item": "i", "status": "fail", "evidence": "data_loading", "fix": "add a note"}]}


def reset(name: str) -> None:
    SCENARIO["name"] = name
    _calls.clear()


def stub(agent: str, system: str, user: str, cfg) -> str:
    import json

    n = _calls[agent]
    _calls[agent] += 1
    sc = SCENARIO["name"]
    table = {
        "ANALYZER": UNDERSTANDING, "PLANNER": PLAN_BAD if (sc == "plan_fix" and n == 0) else PLAN, "PLAN_REVISER": PLAN,
        "PLAN_VALIDATOR": PLAN_REVIEW, "NOTEBOOK_VALIDATOR": {"issues": [], "summary": "ok"},
        "RESEARCHER": {"queries": []},
        "NOTEBOOK_GEN": {"requirements": ["pandas"], "cells": BAD if sc in {"happy", "unfixable"} else GOOD},
        "REPO_GEN": {"files": REPO}, "DEPLOYMENT_GEN": {"files": DEPLOY}, "N8N_GEN": {"workflow": N8N},
        "MENTOR": {"files": MENTOR},
        "DEBUGGER": {"diagnosis": "wrong file name", "fix_summary": "use a.csv",
                     "notebook_cells": BAD if sc == "unfixable" else GOOD},
        "OBSERVATIONS": {"observations": [{"section_id": "data_loading", "markdown": "### Observations\n- shape printed"}],
                         "recommendations_markdown": "## Business Recommendations\n- act on the data"},
        "CHECKLIST_REVIEWER": CHECK_FAIL if (sc == "checklist_fix" and n == 0) else CHECK_PASS,
        "CHECKLIST_FIXER": {"cells": GOOD + [], "requirements_add": []},
    }
    return json.dumps(table[agent])
