"""Validation layers (deterministic checks first, then an LLM reviewer).

Layer 1 plan | Layer 2 notebook structure+content | Layer 3 final notebook checklist."""
from __future__ import annotations

import re

from .agents import execution as ex_agents
from .agents import generation as gen_agents
from .agents import planning as plan_agents
from .prompts_skills import SEP  # noqa: F401
from .settings import PROMPTS_DIR, SKILLS_DIR


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


OPENING = ["problem_statement", "setup", "data_loading", "preprocessing"]
CLOSING = ["evaluation", "business_recommendations"]
FIXED_STAGE = {"problem_statement": "problem_framing", "setup": "setup", "data_loading": "data_access",
               "preprocessing": "preprocessing", "evaluation": "evaluation", "business_recommendations": "interpretation"}
STAGE_RANK = {"problem_framing": 0, "setup": 1, "data_access": 2, "preprocessing": 3,
              "eda": 4, "modelling": 5, "agents": 5, "evaluation": 6, "interpretation": 7}
REQUIRED_TOP = ("title", "summary", "sections", "tech_stack", "data_access", "evaluation",
                "method_justification", "artifact_notes")
RUBRIC = ("modern_tech_stack", "metric_business_alignment", "solution_lifecycle", "data_to_decision",
          "method_justification")


def _lib(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower().split("(")[0].split("==")[0].split(">=")[0])


def _missing(needles, haystack) -> list[str]:
    """Libraries in needles with no (substring-tolerant) match in haystack, e.g. sklearn ~ scikitlearn."""
    alias = {"sklearn": "scikitlearn", "cv2": "opencv", "pil": "pillow"}
    hay = {alias.get(h, h) for h in haystack}
    return sorted(n for n in needles if n and not any(alias.get(n, n) in h or h in alias.get(n, n) for h in hay if h))


def _obsolete_patterns() -> list[dict]:
    import yaml

    p = SKILLS_DIR / "obsolete_patterns.yaml"
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or []) if p.exists() else []


def _scan_text(plan: dict) -> list[tuple[str, str]]:
    """(location, text) pairs that are scanned for obsolete patterns. rejected_alternative is excluded."""
    out = []
    for s in plan.get("sections", []):
        out.append((f"section {s.get('id')}", " ; ".join(
            [str(s.get("title", ""))] + [str(x) for x in s.get("steps", [])] + [str(x) for x in s.get("libraries", [])])))
    for t in plan.get("tech_stack", []):
        out.append(("tech_stack", f"{t.get('library', '')} {t.get('purpose', '')}"))
    for f in (plan.get("data_access") or {}).get("files", []):
        out.append(("data_access", str(f.get("reader", ""))))
    return out


def structure_issues(understanding: dict, plan: dict, manifest: dict) -> list[str]:
    """Deterministic plan structure check (no LLM). Every message is actionable."""
    issues: list[str] = []
    if not isinstance(plan, dict):
        return ["Plan is not a JSON object."]
    for k in REQUIRED_TOP:
        if not plan.get(k):
            issues.append(f"Missing top-level field '{k}'.")
    sections = plan.get("sections") or []
    if not sections:
        return issues + ["Plan has no sections."]
    ids = [s.get("id") for s in sections]
    if len(set(ids)) != len(ids):
        issues.append("Section ids are not unique.")

    # skeleton order
    if ids[:4] != OPENING:
        issues.append(f"Opening sections must be {OPENING} in order; found {ids[:4]}.")
    if ids[-2:] != CLOSING:
        issues.append(f"Closing sections must be {CLOSING} in order; found {ids[-2:]}.")
    middle = [i for i in ids if i not in OPENING and i not in CLOSING]
    if not middle:
        issues.append("No case-specific sections (t1..tn) between preprocessing and evaluation.")
    for i in middle:
        if not re.fullmatch(r"t\d+", str(i)):
            issues.append(f"Case-specific section id '{i}' must look like t1, t2, ...")
    if ids[4:-2] != [i for i in ids if i in middle] or any(i in OPENING + CLOSING for i in ids[4:-2]):
        issues.append("Fixed sections appear out of place among the case-specific sections.")

    # required fields, stage order
    last_rank = -1
    for s in sections:
        sid = s.get("id", "?")
        for key in ("id", "title", "objective", "stage", "steps", "expected_outputs"):
            if not s.get(key):
                issues.append(f"Section {sid} is missing '{key}'.")
        st = s.get("stage")
        if st and st not in STAGE_RANK:
            issues.append(f"Section {sid} has unknown stage '{st}'.")
        elif st:
            if sid in FIXED_STAGE and FIXED_STAGE[sid] != st:
                issues.append(f"Section {sid} must have stage '{FIXED_STAGE[sid]}', not '{st}'.")
            if STAGE_RANK[st] < last_rank:
                issues.append(f"Section {sid} (stage '{st}') goes backwards in the lifecycle order.")
            last_rank = max(last_rank, STAGE_RANK[st])

    # LO / topic coverage
    covered = {lo for s in sections for lo in s.get("los", [])}
    for lo in understanding.get("learning_outcomes", []):
        if lo.get("id") not in covered:
            issues.append(f"Learning outcome {lo.get('id')} is not mapped to any section.")
    plan_topics = [_norm(t) for s in sections for t in s.get("topics", [])]
    for t in understanding.get("topics", []):
        name = t if isinstance(t, str) else t.get("topic", "")
        subs = [] if isinstance(t, str) else t.get("subtopics", [])
        for item in [name, *subs]:
            n = _norm(item)
            if n and not any(n in x or x in n for x in plan_topics if x):
                issues.append(f"Topic/subtopic not covered: {item}")

    # data access
    data_files = {k.removeprefix("dataset/") for k in manifest if k.startswith("dataset/")}
    used = {f for s in sections for f in s.get("datasets", [])}
    for s in sections:
        for f in s.get("datasets", []):
            if f not in data_files:
                issues.append(f"Section {s.get('id')} references unknown dataset file '{f}'.")
    da = plan.get("data_access") or {}
    loading = next((s for s in sections if s.get("id") == "data_loading"), {})
    for f in da.get("files", []):
        for key in ("path", "format", "reader"):
            if not f.get(key):
                issues.append(f"data_access file {f.get('path', '?')} is missing '{key}'.")
        if f.get("path") not in data_files:
            issues.append(f"data_access lists unknown file '{f.get('path')}'.")
        elif f.get("path") not in loading.get("datasets", []):
            issues.append(f"data_loading section must list '{f.get('path')}' in its datasets.")
    if not da.get("files"):
        issues.append("data_access.files is empty.")
    if not isinstance(da.get("preprocessing_needed"), bool):
        issues.append("data_access.preprocessing_needed must be true or false.")
    else:
        pre = next((s for s in sections if s.get("id") == "preprocessing"), {})
        first = str((pre.get("steps") or [""])[0]).lower().strip()
        if not da["preprocessing_needed"] and not first.startswith("not needed"):
            issues.append("preprocessing_needed is false: the preprocessing section's first step must be 'Not needed: <reason>'.")
        if da["preprocessing_needed"] and first.startswith("not needed"):
            issues.append("preprocessing_needed is true but the preprocessing section says 'Not needed'.")
    for f in sorted(data_files - used):
        issues.append(f"Dataset file '{f}' is not used by any section (use it or state why in assumptions).")

    # tech stack
    stack = plan.get("tech_stack") or []
    for t in stack:
        for key in ("library", "purpose", "why_current"):
            if not t.get(key):
                issues.append(f"tech_stack entry {t.get('library', '?')} is missing '{key}'.")
    stack_libs = {_lib(t.get("library", "")) for t in stack}
    sec_libs = {_lib(x) for s in sections for x in s.get("libraries", [])}
    for x in _missing(sec_libs, stack_libs):
        issues.append(f"Library '{x}' is used in a section but missing from tech_stack.")
    setup_libs = {_lib(x) for s in sections if s.get("id") == "setup" for x in s.get("libraries", [])}
    for x in _missing(stack_libs, setup_libs):
        issues.append(f"tech_stack library '{x}' is not installed/imported in the setup section.")
    for pat in _obsolete_patterns():
        rx = re.compile(pat["pattern"], re.I)
        for where, text in _scan_text(plan):
            m = rx.search(text)
            if m:
                issues.append(f"Obsolete: '{m.group(0)}' in {where} - {pat['reason']}. Use {pat['use']}.")
                break

    # agents and tools
    agents, tools = plan.get("agents") or [], plan.get("tools") or []
    if not isinstance(plan.get("agentic"), bool):
        issues.append("'agentic' must be true or false.")
    agentic_text = " ".join(str(understanding.get(k, "")) for k in ("solution_approach", "what_to_build")).lower()
    if plan.get("agentic") is False and re.search(r"\bagent", agentic_text):
        issues.append("The solution approach mentions agents but the plan has agentic=false.")
    if plan.get("agentic"):
        if not agents or not tools:
            issues.append("agentic=true requires non-empty 'agents' and 'tools'.")
        tool_names = {t.get("name") for t in tools}
        agent_names = {a.get("name") for a in agents}
        for a in agents:
            for key in ("name", "role", "tools"):
                if not a.get(key):
                    issues.append(f"Agent {a.get('name', '?')} is missing '{key}'.")
            for t in a.get("tools", []):
                if t not in tool_names:
                    issues.append(f"Agent {a.get('name')} uses undefined tool '{t}'.")
        used_tools = {t for a in agents for t in a.get("tools", [])}
        for t in tools:
            for key in ("name", "purpose", "inputs", "outputs", "used_by"):
                if not t.get(key):
                    issues.append(f"Tool {t.get('name', '?')} is missing '{key}'.")
            if t.get("name") not in used_tools:
                issues.append(f"Tool {t.get('name')} is not used by any agent.")
            for a in t.get("used_by", []):
                if a not in agent_names:
                    issues.append(f"Tool {t.get('name')} is used_by unknown agent '{a}'.")
    elif agents or tools:
        issues.append("agentic=false but agents/tools are defined; set agentic=true or empty them.")

    # evaluation
    ev = plan.get("evaluation") or {}
    if not ev.get("metrics"):
        issues.append("evaluation.metrics is empty.")
    for m in ev.get("metrics", []):
        for key in ("name", "business_kpi", "why_it_bridges", "target"):
            if not m.get(key):
                issues.append(f"Metric {m.get('name', '?')} is missing '{key}'.")
    for key in ("baseline", "method", "leakage_guards"):
        if not ev.get(key):
            issues.append(f"evaluation.{key} is missing.")

    # methods
    mj = plan.get("method_justification") or []
    for m in mj:
        for key in ("technique", "solves", "alternatives_considered"):
            if not m.get(key):
                issues.append(f"method_justification '{m.get('technique', '?')}' is missing '{key}'.")
    techs = [_norm(m.get("technique", "")) for m in mj if m.get("technique")]
    for s in sections:
        if s.get("stage") in {"modelling", "agents"}:
            text = _norm(str(s.get("title", "")) + " " + " ".join(map(str, s.get("steps", []))))
            if not any(t and t in text for t in techs):
                issues.append(f"Section {s.get('id')} ({s.get('stage')}) names no technique listed in method_justification.")
    return issues


def _fmt(i: dict) -> str:
    return (f"[{i.get('criterion', '?')} | {i.get('severity', '?')} | {i.get('section_id', '-')}] "
            f"{i.get('problem', '')} -> Fix: {i.get('fix', '')}")


def validate_plan(understanding: dict, plan: dict, manifest: dict) -> dict:
    """Layer 1. Structure check runs first; if it fails the LLM rubric is skipped (saves cost) and the
    plan goes straight to revision. Passes when there are no structural issues and no blocker/major
    reviewer issues; minor issues are returned in `minor` for the human approval step."""
    structural = structure_issues(understanding, plan, manifest)
    if structural:
        return {"passed": False, "issues": structural, "minor": [], "rubric": {}, "structural": True,
                "reviewer_summary": "Structure check failed; LLM review skipped."}
    review = plan_agents.PLAN_VALIDATOR.run(understanding=understanding, plan=plan, deterministic_issues=[])
    rubric = review.get("rubric") or {}
    found = [i for i in review.get("issues", []) if isinstance(i, dict)]
    blocking = [_fmt(i) for i in found if i.get("severity") in {"blocker", "major"}]
    minor = [_fmt(i) for i in found if i.get("severity") not in {"blocker", "major"}]
    for name in RUBRIC:
        r = rubric.get(name) or {}
        if r.get("verdict") == "fail" and not any(i.get("criterion") == name and i.get("severity") in {"blocker", "major"}
                                                  for i in found):
            blocking.append(f"[{name} | major | -] Criterion failed: {r.get('evidence', '')}")
    return {"passed": not blocking, "issues": blocking, "minor": minor, "rubric": rubric, "structural": False,
            "reviewer_summary": review.get("summary", "")}


_ABS = re.compile(r"""["'](?:[A-Za-z]:[\\/]|/(?:home|Users|content|mnt|tmp)/)""")


def validate_notebook(plan: dict, cells: list[dict]) -> dict:
    if not cells:
        return {"passed": False, "issues": ["Notebook has no cells."]}
    issues: list[str] = []
    if cells[0].get("type") != "markdown":
        issues.append("First cell must be a markdown title/overview cell.")
    plan_ids = [s["id"] for s in plan.get("sections", [])]
    present = {c.get("section_id") for c in cells}
    issues += [f"Plan section '{p}' missing from notebook." for p in plan_ids if p not in present]
    order = [c.get("section_id") for c in cells if c.get("section_id") in plan_ids]
    firsts = [x for i, x in enumerate(order) if x not in order[:i]]
    if firsts != [p for p in plan_ids if p in firsts]:
        issues.append("Notebook sections are not in the approved plan order.")
    code = "\n".join(c.get("source", "") for c in cells if c.get("type") == "code")
    if "DATA_DIR" not in code:
        issues.append("Code must locate data via the DATA_DIR environment variable.")
    if _ABS.search(code):
        issues.append("Hard-coded absolute path found in code cells.")
    if re.search(r"^\s*[!%]pip\s", code, re.M):
        issues.append("Do not pip-install inside the notebook; list packages in 'requirements'.")
    if re.search(r"""(to_csv|to_excel|to_parquet)\([^)\n]*DATA_DIR|open\([^)\n]*DATA_DIR[^)\n]*,\s*['"][wa]""", code):
        issues.append("Code appears to write into DATA_DIR; the dataset must never be modified.")
    for i, c in enumerate(cells):
        if not str(c.get("source", "")).strip():
            issues.append(f"Cell {i} is empty.")
        if c.get("type") not in {"markdown", "code"}:
            issues.append(f"Cell {i} has invalid type '{c.get('type')}'.")
    if sum(c.get("type") == "markdown" for c in cells) / len(cells) < 0.3:
        issues.append("Too little explanatory markdown for the learner profile (<30% of cells).")
    review = gen_agents.NOTEBOOK_VALIDATOR.run(plan=plan, cells=cells, deterministic_issues=issues)
    issues += [f"[reviewer] {i}" for i in review.get("issues", [])]
    return {"passed": not issues, "issues": issues, "reviewer_summary": review.get("summary", "")}


def review_checklist(understanding: dict, plan: dict, notebook: list[dict]) -> dict:
    checklist = (PROMPTS_DIR / "final_notebook_checklist.md").read_text(encoding="utf-8")
    report = ex_agents.review_checklist(checklist, understanding, plan, notebook)
    items = report.get("items", [])
    report["passed"] = bool(items) and all(i.get("status") in {"pass", "n/a"} for i in items)
    return report
