"""Static checks for deployment files, n8n workflow and mentor material."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import tool
from .execution import issue


@tool("lint_deployment", "Static checks of Dockerfile/YAML/python deployment files.")
def check_deployment(ws: Path, repo_files: dict) -> list[dict]:
    dep = ws / "deployment"
    issues: list[dict] = []
    files = [p for p in dep.rglob("*") if p.is_file()]
    if not files:
        return [issue("deployment", "structure", "No deployment files generated.")]
    for p in files:
        rel = p.relative_to(dep).as_posix()
        text = p.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            issues.append(issue("deployment", "empty", f"{rel} is empty."))
        if p.suffix == ".py":
            try:
                compile(p.read_text(encoding='utf-8'), str(p), 'exec')
            except SyntaxError as e:
                issues.append(issue("deployment", "syntax", f"{rel}: {e.msg}"))
        if p.suffix in {".yml", ".yaml"}:
            try:
                import yaml

                yaml.safe_load(text)
            except Exception as e:
                issues.append(issue("deployment", "yaml", f"{rel}: {e}"))
        if p.name.lower().startswith("dockerfile"):
            if not re.search(r"^\s*FROM\s", text, re.M):
                issues.append(issue("deployment", "dockerfile", f"{rel}: missing FROM."))
            for m in re.finditer(r"^\s*COPY\s+(\S+)\s", text, re.M):
                src = m.group(1)
                if src.startswith("--") or src in {".", "./"} or "*" in src:
                    continue
                if src not in repo_files and not any(k.startswith(src.rstrip("/") + "/") for k in repo_files) \
                        and not (dep / src).exists():
                    issues.append(issue("deployment", "dockerfile", f"{rel}: COPY source '{src}' not in repo or deployment files."))
    return issues


# --------------------------------------------------------------------- n8n
@tool("validate_n8n", "Structural validation of an n8n workflow JSON.")
def check_n8n(workflow: dict) -> list[dict]:
    issues: list[dict] = []
    nodes = workflow.get("nodes")
    conns = workflow.get("connections")
    if not isinstance(nodes, list) or not nodes:
        return [issue("n8n", "structure", "Workflow needs a non-empty 'nodes' list.")]
    if not isinstance(conns, dict):
        issues.append(issue("n8n", "structure", "Workflow needs a 'connections' object."))
        conns = {}
    names = [n.get("name") for n in nodes]
    if len(set(names)) != len(names):
        issues.append(issue("n8n", "structure", "Node names must be unique."))
    for n in nodes:
        for key in ("name", "type", "position", "parameters"):
            if key not in n:
                issues.append(issue("n8n", "structure", f"Node {n.get('name', '?')} missing '{key}'."))
        if "typeVersion" not in n:
            issues.append(issue("n8n", "structure", f"Node {n.get('name', '?')} missing 'typeVersion'."))
    for src, outs in conns.items():
        if src not in names:
            issues.append(issue("n8n", "connections", f"Connection source '{src}' is not a node."))
        for branch in outs.get("main", []):
            for link in branch or []:
                if link.get("node") not in names:
                    issues.append(issue("n8n", "connections", f"Connection target '{link.get('node')}' is not a node."))
    try:
        json.dumps(workflow)
    except TypeError as e:
        issues.append(issue("n8n", "json", str(e)))
    return issues


@tool("check_mentor", "Non-empty/structure check of mentor material.")
def check_mentor(files: dict) -> list[dict]:
    if not files or not any(v.strip() for v in files.values()):
        return [issue("mentor", "empty", "No mentor callout content generated.")]
    if not any("callout" in k.lower() for k in files):
        return [issue("mentor", "structure", "Expected a mentor_callouts*.md file.")]
    return []
