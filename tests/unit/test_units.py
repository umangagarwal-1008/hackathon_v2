import json
import zipfile

import pytest

from app import llm, tracing
from app.agents import REGISTRY
from app.prompts_skills import render
from app.settings import AGENT_NAMES, SKILLS_DIR, PROMPTS_DIR, get_settings
from app.tools import TOOLS, checks, dataset
from app.tracing import RunStore
from tests import stub_llm


def test_per_agent_model_and_effort_from_env(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "base-model")
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")
    monkeypatch.setenv("AGENT_DEBUGGER_MODEL", "big-model")
    monkeypatch.setenv("AGENT_DEBUGGER_REASONING_EFFORT", "high")
    s = get_settings()
    assert (s.agent("DEBUGGER").model, s.agent("DEBUGGER").reasoning_effort) == ("big-model", "high")
    assert (s.agent("PLANNER").model, s.agent("PLANNER").reasoning_effort) == ("base-model", "low")
    assert s.agent("DEBUGGER_REPAIR").model == "big-model"
    assert set(AGENT_NAMES) == set(REGISTRY)


def test_every_agent_prompt_skill_and_tool_exists():
    import app.agents  # noqa: F401
    for spec in REGISTRY.values():
        assert (PROMPTS_DIR / f"{spec.prompt}.md").exists(), spec.name
        for sk in spec.skills:
            assert (SKILLS_DIR / f"{sk}.md").exists(), (spec.name, sk)
        for t in spec.tools:
            assert t in TOOLS, (spec.name, t)


def test_template_hash_changes_with_prompt_or_skill_but_not_variables():
    _, _, h1 = render("analyzer", ("domain_analysis",), {"problem_md": "A", "data_profile": {}})
    _, _, h2 = render("analyzer", ("domain_analysis",), {"problem_md": "B", "data_profile": {}})
    _, _, h3 = render("analyzer", (), {"problem_md": "A", "data_profile": {}})
    assert h1 == h2 and h1 != h3
    system, _, _ = render("analyzer", ("domain_analysis",), {"problem_md": "A", "data_profile": {}})
    assert "Skill: domain_analysis" in system


def test_n8n_check():
    ok = {"nodes": [{"name": "a", "type": "t", "typeVersion": 1, "position": [0, 0], "parameters": {}},
                    {"name": "b", "type": "t", "typeVersion": 1, "position": [1, 0], "parameters": {}}],
          "connections": {"a": {"main": [[{"node": "b", "type": "main", "index": 0}]]}}}
    assert checks.check_n8n(ok) == []
    bad = {**ok, "connections": {"a": {"main": [[{"node": "ghost", "type": "main", "index": 0}]]}}}
    assert any("ghost" in i["message"] for i in checks.check_n8n(bad))
    assert checks.check_n8n({"nodes": []})


def test_deployment_lint_catches_missing_copy_source(tmp_path):
    d = tmp_path / "deployment"
    d.mkdir()
    (d / "Dockerfile").write_text("FROM python:3.12\nCOPY nothere.txt .\n")
    assert any("nothere.txt" in i["message"] for i in checks.check_deployment(tmp_path, {"main.py": ""}))


def test_integrity_detects_tampering(tmp_path):
    store = RunStore(tmp_path / "r")
    store.init_run("r")
    (tmp_path / "p.md").write_text("# p")
    with zipfile.ZipFile(tmp_path / "d.zip", "w") as z:
        z.writestr("a.csv", "x\n1\n")
    dataset.ingest_inputs(store, str(tmp_path / "p.md"), str(tmp_path / "d.zip"))
    assert dataset.verify_integrity(store, "t")
    f = dataset.workspace_data(store) / "a.csv"
    f.chmod(0o666)
    f.write_text("tampered")
    with pytest.raises(dataset.IntegrityError):
        dataset.verify_integrity(store, "t")


def test_notebook_validator_flags_deterministic_problems():
    from app import validation
    llm.set_source(stub_llm.stub)
    stub_llm.reset("happy")
    plan = stub_llm.PLAN
    bad = [{"type": "code", "section_id": "data_loading", "source": "df.to_csv(DATA_DIR / 'x.csv')\n!pip install x"}]
    res = validation.validate_notebook(plan, bad)
    msgs = " ".join(res["issues"])
    assert not res["passed"] and "markdown" in msgs and "pip" in msgs and "DATA_DIR" in msgs
    assert validation.validate_notebook(plan, stub_llm.GOOD)["passed"]


def test_events_and_phase_state_are_persisted_and_append_only(tmp_path):
    store = RunStore(tmp_path / "r")
    store.init_run("r")
    with tracing.use(store, "analyze"):
        store.set_phase("analyze", "running")
        tracing.log("hello")
        store.set_phase("analyze", "done")
    ev = store.events_since(0)
    assert [e["seq"] for e in ev] == [1, 2, 3] and ev[1]["message"] == "hello"
    assert store.events_since(2)[0]["seq"] == 3
    assert store.read_json("phases.json")["analyze"]["status"] == "done"
    assert store.next_version("02_plan", "plan") == 1


# ----------------------------------------------------------------- plan validation
import copy  # noqa: E402
import json as _json  # noqa: E402

MANIFEST = {"dataset/a.csv": "h"}


def _plan():
    return copy.deepcopy(stub_llm.PLAN)


def _issues(plan):
    from app import validation
    return " | ".join(validation.structure_issues(stub_llm.UNDERSTANDING, plan, MANIFEST))


def test_good_plan_passes_structure_check():
    assert _issues(_plan()) == ""


@pytest.mark.parametrize("mutate, expected", [
    (lambda p: p.pop("evaluation"), "Missing top-level field 'evaluation'"),
    (lambda p: p["sections"].insert(0, p["sections"].pop(1)), "Opening sections"),
    (lambda p: p["sections"].append(p["sections"].pop(5)), "Closing sections"),
    (lambda p: p["sections"][4].update(stage="setup"), "goes backwards"),
    (lambda p: p["sections"][2].update(datasets=["nope.csv"]), "unknown dataset file 'nope.csv'"),
    (lambda p: p["sections"][3].update(steps=["Impute nulls"]), "first step must be 'Not needed"),
    (lambda p: p["sections"][4]["steps"].append("DataFrame.append rows"), "Obsolete"),
    (lambda p: p["sections"][1]["libraries"].append("polars"), "missing from tech_stack"),
    (lambda p: p["tech_stack"].append({"library": "numpy", "purpose": "x", "why_current": "y"}), "not installed/imported in the setup"),
    (lambda p: p["tech_stack"][0].pop("why_current"), "missing 'why_current'"),
    (lambda p: p.update(agents=[{"name": "A", "role": "r", "tools": ["t"]}]), "agentic=false but agents/tools"),
    (lambda p: p["evaluation"]["metrics"][0].pop("business_kpi"), "missing 'business_kpi'"),
    (lambda p: p["evaluation"].pop("leakage_guards"), "evaluation.leakage_guards"),
    (lambda p: p.update(method_justification=[]), "Missing top-level field 'method_justification'"),
    (lambda p: p["sections"][4].update(stage="modelling"), "names no technique"),
])
def test_plan_structure_check_catches(mutate, expected):
    p = _plan()
    mutate(p)
    assert expected in _issues(p)


def test_agentic_plan_requires_defined_and_used_tools():
    p = _plan()
    p.update(agentic=True,
             agents=[{"name": "Planner", "role": "plans", "inputs": ["q"], "outputs": ["a"], "tools": ["search", "ghost"]}],
             tools=[{"name": "search", "purpose": "look up", "inputs": ["q"], "outputs": ["docs"], "used_by": ["Planner"]},
                    {"name": "idle", "purpose": "unused", "inputs": ["x"], "outputs": ["y"], "used_by": ["Planner"]}])
    msg = _issues(p)
    assert "undefined tool 'ghost'" in msg and "Tool idle is not used by any agent" in msg


def test_plan_validation_pass_rule_and_short_circuit():
    from app import validation
    calls = []

    def fake(review):
        def src(agent, system, user, cfg):
            calls.append(agent)
            return _json.dumps(review)
        return src

    ok = {k: {"verdict": "pass", "evidence": "e"} for k in validation.RUBRIC}
    minor = {"criterion": "solution_lifecycle", "severity": "minor", "section_id": "t1", "problem": "p", "fix": "f"}
    major = {**minor, "severity": "major"}
    run = lambda review, plan=None: (llm.set_source(fake(review)),  # noqa: E731
                                     validation.validate_plan(stub_llm.UNDERSTANDING, plan or _plan(), MANIFEST))[1]

    res = run({"rubric": ok, "issues": [minor], "summary": "s"})            # minors do not block
    assert res["passed"] and len(res["minor"]) == 1 and not res["issues"]
    res = run({"rubric": ok, "issues": [major], "summary": "s"})            # a major blocks
    assert not res["passed"] and "Fix: f" in res["issues"][0]
    res = run({"rubric": {**ok, "modern_tech_stack": {"verdict": "fail", "evidence": "old"}}, "issues": [], "summary": "s"})
    assert not res["passed"] and "modern_tech_stack" in res["issues"][0]    # failed criterion with no issue still blocks

    n = len(calls)
    bad = _plan()
    bad.pop("evaluation")
    res = run({"rubric": ok, "issues": [], "summary": "s"}, bad)            # structure failure -> LLM skipped
    assert res["structural"] and not res["passed"] and len(calls) == n


def test_obsolete_patterns_file_is_valid():
    import re
    from app import validation
    pats = validation._obsolete_patterns()
    assert len(pats) >= 5
    for p in pats:
        re.compile(p["pattern"])
        assert p["reason"] and p["use"]
