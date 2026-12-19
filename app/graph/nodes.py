"""LangGraph nodes. Each node = one pipeline phase: it records inputs/outputs, logs live,
verifies input integrity, and persists every artifact version into the run folder."""
from __future__ import annotations

import functools
import hashlib
import json
import traceback

import nbformat
from langgraph.errors import GraphBubbleUp
from langgraph.types import interrupt

from .. import packaging, tracing, validation
from ..agents import execution as ex_agents
from ..agents import generation as gen_agents
from ..agents import planning as plan_agents
from ..settings import get_settings
from ..tools import checks, dataset, execution, files
from ..tracing import RunStore
from .state import ARTIFACT_KEYS


class ApprovalRequired(RuntimeError):
    pass


# ------------------------------------------------------------------ plumbing
def node(phase: str, inputs: tuple = (), autoend: bool = True, integrity: bool = True, only: str | None = None):
    """Wrap a node function with phase tracking, skip logic and failure handling."""

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(state):
            store = RunStore(state["run_dir"])
            with tracing.use(store, phase):
                if only and only not in state.get("selected", []):
                    store.set_phase(phase, "skipped")
                    return {}
                store.set_phase(phase, "running")
                store.phase_io(phase, inputs={k: state.get(k) for k in inputs})
                try:
                    out = fn(state, store) or {}
                    if integrity:
                        dataset.verify_integrity(store, phase)
                    if autoend:
                        store.phase_io(phase, outputs=out)
                        store.set_phase(phase, "done")
                    return out
                except GraphBubbleUp:
                    raise
                except Exception as e:
                    store.phase_io(phase, outputs={"error": repr(e)})
                    store.set_phase(phase, "failed", error=str(e)[:500])
                    store.set_run(status="FAILED", failure_reason=f"{phase}: {e}")
                    store.write_text("07_deliverables/debugging_report.md",
                                     f"# Pipeline failed in phase `{phase}`\n\n```\n{traceback.format_exc()}\n```\n")
                    raise

        del wrapper.__wrapped__  # LangGraph would otherwise inspect fn's (state, store) signature
        return wrapper

    return deco


def _plan_hash(plan: dict) -> str:
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


def _save_plan(store: RunStore, plan: dict) -> int:
    from ..packaging import render_plan_md

    v = store.next_version("02_plan", "plan")
    store.write_json(f"02_plan/plan_v{v}.json", plan)
    store.write_text(f"02_plan/plan_v{v}.md", render_plan_md(plan))
    return v


# -------------------------------------------------------------------- step 1
@node("ingest", inputs=("md_path", "zip_path"))
def ingest(state, store):
    res = dataset.ingest_inputs(store, state["md_path"], state["zip_path"])
    text = (store.root / "00_inputs" / "problem.md").read_text(encoding="utf-8")
    title = next((l.lstrip("# ").strip() for l in text.splitlines() if l.strip()), "Untitled")
    store.set_run(title=title)
    tracing.log(f"Inputs hashed and locked read-only ({res['files']} files)")
    return {"status": "RUNNING"}


@node("analyze")
def analyze(state, store):
    tracing.log("Profiling dataset")
    profile = dataset.profile_dataset(str(store.root / "00_inputs" / "dataset"))
    problem = (store.root / "00_inputs" / "problem.md").read_text(encoding="utf-8")
    tracing.log("Analysing business problem")
    u = plan_agents.analyze(problem, profile)
    store.write_json("01_analysis/data_profile.json", profile)
    store.write_json("01_analysis/understanding.json", u)
    return {"data_profile": profile, "understanding": u}


# -------------------------------------------------------------------- step 2
@node("plan", inputs=("understanding",))
def draft_plan(state, store):
    notes = plan_agents.research("planning the notebook structure", {
        "understanding": state["understanding"], "files": [f["path"] for f in state["data_profile"]["files"]]})
    if notes:
        store.write_text("02_plan/research_notes.md", notes)
    plan = plan_agents.make_plan(state["understanding"], state["data_profile"], notes)
    v = _save_plan(store, plan)
    tracing.log(f"Plan v{v} drafted")
    return {"plan": plan, "research_notes": notes, "plan_round": 0}


@node("validate_plan", inputs=("plan",))
def validate_plan(state, store):
    manifest = store.read_json("00_inputs/manifest.json", {})
    res = validation.validate_plan(state["understanding"], state["plan"], manifest)
    n = store.next_version("02_plan", "validation")
    store.write_json(f"02_plan/validation_v{n}.json", res)
    tracing.log(f"Plan validation: {'PASS' if res['passed'] else str(len(res['issues'])) + ' issue(s)'}")
    return {"plan_validation": res}


def route_after_validation(state) -> str:
    if state["plan_validation"]["passed"] or state.get("plan_round", 0) >= get_settings().plan_validation_rounds:
        return "approval"
    return "auto_revise"


@node("plan", inputs=("plan_validation",))
def auto_revise(state, store):
    plan = plan_agents.revise_plan(state["understanding"], state["data_profile"], state["plan"],
                                   "\n".join(state["plan_validation"]["issues"]), "validator")
    v = _save_plan(store, plan)
    tracing.log(f"Plan v{v}: auto-revised from validator issues")
    return {"plan": plan, "plan_round": state.get("plan_round", 0) + 1}


def approval(state):
    store = RunStore(state["run_dir"])
    with tracing.use(store, "approval"):
        if (store.read_json("phases.json", {}).get("approval") or {}).get("status") != "waiting":
            store.set_phase("approval", "waiting")
            store.set_run(status="WAITING_APPROVAL")
            tracing.log("Plan is ready. Waiting for human approval.")
        resp = interrupt({"plan": state["plan"], "validation": state["plan_validation"]})
        if resp.get("action") == "revise":
            n = store.next_version("02_plan", "human_feedback")
            store.write_json(f"02_plan/human_feedback_v{n}.json", {"feedback": resp.get("feedback", ""), "ts": tracing.now()})
            store.set_phase("approval", "not_started", note="revision requested")
            store.set_run(status="RUNNING")
            tracing.log("Reviewer requested changes")
            return {"decision": "revise", "revision_feedback": resp.get("feedback", "")}
        selected = [a for a in ARTIFACT_KEYS if a in resp.get("selected", [])]
        if not selected:
            raise ValueError("Select at least one artifact.")
        if {"deployment", "n8n"} & set(selected) and "repo" not in selected:
            selected.insert(0, "repo")
            tracing.log("repo added to the selection: deployment/n8n are built on it")
        h = _plan_hash(state["plan"])
        store.write_json("02_plan/approval.json", {"approved": True, "plan_hash": h, "selected": selected,
                                                   "note": resp.get("note", ""), "ts": tracing.now()})
        store.phase_io("approval", outputs={"selected": selected})
        store.set_phase("approval", "done")
        store.set_run(status="RUNNING", selected=selected)
        return {"decision": "approve", "approved": True, "approved_plan_hash": h, "selected": selected,
                "approval_note": resp.get("note", "")}


def route_after_approval(state) -> str:
    return "generate_gate" if state.get("decision") == "approve" else "human_revise"


@node("plan", inputs=("revision_feedback",), integrity=False)
def human_revise(state, store):
    plan = plan_agents.revise_plan(state["understanding"], state["data_profile"], state["plan"],
                                   state["revision_feedback"], "human")
    v = _save_plan(store, plan)
    tracing.log(f"Plan v{v}: revised from reviewer feedback")
    return {"plan": plan, "plan_round": 0, "decision": "", "approved": False}


# -------------------------------------------------------------------- step 3
def generate_gate(state):
    """Hard gate: generation is unreachable without approval of the CURRENT plan."""
    store = RunStore(state["run_dir"])
    if not state.get("approved") or state.get("approved_plan_hash") != _plan_hash(state["plan"]):
        store.set_run(status="FAILED", failure_reason="Generation attempted without approval of the current plan.")
        raise ApprovalRequired("Human approval of the current plan is required before generation.")
    # phases for unselected artifacts are marked skipped by their nodes
    return {}


def _write_raw_notebook(store, cells, version):
    nbformat.write(files.cells_to_notebook(cells), store.path("03_generation", "notebook", f"notebook_v{version}.ipynb"))


@node("gen_notebook", inputs=("plan",), only="notebook")
def gen_notebook(state, store):
    s, plan = get_settings(), state["plan"]
    notes = plan_agents.research("implementation details and libraries", {"plan": plan}) or state.get("research_notes", "")
    out = gen_agents.gen_notebook(state["understanding"], state["data_profile"], plan, notes)
    for rnd in range(s.notebook_validation_rounds + 1):
        v = validation.validate_notebook(plan, out["cells"])
        _write_raw_notebook(store, out["cells"], rnd + 1)
        store.write_json(f"03_generation/notebook/validation_v{rnd + 1}.json", {**v, "requirements": out.get("requirements", [])})
        tracing.log(f"Notebook validation round {rnd}: {'PASS' if v['passed'] else str(len(v['issues'])) + ' issue(s)'}")
        if v["passed"] or rnd == s.notebook_validation_rounds:
            break
        out = gen_agents.gen_notebook(state["understanding"], state["data_profile"], plan, notes,
                                      issues=v["issues"], previous=out)
    return {"artifacts": {"notebook_cells": out["cells"], "notebook_requirements": out.get("requirements", [])},
            "notebook_validation": v}


@node("gen_repo", inputs=("plan",), only="repo")
def gen_repo(state, store):
    a = state.get("artifacts", {})
    out = gen_agents.gen_repo(state["understanding"], state["data_profile"], state["plan"], a.get("notebook_cells", []))
    files.write_tree(store.root / "03_generation" / "repo", out["files"])
    tracing.log(f"Repository: {len(out['files'])} files")
    return {"artifacts": {"repo_files": out["files"]}}


@node("gen_deployment", inputs=("plan",), only="deployment")
def gen_deployment(state, store):
    out = gen_agents.gen_deployment(state["plan"], state["artifacts"]["repo_files"])
    files.write_tree(store.root / "03_generation" / "deployment", out["files"])
    return {"artifacts": {"deployment_files": out["files"]}}


@node("gen_n8n", inputs=("plan",), only="n8n")
def gen_n8n(state, store):
    a = state["artifacts"]
    wf = gen_agents.gen_n8n(state["understanding"], state["plan"], a["repo_files"], a.get("deployment_files", {}))["workflow"]
    store.write_json("03_generation/n8n/n8n_workflow.json", wf)
    return {"artifacts": {"n8n_workflow": wf}}


@node("gen_mentor", inputs=("plan",), only="mentor")
def gen_mentor(state, store):
    a = state.get("artifacts", {})
    out = gen_agents.gen_mentor(state["understanding"], state["plan"], a.get("notebook_cells", []))
    files.write_tree(store.root / "03_generation" / "mentor", out["files"])
    return {"artifacts": {"mentor_files": out["files"]}}


def gen_join(state):
    return {}


# -------------------------------------------------------------------- step 4
_ART_KEY = {"notebook": "notebook_cells", "repo": "repo_files", "deployment": "deployment_files",
            "n8n": "n8n_workflow", "mentor": "mentor_files"}


@node("execute_debug", autoend=False, integrity=False)
def run_checks(state, store):
    s, attempt = get_settings(), state.get("attempt", 0)
    a, ws = state.get("artifacts", {}), store.root / "04_execution" / "workspace"
    tracing.log(f"Attempt {attempt}: materialising and executing artifacts")
    files.materialize(ws, a)
    issues: list[dict] = []
    if "notebook_cells" in a:
        dep = execution.install_requirements(a.get("notebook_requirements", []))
        issues += dep
        if not dep:
            nb_issues, _ = execution.run_notebook(ws)
            issues += nb_issues
    if "repo_files" in a:
        issues += execution.check_repo(ws)
    if "deployment_files" in a:
        issues += checks.check_deployment(ws, a.get("repo_files", {}))
    if "n8n_workflow" in a:
        issues += checks.check_n8n(a["n8n_workflow"])
    if "mentor_files" in a:
        issues += checks.check_mentor(a["mentor_files"])

    att = store.root / "04_execution" / f"attempt_{attempt}"
    files.snapshot_workspace(ws, att / "artifacts")
    store.write_json(f"04_execution/attempt_{attempt}/issues.json", issues)
    try:
        dataset.verify_integrity(store, f"execution attempt {attempt}")
    except dataset.IntegrityError as e:
        store.set_phase("execute_debug", "failed", error=str(e))
        store.set_run(status="FAILED", failure_reason=f"INPUT INTEGRITY VIOLATION: {e}")
        return {"issues": issues, "status": "FAILED", "failure_reason": f"INPUT INTEGRITY VIOLATION: {e}"}

    tracing.log(f"Attempt {attempt}: {len(issues)} issue(s)")
    store.phase_io("execute_debug", outputs={"attempt": attempt, "issues": issues})
    if not issues:
        store.set_phase("execute_debug", "done", attempts=attempt + 1)
        return {"issues": [], "attempt": attempt}
    if attempt >= s.max_debug_iterations:
        reason = f"Artifacts still failing after {s.max_debug_iterations} debug/rebuild iterations."
        store.set_phase("execute_debug", "failed", error=reason)
        return {"issues": issues, "attempt": attempt, "status": "FAILED", "failure_reason": reason}
    return {"issues": issues, "attempt": attempt}


def route_after_checks(state) -> str:
    if state.get("status") == "FAILED":
        return "package"
    return "observations" if not state.get("issues") else "debug"


def _apply_patch(a: dict, patch: dict, selected: set) -> dict:
    new: dict = {}
    if "notebook" in selected and isinstance(patch.get("notebook_cells"), list) and patch["notebook_cells"]:
        new["notebook_cells"] = patch["notebook_cells"]
    if "notebook" in selected and patch.get("requirements_add"):
        new["notebook_requirements"] = sorted(set(a.get("notebook_requirements", []) + patch["requirements_add"]))
    for art in ("repo", "deployment", "mentor"):
        key = _ART_KEY[art]
        if art in selected and isinstance(patch.get(key), dict):
            merged = {**a.get(key, {}), **patch[key]}
            for gone in patch.get("delete_files", []):
                merged.pop(gone, None)
            new[key] = merged
    if "n8n" in selected and isinstance(patch.get("n8n_workflow"), dict):
        new["n8n_workflow"] = patch["n8n_workflow"]
    return new


@node("execute_debug", autoend=False, integrity=False)
def debug(state, store):
    a, issues, attempt = state["artifacts"], state["issues"], state.get("attempt", 0)
    affected = {i["artifact"] for i in issues}
    subset = {key: a.get(key) for art, key in _ART_KEY.items() if art in affected or (art == "notebook" and "dependencies" in affected)}
    if affected & {"notebook", "dependencies"}:
        subset["notebook_requirements"] = a.get("notebook_requirements", [])
    if affected & {"deployment", "n8n"}:
        subset["repo_files"] = a.get("repo_files")
    history = []
    for d in sorted((store.root / "04_execution").glob("attempt_*")):
        p = d / "debugger_patch.json"
        if p.exists():
            h = json.loads(p.read_text(encoding="utf-8"))
            history.append({"attempt": d.name, "diagnosis": h.get("diagnosis"), "fix": h.get("fix_summary")})
    patch = ex_agents.debug(issues, subset, state["plan"], state["data_profile"], history)
    store.write_json(f"04_execution/attempt_{attempt}/debugger_patch.json", patch)
    tracing.log(f"Debugger: {patch.get('diagnosis', '')}")
    return {"artifacts": _apply_patch(a, patch, set(state["selected"])), "attempt": attempt + 1}


# -------------------------------------------------------------------- step 5
def _cells_with_outputs(nb) -> list[dict]:
    res = []
    for c in nb.cells:
        outs = ""
        for o in c.get("outputs", []) if c.cell_type == "code" else []:
            if o.output_type == "stream":
                outs += o.text
            elif o.output_type in {"execute_result", "display_data"}:
                d = o.get("data", {})
                outs += ("[image output] " if "image/png" in d else "") + d.get("text/plain", "")
        res.append({"type": c.cell_type, "section_id": c.metadata.get("section_id", ""),
                    "source": c.source[:2500], "output": outs[:2500]})
    return res


@node("observations", inputs=("plan",), only="notebook")
def observations(state, store):
    ws = store.root / "04_execution" / "workspace"
    nb = nbformat.read(ws / "notebook.executed.ipynb", as_version=4)
    cells = _cells_with_outputs(nb)
    sections = [{"section_id": s["id"], "title": s["title"], "objective": s.get("objective", ""),
                 "cells": [c for c in cells if c["section_id"] == s["id"]]} for s in state["plan"]["sections"]]
    obs = ex_agents.observations(state["understanding"], state["plan"], sections)
    by_id = {o["section_id"]: o["markdown"] for o in obs.get("observations", [])}
    last = {c.metadata.get("section_id", ""): i for i, c in enumerate(nb.cells)}
    new_cells = []
    for i, c in enumerate(nb.cells):
        new_cells.append(c)
        sid = c.metadata.get("section_id", "")
        if last.get(sid) == i and sid in by_id:
            oc = nbformat.v4.new_markdown_cell(by_id[sid])
            oc.metadata.update(section_id=sid, observation=True)
            new_cells.append(oc)
    rec = nbformat.v4.new_markdown_cell(obs.get("recommendations_markdown", "## Business Recommendations"))
    rec.metadata.update(section_id="business_recommendations", observation=True)
    new_cells.append(rec)
    final = nbformat.v4.new_notebook(cells=new_cells, metadata=nb.metadata)
    nbformat.write(final, ws / "notebook.final.ipynb")
    r = state.get("checklist_round", 0)
    store.write_json(f"05_observations/observations_round_{r}.json", obs)
    nbformat.write(final, store.path("05_observations", f"notebook_round_{r}.ipynb"))
    return {}


@node("checklist", inputs=("plan",), only="notebook")
def checklist(state, store):
    ws = store.root / "04_execution" / "workspace"
    nb = nbformat.read(ws / "notebook.final.ipynb", as_version=4)
    report = validation.review_checklist(state["understanding"], state["plan"], _cells_with_outputs(nb))
    r = state.get("checklist_round", 0)
    store.write_json(f"06_checklist/round_{r}.json", report)
    tracing.log(f"Checklist round {r}: {'PASS' if report['passed'] else 'gaps'}")
    return {"checklist_report": report}


def route_after_checklist(state) -> str:
    rep = state.get("checklist_report") or {}
    if "notebook" not in state.get("selected", []) or rep.get("passed") or state.get("checklist_stop") \
            or state.get("checklist_round", 0) >= get_settings().checklist_fix_rounds:
        return "package"
    return "checklist_fix"


@node("checklist", inputs=("checklist_report",))
def checklist_fix(state, store):
    a, r = state["artifacts"], state.get("checklist_round", 0)
    ws = store.root / "04_execution" / "workspace"
    failed = [i for i in state["checklist_report"]["items"] if i.get("status") == "fail"]
    backup_cells, backup_reqs = list(a["notebook_cells"]), list(a.get("notebook_requirements", []))
    fix = ex_agents.fix_checklist(state["plan"], backup_cells, failed, backup_reqs)
    store.write_json(f"06_checklist/fix_round_{r}.json", fix)
    reqs = sorted(set(backup_reqs + fix.get("requirements_add", [])))
    files.materialize(ws, {"notebook_cells": fix["cells"]})
    execution.install_requirements(reqs)
    errs, _ = execution.run_notebook(ws)
    if errs:
        tracing.log("Checklist fix broke execution; reverting to last good notebook")
        files.materialize(ws, {"notebook_cells": backup_cells})
        execution.run_notebook(ws)
        store.write_json(f"06_checklist/fix_round_{r}_reverted.json", errs)
        return {"checklist_stop": True}
    return {"artifacts": {"notebook_cells": fix["cells"], "notebook_requirements": reqs}, "checklist_round": r + 1}


# -------------------------------------------------------------------- step 6
@node("package", integrity=True)
def package(state, store):
    status = "FAILED" if state.get("status") == "FAILED" else "COMPLETED"
    st = {**state, "status": status}
    out = packaging.package(store, st, get_settings().default_model)
    store.set_run(status=status, failure_reason=state.get("failure_reason", ""))
    tracing.log(f"Deliverables written to {out}" if status == "COMPLETED" else "Pipeline FAILED: raw files and debugging report written")
    return {"status": status}
