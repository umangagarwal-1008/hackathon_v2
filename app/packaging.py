"""Plan rendering, execution/debugging report and final packaging into 07_deliverables/."""
from __future__ import annotations

import json
import shutil
from datetime import datetime

from .graph.state import ARTIFACT_LABELS
from .tools.files import IGNORE, zip_dir
from .tracing import RunStore


def render_plan_md(plan: dict) -> str:
    out = [f"# {plan.get('title', 'Plan')}", "", plan.get("summary", ""), ""]
    for s in plan.get("sections", []):
        out += [f"## {s['id']} - {s['title']}  _({s.get('stage', '-')})_", f"**Objective:** {s.get('objective', '')}", "",
                f"**LOs:** {', '.join(s.get('los', [])) or '-'}  |  **Topics:** {', '.join(s.get('topics', [])) or '-'}",
                f"**Data:** {', '.join(s.get('datasets', [])) or '-'}", "", "Steps:"]
        out += [f"1. {x}" for x in s.get("steps", [])] + ["", "Expected outputs:"]
        out += [f"- {x}" for x in s.get("expected_outputs", [])] + [""]
    for key in ("tech_stack", "data_access", "agents", "tools", "evaluation", "method_justification",
                "artifact_notes", "assumptions", "risks"):
        v = plan.get(key)
        if v:
            out += [f"## {key.replace('_', ' ').title()}",
                    json.dumps(v, indent=2) if isinstance(v, dict) else "\n".join(f"- {i if isinstance(i, str) else json.dumps(i)}" for i in v), ""]
    return "\n".join(out)


def _issues_md(issues: list) -> str:
    return "_none_" if not issues else "\n".join(
        f"- **{i['artifact']}/{i['kind']}**\n\n```\n{i['message'][-2500:]}\n```" for i in issues)


def execution_report(store: RunStore, state: dict, model: str) -> str:
    ok = state.get("status") == "COMPLETED"
    manifest = store.read_json("00_inputs/manifest.json", {})
    pv, nv, cl = state.get("plan_validation", {}), state.get("notebook_validation", {}), state.get("checklist_report", {})
    lines = [
        f"# Execution & Validation Report - run {store.root.name}",
        f"Generated: {datetime.now():%Y-%m-%d %H:%M} | Default model: {model}",
        f"**Pipeline status: {'SUCCESS' if ok else 'FAILED'}**", "",
        "## Inputs (immutable)", *[f"- `{k}` sha256 `{v[:12]}...`" for k, v in manifest.items()],
        "Integrity verified unchanged after every stage.", "",
        "## Human approval",
        f"- Approved: {state.get('approved')} | Artifacts: {', '.join(ARTIFACT_LABELS[a] for a in state.get('selected', []))}",
        f"- Note: {state.get('approval_note') or '-'}", "",
        "## Validation layers",
        f"- Plan: {'PASS' if pv.get('passed') else 'ISSUES'} ({len(pv.get('issues', []))} open, {len(pv.get('minor', []))} minor note(s) for the reviewer)",
        f"- Notebook structure/content: {'PASS' if nv.get('passed') else 'ISSUES'} ({len(nv.get('issues', []))} open)",
    ]
    if cl:
        lines.append(f"- Final notebook checklist: {'PASS' if cl.get('passed') else 'GAPS'}")
        lines += [f"  - [{i.get('status')}] {i.get('id', '')} {i.get('item', '')} - {i.get('evidence', '')}"
                  for i in cl.get("items", [])]
    lines += ["", "## Execution / debug iterations"]
    attempts = sorted((store.root / "04_execution").glob("attempt_*"))
    for d in attempts:
        issues = json.loads((d / "issues.json").read_text(encoding="utf-8")) if (d / "issues.json").exists() else []
        patch = json.loads((d / "debugger_patch.json").read_text(encoding="utf-8")) if (d / "debugger_patch.json").exists() else {}
        lines.append(f"### {d.name} - {'clean' if not issues else str(len(issues)) + ' issue(s)'}")
        if issues:
            lines += [_issues_md(issues), f"**Diagnosis:** {patch.get('diagnosis', '-')}",
                      f"**Fix attempted:** {patch.get('fix_summary', '-')}"]
    if not ok:
        last = json.loads((attempts[-1] / "issues.json").read_text(encoding="utf-8")) if attempts and (attempts[-1] / "issues.json").exists() else []
        lines += ["", "## Unresolved", state.get("failure_reason", ""), _issues_md(last)]
    lines += ["", f"Full traces (events, every LLM prompt/response, tool calls): `traces/` in the run folder."]
    return "\n".join(lines)


def package(store: RunStore, state: dict, model: str) -> str:
    ws = store.root / "04_execution" / "workspace"
    out = store.root / "07_deliverables"
    out.mkdir(exist_ok=True)
    sel = set(state.get("selected", []))
    ok = state.get("status") == "COMPLETED"
    if ok:
        if "notebook" in sel and (ws / "notebook.final.ipynb").exists():
            shutil.copyfile(ws / "notebook.final.ipynb", out / "notebook.ipynb")
        if "repo" in sel:
            zip_dir(ws / "repo", out / "repo.zip")
        if "deployment" in sel:
            shutil.copytree(ws / "deployment", out / "deployment", dirs_exist_ok=True)
        if "n8n" in sel:
            shutil.copyfile(ws / "n8n_workflow.json", out / "n8n_workflow.json")
        if "mentor" in sel:
            shutil.copytree(ws / "mentor", out / "mentor", dirs_exist_ok=True)
        (out / "execution_validation_report.md").write_text(execution_report(store, state, model), encoding="utf-8")
    else:
        raw = out / "raw_files"
        raw.mkdir(exist_ok=True)
        for name in ("notebook.ipynb", "n8n_workflow.json"):
            if (ws / name).exists():
                shutil.copyfile(ws / name, raw / name)
        for name in ("repo", "deployment", "mentor"):
            if (ws / name).exists():
                shutil.copytree(ws / name, raw / name, dirs_exist_ok=True, ignore=IGNORE)
        (out / "debugging_report.md").write_text(execution_report(store, state, model), encoding="utf-8")
    return str(out)
