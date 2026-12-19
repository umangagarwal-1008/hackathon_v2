"""Input ingestion, dataset profiling and the input-integrity guard.

The problem MD and dataset are fixed inputs: hashed on ingest, made read-only, and
re-verified after every stage."""
from __future__ import annotations

import hashlib
import os
import shutil
import stat
import zipfile
from pathlib import Path

import pandas as pd

from ..tracing import RunStore
from . import tool


class IntegrityError(RuntimeError):
    pass


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _hash_tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _lock(path: Path) -> None:
    for p in path.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IREAD)


def _safe_extract(zip_path: Path, dest: Path) -> None:
    dest = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for m in zf.infolist():
            t = (dest / m.filename).resolve()
            if dest not in t.parents and t != dest:
                raise ValueError(f"Unsafe path in ZIP: {m.filename}")
        zf.extractall(dest)
    for p in [p for p in dest.rglob("*") if "__MACOSX" in p.parts or p.name == ".DS_Store"]:
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def workspace_data(store: RunStore) -> Path:
    return store.root / "04_execution" / "workspace" / "data"


@tool("ingest_inputs", "Copy problem MD + dataset ZIP into the run, hash and lock them read-only.")
def ingest_inputs(store: RunStore, md_path: str, zip_path: str) -> dict:
    inp = store.root / "00_inputs"
    ds = inp / "dataset"
    ds.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(md_path, inp / "problem.md")
    shutil.copyfile(zip_path, inp / "dataset.zip")
    _safe_extract(Path(zip_path), ds)
    shutil.copytree(ds, workspace_data(store), dirs_exist_ok=True)
    manifest = {f"dataset/{k}": v for k, v in _hash_tree(ds).items()}
    manifest["problem.md"] = _sha(inp / "problem.md")
    manifest["dataset.zip"] = _sha(inp / "dataset.zip")
    store.write_json("00_inputs/manifest.json", manifest)
    _lock(inp)
    _lock(workspace_data(store))
    return {"files": len(manifest)}


@tool("verify_integrity", "Re-hash inputs and the workspace data copy; fail if anything changed.")
def verify_integrity(store: RunStore, stage: str) -> bool:
    manifest = store.read_json("00_inputs/manifest.json", {})
    inp = store.root / "00_inputs"
    cur = {f"dataset/{k}": v for k, v in _hash_tree(inp / "dataset").items()}
    cur["problem.md"] = _sha(inp / "problem.md")
    cur["dataset.zip"] = _sha(inp / "dataset.zip")
    if cur != manifest:
        raise IntegrityError(f"Input files changed after stage '{stage}': {sorted(set(cur.items()) ^ set(manifest.items()))[:5]}")
    wd = workspace_data(store)
    if wd.exists():
        ws = {f"dataset/{k}": v for k, v in _hash_tree(wd).items()}
        exp = {k: v for k, v in manifest.items() if k.startswith("dataset/")}
        if ws != exp:
            raise IntegrityError(f"Workspace dataset copy modified during '{stage}' (an artifact wrote into the data folder).")
    return True


@tool("profile_dataset", "Describe every dataset file: shape, dtypes, nulls, head.")
def profile_dataset(data_dir: str, max_files: int = 40) -> dict:
    root, files = Path(data_dir), []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        info: dict = {"path": p.relative_to(root).as_posix(), "size_bytes": p.stat().st_size}
        ext = p.suffix.lower()
        try:
            df = None
            if ext in {".csv", ".tsv", ".txt"}:
                df = pd.read_csv(p, sep="\t" if ext == ".tsv" else None, engine="python", nrows=5000)
            elif ext in {".xlsx", ".xls"}:
                sheets = pd.read_excel(p, sheet_name=None, nrows=5000)
                info["sheets"] = {k: list(v.columns) for k, v in sheets.items()}
                df = next(iter(sheets.values()), None)
            elif ext == ".json":
                df = pd.read_json(p)
            elif ext == ".parquet":
                df = pd.read_parquet(p)
            if df is not None:
                info.update(
                    kind="tabular", rows_sampled=len(df),
                    columns={c: str(t) for c, t in df.dtypes.items()},
                    null_counts={c: int(n) for c, n in df.isna().sum().items() if n},
                    head=df.head(5).astype(str).to_dict(orient="records"),
                )
                if ext == ".csv":
                    info["total_rows"] = sum(1 for _ in open(p, "rb")) - 1
            else:
                info["kind"] = "other"
        except Exception as e:
            info.update(kind="unreadable", error=str(e)[:200])
        files.append(info)
        if len(files) >= max_files:
            break
    return {"file_count": len(files), "files": files}
