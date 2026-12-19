"""End-to-end regression tests: the REAL LangGraph pipeline, real notebook/repo execution,
LLM answers replayed from recorded cassettes (tests/fixtures/cassettes). Offline and deterministic.
If a prompt/skill changes these fail with CassetteMiss - run `python -m tests.record_cassettes`."""
import json
import zipfile

import nbformat
import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.graph import nodes
from app.graph.builder import build_graph
from app.tracing import LAYOUT, RunStore
from tests.harness import make_inputs, run_to_end

ALL = ["mentor", "notebook", "repo", "deployment", "n8n"]


def _status(store):
    return store.read_json("run.json")["status"]


def test_happy_path_all_artifacts(tmp_path, replay):
    replay("happy")
    store, _, _ = run_to_end(tmp_path, ALL)
    root = store.root
    assert _status(store) == "COMPLETED"

    # modular run folder
    for d in LAYOUT:
        assert (root / d).is_dir(), d
    assert (root / "00_inputs/manifest.json").exists()
    assert (root / "01_analysis/understanding.json").exists()
    assert (root / "02_plan/plan_v1.json").exists() and (root / "02_plan/validation_v1.json").exists()
    assert (root / "02_plan/approval.json").exists()
    v1 = store.read_json("02_plan/validation_v1.json")
    assert v1["passed"] and len(v1["minor"]) == 1 and set(v1["rubric"]) >= {"modern_tech_stack", "solution_lifecycle"}
    for sub in ("notebook", "repo", "deployment", "n8n", "mentor"):
        assert any((root / "03_generation" / sub).iterdir()), sub

    # execute -> fail -> debug -> fix (attempt_0 had issues, attempt_1 clean)
    a0 = json.loads((root / "04_execution/attempt_0/issues.json").read_text())
    a1 = json.loads((root / "04_execution/attempt_1/issues.json").read_text())
    assert a0 and a0[0]["artifact"] == "notebook" and a1 == []
    assert (root / "04_execution/attempt_0/debugger_patch.json").exists()
    assert (root / "05_observations/observations_round_0.json").exists()
    assert (root / "06_checklist/round_0.json").exists()

    # deliverables
    out = root / "07_deliverables"
    nb = nbformat.read(out / "notebook.ipynb", as_version=4)
    assert any(c.metadata.get("observation") for c in nb.cells)
    assert "Business Recommendations" in nb.cells[-1].source
    assert any("Traceback" in str(o) for c in nb.cells for o in c.get("outputs", [])) is False
    with zipfile.ZipFile(out / "repo.zip") as z:
        assert {"main.py", "requirements.txt"} <= set(z.namelist())
    assert (out / "deployment/Dockerfile").exists() and (out / "n8n_workflow.json").exists()
    assert (out / "mentor/mentor_callouts.md").exists()
    assert "SUCCESS" in (out / "execution_validation_report.md").read_text()

    # phases and traces
    phases = store.read_json("phases.json")
    assert all(p["status"] == "done" for p in phases.values()), {k: v["status"] for k, v in phases.items()}
    assert list((root / "traces/llm_calls").rglob("*.json")), "LLM calls must be traced"
    events = store.events_since(0)
    assert {"phase", "log", "llm", "tool"} <= {e["type"] for e in events}
    assert (root / "traces/phases/analyze.json").exists()

    # inputs untouched
    from app.tools.dataset import verify_integrity
    assert verify_integrity(store, "test")


def test_only_selected_artifacts_are_generated(tmp_path, replay):
    replay("checklist_fix")
    store, _, _ = run_to_end(tmp_path, ["notebook"])
    phases = store.read_json("phases.json")
    for p in ("gen_repo", "gen_deployment", "gen_n8n", "gen_mentor"):
        assert phases[p]["status"] == "skipped", p
    assert not (store.root / "07_deliverables/repo.zip").exists()


def test_fails_after_five_debug_iterations(tmp_path, replay):
    replay("unfixable")
    store, _, _ = run_to_end(tmp_path, ["notebook"])
    root = store.root
    assert _status(store) == "FAILED"
    assert len(list((root / "04_execution").glob("attempt_*"))) == 6  # first run + 5 fix cycles
    assert len(list(root.glob("04_execution/attempt_*/debugger_patch.json"))) == 5
    assert store.read_json("phases.json")["execute_debug"]["status"] == "failed"
    out = root / "07_deliverables"
    assert (out / "raw_files/notebook.ipynb").exists()
    report = (out / "debugging_report.md").read_text()
    assert "FAILED" in report and "Unresolved" in report and "Diagnosis" in report


def test_checklist_failure_triggers_fix_round(tmp_path, replay):
    replay("checklist_fix")
    store, _, _ = run_to_end(tmp_path, ["notebook"])
    r0 = store.read_json("06_checklist/round_0.json")
    r1 = store.read_json("06_checklist/round_1.json")
    assert r0["passed"] is False and r1["passed"] is True
    assert (store.root / "06_checklist/fix_round_0.json").exists()
    assert _status(store) == "COMPLETED"


def test_human_feedback_revises_plan_and_reapproval_is_required(tmp_path, replay):
    replay("revise")
    store, _, _ = run_to_end(tmp_path, ["notebook"], revise_first="Please add a section on data quality.")
    root = store.root
    assert (root / "02_plan/plan_v2.json").exists()
    assert (root / "02_plan/human_feedback_v1.json").exists()
    assert (root / "02_plan/validation_v2.json").exists()
    assert _status(store) == "COMPLETED"


def test_structure_failure_skips_llm_review_and_auto_revises(tmp_path, replay):
    replay("plan_fix")
    store, _, _ = run_to_end(tmp_path, ["notebook"])
    root = store.root
    v1 = store.read_json("02_plan/validation_v1.json")
    v2 = store.read_json("02_plan/validation_v2.json")
    assert v1["passed"] is False and v1["structural"] is True
    assert any("evaluation" in i for i in v1["issues"]) and any("Obsolete" in i for i in v1["issues"])
    assert v1["rubric"] == {}                                   # LLM rubric skipped
    assert v2["passed"] is True and v2["structural"] is False and v2["minor"]
    assert (root / "02_plan/plan_v2.json").exists()
    assert _status(store) == "COMPLETED"


def test_generation_is_blocked_until_human_approves(tmp_path, replay):
    replay("happy")
    graph = build_graph(MemorySaver())
    md, zp = make_inputs(tmp_path)
    store = RunStore(tmp_path / "run1")
    store.init_run("run1")
    cfg = {"configurable": {"thread_id": "run1"}, "recursion_limit": 300}
    graph.invoke({"run_dir": str(store.root), "md_path": str(md), "zip_path": str(zp), "artifacts": {}}, cfg)

    assert graph.get_state(cfg).next == ("approval",)
    assert _status(store) == "WAITING_APPROVAL"
    assert store.read_json("phases.json")["approval"]["status"] == "waiting"
    assert not any((store.root / "03_generation").iterdir())  # nothing generated yet

    # even if the graph were pushed forward without approval the gate refuses
    with pytest.raises(nodes.ApprovalRequired):
        nodes.generate_gate({"run_dir": str(store.root), "approved": False, "plan": {}})
    # and approving then editing the plan voids the approval
    with pytest.raises(nodes.ApprovalRequired):
        nodes.generate_gate({"run_dir": str(store.root), "approved": True, "approved_plan_hash": "x", "plan": {"a": 1}})


def test_cassette_miss_when_prompt_changes(tmp_path, replay, monkeypatch):
    replay("happy")
    from app import prompts_skills

    original = prompts_skills._read
    monkeypatch.setattr(prompts_skills, "_read",
                        lambda folder, name: original(folder, name) + ("\nEDITED" if name == "analyzer" else ""))
    with pytest.raises(Exception) as e:
        run_to_end(tmp_path, ALL)
    assert "No recorded response" in str(e.value)
    assert _status(RunStore(tmp_path / "run1")) == "FAILED"
