"""Artifact file tools: write generated artifacts to disk, notebook building, zipping."""
from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import nbformat

from . import tool

IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc")


def cells_to_notebook(cells: list[dict]) -> nbformat.NotebookNode:
    nb = nbformat.v4.new_notebook()
    nb.metadata["kernelspec"] = {"display_name": "Python 3", "language": "python", "name": "python3"}
    for c in cells:
        cell = nbformat.v4.new_code_cell(c["source"]) if c["type"] == "code" else nbformat.v4.new_markdown_cell(c["source"])
        cell.metadata["section_id"] = c.get("section_id", "")
        nb.cells.append(cell)
    return nb


def write_tree(root: Path, files: dict[str, str]) -> None:
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    for rel, content in files.items():
        target = (root / rel).resolve()
        if root.resolve() not in target.parents:
            raise ValueError(f"Artifact path escapes its folder: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


@tool("write_artifacts", "Write in-memory artifacts (notebook cells, repo/deployment/mentor files, n8n) to a folder.")
def materialize(base: Path, artifacts: dict) -> None:
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    if "notebook_cells" in artifacts:
        nbformat.write(cells_to_notebook(artifacts["notebook_cells"]), base / "notebook.ipynb")
    for key, folder in (("repo_files", "repo"), ("deployment_files", "deployment"), ("mentor_files", "mentor")):
        if key in artifacts:
            write_tree(base / folder, artifacts[key])
    if "n8n_workflow" in artifacts:
        (base / "n8n_workflow.json").write_text(json.dumps(artifacts["n8n_workflow"], indent=2), encoding="utf-8")


def snapshot_workspace(ws: Path, dest: Path) -> None:
    """Copy everything except the (large, read-only) data folder."""
    dest.mkdir(parents=True, exist_ok=True)
    for p in ws.iterdir():
        if p.name == "data":
            continue
        if p.is_dir():
            shutil.copytree(p, dest / p.name, dirs_exist_ok=True, ignore=IGNORE)
        else:
            shutil.copyfile(p, dest / p.name)


def zip_dir(src: Path, dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(Path(src).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts:
                zf.write(p, p.relative_to(src).as_posix())
