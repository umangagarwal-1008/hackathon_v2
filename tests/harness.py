"""Drive the real LangGraph pipeline end-to-end (used by the regression tests and the cassette recorder)."""
import zipfile
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app import agents  # noqa: F401
from app.graph.builder import build_graph

FIX = Path(__file__).parent / "fixtures"
CASSETTES = FIX / "cassettes"


def make_inputs(tmp: Path) -> tuple[Path, Path]:
    zp = tmp / "dataset.zip"
    with zipfile.ZipFile(zp, "w") as z:
        for f in (FIX / "data").iterdir():
            z.write(f, f.name)
    return FIX / "problem.md", zp


def run_to_end(runs_dir: Path, selected: list[str], revise_first: str | None = None):
    """Returns (store, graph, cfg, states): runs until approval, optionally revises once, approves, runs to the end."""
    from app.tracing import RunStore

    graph = build_graph(MemorySaver())
    md, zp = make_inputs(runs_dir)
    store = RunStore(runs_dir / "run1")
    store.init_run("run1")
    cfg = {"configurable": {"thread_id": "run1"}, "recursion_limit": 300}
    graph.invoke({"run_dir": str(store.root), "md_path": str(md), "zip_path": str(zp), "artifacts": {}}, cfg)
    if revise_first:
        graph.invoke(Command(resume={"action": "revise", "feedback": revise_first}), cfg)
    graph.invoke(Command(resume={"action": "approve", "selected": selected, "note": "ok"}), cfg)
    return store, graph, cfg
