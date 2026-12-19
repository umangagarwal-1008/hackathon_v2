"""Run manager: starts / resumes LangGraph runs in background threads.
The SQLite checkpointer lets a run that is waiting for approval (or was interrupted)
continue even after the server restarts."""
from __future__ import annotations

import sqlite3
import tempfile
import threading
import traceback
import uuid
from datetime import datetime
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .graph.builder import build_graph
from .settings import get_settings
from .tracing import RunStore


class RunService:
    def __init__(self):
        self.s = get_settings()
        self.s.runs_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.s.runs_dir / "checkpoints.db", check_same_thread=False)
        self.graph = build_graph(SqliteSaver(conn))
        self._active: set[str] = set()
        self._lock = threading.Lock()
        for run in self.list_runs():  # runs that were mid-flight when the server stopped
            if run["status"] == "RUNNING":
                RunStore(self.s.runs_dir / run["run_id"]).set_run(status="INTERRUPTED")

    # ------------------------------------------------------------- queries
    def store(self, run_id: str) -> RunStore:
        p = (self.s.runs_dir / run_id).resolve()
        if self.s.runs_dir.resolve() not in p.parents or not (p / "run.json").exists():
            raise KeyError(run_id)
        return RunStore(p)

    def list_runs(self) -> list[dict]:
        runs = []
        for d in self.s.runs_dir.iterdir():
            f = d / "run.json"
            if f.exists():
                info = RunStore(d).read_json("run.json", {})
                phases = RunStore(d).read_json("phases.json", {})
                info["current_phase"] = next((k for k, v in phases.items() if v.get("status") in {"running", "waiting"}), None)
                info["active"] = d.name in self._active
                runs.append(info)
        return sorted(runs, key=lambda r: r.get("created", ""), reverse=True)

    # ------------------------------------------------------------- commands
    def create(self, md_bytes: bytes, zip_bytes: bytes) -> str:
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        store = RunStore(self.s.runs_dir / run_id)
        store.init_run(run_id)
        tmp = Path(tempfile.mkdtemp(prefix="upload_"))
        (tmp / "problem.md").write_bytes(md_bytes)
        (tmp / "dataset.zip").write_bytes(zip_bytes)
        self._launch(run_id, {"run_dir": str(store.root), "md_path": str(tmp / "problem.md"),
                              "zip_path": str(tmp / "dataset.zip"), "artifacts": {}})
        return run_id

    def approve(self, run_id: str, selected: list[str], note: str = "") -> None:
        self._require_waiting(run_id)
        self._launch(run_id, Command(resume={"action": "approve", "selected": selected, "note": note}))

    def revise(self, run_id: str, feedback: str) -> None:
        self._require_waiting(run_id)
        self._launch(run_id, Command(resume={"action": "revise", "feedback": feedback}))

    def resume(self, run_id: str) -> None:
        """Continue an INTERRUPTED run from its last checkpoint."""
        if self.store(run_id).read_json("run.json", {}).get("status") != "INTERRUPTED":
            raise ValueError("Only interrupted runs can be resumed.")
        self.store(run_id).set_run(status="RUNNING")
        self._launch(run_id, None)

    def _require_waiting(self, run_id: str) -> None:
        if self.store(run_id).read_json("run.json", {}).get("status") != "WAITING_APPROVAL":
            raise ValueError("This run is not waiting for approval.")

    def _launch(self, run_id: str, payload) -> None:
        with self._lock:
            if run_id in self._active:
                raise ValueError("Run is already executing.")
            self._active.add(run_id)
        threading.Thread(target=self._run, args=(run_id, payload), daemon=True).start()

    def _run(self, run_id: str, payload) -> None:
        store = self.store(run_id)
        try:
            self.graph.invoke(payload, {"configurable": {"thread_id": run_id}, "recursion_limit": 300})
        except Exception as e:
            store.event("log", "run", f"Run stopped: {e}", {"traceback": traceback.format_exc()[-3000:]})
            if store.read_json("run.json", {}).get("status") not in {"FAILED", "COMPLETED"}:
                store.set_run(status="FAILED", failure_reason=str(e))
        finally:
            with self._lock:
                self._active.discard(run_id)
            store.event("run", "run", "run finished or paused", {"status": store.read_json("run.json", {}).get("status")})
