"""Execution tools: install requirements, run notebook, run repo. Each returns a list of issues:
{"artifact", "kind", "message"}."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import nbformat
from nbclient import NotebookClient
from nbclient.exceptions import CellExecutionError

from ..settings import Settings, get_settings
from .. import tracing
from . import tool

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def issue(artifact: str, kind: str, message: str) -> dict:
    return {"artifact": artifact, "kind": kind, "message": _ANSI.sub("", message)[-6000:]}


def _env(ws: Path) -> dict:
    env = os.environ.copy()
    env["DATA_DIR"] = str((ws / "data").resolve())
    env["MPLBACKEND"] = "Agg"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


@tool("install_requirements", "pip-install packages the generated artifacts need.")
def install_requirements(reqs: list[str], s: Settings | None = None, log=None) -> list[dict]:
    s = s or get_settings()
    reqs = [r.strip() for r in reqs if r and r.strip()]
    if not reqs or not s.auto_install:
        return []
    (log or tracing.log)(f"installing: {', '.join(reqs)}")
    p = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", *reqs], capture_output=True, text=True
    )
    if p.returncode:
        return [issue("dependencies", "install", p.stderr or p.stdout)]
    return []


# ---------------------------------------------------------------- notebook
@tool("execute_notebook", "Execute notebook.ipynb top to bottom in a Jupyter kernel.")
def run_notebook(ws: Path, s: Settings | None = None) -> tuple[list[dict], Path]:
    s = s or get_settings()
    src = ws / "notebook.ipynb"
    out = ws / "notebook.executed.ipynb"
    nb = nbformat.read(src, as_version=4)
    old_env = dict(os.environ)
    os.environ.update(_env(ws))
    issues: list[dict] = []
    try:
        NotebookClient(
            nb, timeout=s.notebook_cell_timeout_s, kernel_name="python3",
            resources={"metadata": {"path": str(ws)}},
        ).execute()
    except CellExecutionError as e:
        issues.append(issue("notebook", "runtime", str(e)))
    except Exception as e:
        issues.append(issue("notebook", "kernel", f"{type(e).__name__}: {e}"))
    finally:
        os.environ.clear()
        os.environ.update(old_env)
        nbformat.write(nb, out)
    return issues, out


# -------------------------------------------------------------------- repo
@tool("run_repo", "Compile, install, run main.py and pytest for the generated repo.")
def check_repo(ws: Path, s: Settings | None = None) -> list[dict]:
    s = s or get_settings()
    repo = ws / "repo"
    issues: list[dict] = []
    if not (repo / "main.py").exists():
        return [issue("repo", "structure", "Repo must have a main.py entry point.")]
    if not (repo / "requirements.txt").exists():
        issues.append(issue("repo", "structure", "Repo must have requirements.txt."))
    for f in repo.rglob("*.py"):
        try:
            compile(f.read_text(encoding='utf-8'), str(f), 'exec')
        except SyntaxError as e:
            issues.append(issue("repo", "syntax", f"{f.relative_to(repo)}: {e.msg}"))
    if issues:
        return issues
    if (repo / "requirements.txt").exists():
        reqs = [l for l in (repo / "requirements.txt").read_text().splitlines() if l.strip() and not l.startswith("#")]
        issues += install_requirements(reqs, s)
        if issues:
            return issues
    env = _env(ws)
    try:
        p = subprocess.run(
            [sys.executable, "main.py"], cwd=repo, env=env, capture_output=True, text=True,
            timeout=s.repo_run_timeout_s,
        )
        if p.returncode:
            issues.append(issue("repo", "runtime", f"main.py exit {p.returncode}\n{p.stdout[-1500:]}\n{p.stderr}"))
    except subprocess.TimeoutExpired:
        issues.append(issue("repo", "timeout", f"main.py exceeded {s.repo_run_timeout_s}s"))
    if not issues and (repo / "tests").is_dir():
        p = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x"], cwd=repo, env=env, capture_output=True, text=True,
            timeout=s.repo_run_timeout_s,
        )
        if p.returncode:
            issues.append(issue("repo", "tests", p.stdout[-3000:] + p.stderr[-1000:]))
    return issues


