"""Per-run folder layout, phase status, event stream and traces.

Nothing here ever deletes or overwrites history: new versions get new files,
events are append-only.
"""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

_LOCK = threading.RLock()
_CTX: ContextVar = ContextVar("run_ctx", default=None)
_SEQ: dict[str, int] = {}

LAYOUT = [
    "00_inputs", "01_analysis", "02_plan", "03_generation", "04_execution",
    "05_observations", "06_checklist", "07_deliverables", "traces",
]

PHASES = [
    ("ingest", "Ingest inputs"),
    ("analyze", "Analyze problem and data"),
    ("plan", "Draft plan"),
    ("validate_plan", "Validate plan"),
    ("approval", "Human approval"),
    ("gen_notebook", "Generate notebook"),
    ("gen_repo", "Generate repository"),
    ("gen_deployment", "Generate deployment files"),
    ("gen_n8n", "Generate n8n workflow"),
    ("gen_mentor", "Generate mentor callouts"),
    ("execute_debug", "Execute and debug"),
    ("observations", "Observations and recommendations"),
    ("checklist", "Final notebook checklist"),
    ("package", "Package deliverables"),
]
# not_started | running | waiting | done | failed | skipped


def now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


class RunStore:
    def __init__(self, run_dir: str | Path):
        self.root = Path(run_dir)

    # ---------------------------------------------------------- files
    def path(self, *parts: str) -> Path:
        p = self.root.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def write_json(self, rel: str, obj) -> Path:
        p = self.path(*rel.split("/"))
        p.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        return p

    def write_text(self, rel: str, text: str) -> Path:
        p = self.path(*rel.split("/"))
        p.write_text(text, encoding="utf-8")
        return p

    def read_json(self, rel: str, default=None):
        p = self.root / rel
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

    def next_version(self, folder: str, prefix: str) -> int:
        d = self.root / folder
        return len(list(d.glob(f"{prefix}_v*.json"))) + 1 if d.exists() else 1

    # --------------------------------------------------------- run info
    def init_run(self, run_id: str, title: str = "") -> None:
        for d in LAYOUT:
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.write_json("run.json", {"run_id": run_id, "title": title, "status": "RUNNING",
                                     "created": now(), "updated": now(), "models": {}})
        self.write_json("phases.json", {pid: {"label": lbl, "status": "not_started"} for pid, lbl in PHASES})

    def set_run(self, **kw) -> dict:
        with _LOCK:
            info = self.read_json("run.json", {})
            models = kw.pop("models", None)
            info.update(kw, updated=now())
            if models:
                info.setdefault("models", {}).update(models)
            self.write_json("run.json", info)
            return info

    # -------------------------------------------------------- phases
    def set_phase(self, phase: str, status: str, **extra) -> None:
        with _LOCK:
            phases = self.read_json("phases.json", {})
            cur = phases.setdefault(phase, {"label": phase})
            if status == "running" and cur.get("status") != "running":
                cur["started"] = cur.get("started") or now()
            if status in {"done", "failed", "skipped"}:
                cur["ended"] = now()
            cur.update(status=status, **extra)
            self.write_json("phases.json", phases)
        self.event("phase", phase, f"{phase} -> {status}", {"status": status, **extra})

    def phase_io(self, phase: str, inputs=None, outputs=None) -> None:
        with _LOCK:
            rel = f"traces/phases/{phase}.json"
            cur = self.read_json(rel, {})
            if inputs is not None:
                cur["inputs"] = inputs
            if outputs is not None:
                cur["outputs"] = outputs
            self.write_json(rel, cur)

    # --------------------------------------------------------- events
    def event(self, type_: str, phase: str, message: str, data=None) -> None:
        p = self.path("traces", "events.jsonl")
        with _LOCK:
            key = str(p)
            if key not in _SEQ:
                _SEQ[key] = sum(1 for _ in open(p, "rb")) if p.exists() else 0
            _SEQ[key] += 1
            rec = {"seq": _SEQ[key], "ts": now(), "type": type_, "phase": phase, "message": message}
            if data is not None:
                rec["data"] = data
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")

    def events_since(self, since: int = 0) -> list[dict]:
        p = self.root / "traces" / "events.jsonl"
        if not p.exists():
            return []
        out = []
        with open(p, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                if i > since and line.strip():
                    out.append(json.loads(line))
        return out

    # ---------------------------------------------------- llm / tools
    def llm_index(self, agent: str) -> int:
        d = self.root / "traces" / "llm_calls"
        if not d.exists():
            return 0
        return sum(1 for f in d.rglob("*.json") if f.name.split("_", 1)[-1] == f"{agent}.json")

    def record_llm(self, phase: str, agent: str, record: dict) -> None:
        with _LOCK:
            n = sum(1 for _ in (self.root / "traces" / "llm_calls").rglob("*.json")) + 1 \
                if (self.root / "traces" / "llm_calls").exists() else 1
            self.write_json(f"traces/llm_calls/{phase}/{n:04d}_{agent}.json", record)
        self.event("llm", phase, f"LLM call by {agent}", {
            k: record.get(k) for k in ("agent", "model", "reasoning_effort", "latency_s", "usage", "cassette")})

    def record_tool(self, phase: str, tool: str, args, result, ok: bool, seconds: float) -> None:
        line = {"ts": now(), "phase": phase, "tool": tool, "ok": ok, "seconds": round(seconds, 3),
                "args": args, "result": result}
        with _LOCK, open(self.path("traces", "tools.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        self.event("tool", phase, f"tool {tool} {'ok' if ok else 'FAILED'}", {"seconds": round(seconds, 3)})


# --------------------------------------------------------------- context
@contextmanager
def use(store: RunStore, phase: str):
    tok = _CTX.set((store, phase))
    try:
        yield
    finally:
        _CTX.reset(tok)


def current() -> tuple[RunStore, str] | None:
    return _CTX.get()


def log(message: str, data=None) -> None:
    """Live log line attributed to the current phase."""
    ctx = current()
    if ctx:
        ctx[0].event("log", ctx[1], message, data)
    else:
        print(message)
