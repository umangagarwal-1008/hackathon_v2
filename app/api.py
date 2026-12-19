"""FastAPI backend + static React frontend.   uvicorn app.api:app --port 8000"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from .graph.state import ARTIFACT_KEYS, ARTIFACT_LABELS
from .packaging import render_plan_md
from .service import RunService
from .settings import AGENT_NAMES, FRONTEND_DIR, get_settings

svc: RunService | None = None


@asynccontextmanager
async def lifespan(_):
    global svc
    from . import agents  # noqa: F401  (register agents/tools)

    svc = RunService()
    yield


app = FastAPI(title="Business Problem -> Artifacts", lifespan=lifespan)


def _store(run_id: str):
    try:
        return svc.store(run_id)
    except KeyError:
        raise HTTPException(404, "Unknown run")


@app.get("/api/config")
def config():
    s = get_settings()
    return {"agents": {n: {"model": s.agent(n).model, "reasoning_effort": s.agent(n).reasoning_effort} for n in AGENT_NAMES},
            "artifacts": [{"key": k, "label": ARTIFACT_LABELS[k]} for k in ARTIFACT_KEYS],
            "max_debug_iterations": s.max_debug_iterations, "api_key_set": bool(s.api_key),
            "cassette_mode": s.cassette_mode}


@app.get("/api/runs")
def list_runs():
    return svc.list_runs()


@app.post("/api/runs")
async def create_run(problem: UploadFile = File(...), dataset: UploadFile = File(...)):
    if not (s := get_settings()).api_key and s.cassette_mode != "replay":
        raise HTTPException(400, "OPENAI_API_KEY is not set in .env")
    return {"run_id": svc.create(await problem.read(), await dataset.read())}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    st = _store(run_id)
    info = st.read_json("run.json", {})
    info["phases"] = st.read_json("phases.json", {})
    info["active"] = run_id in svc._active
    return info


@app.get("/api/runs/{run_id}/plan")
def get_plan(run_id: str):
    st = _store(run_id)
    versions = sorted((st.root / "02_plan").glob("plan_v*.json"), key=lambda p: int(p.stem.split("_v")[1]))
    if not versions:
        return {"plan": None}
    plan = json.loads(versions[-1].read_text(encoding="utf-8"))
    vals = sorted((st.root / "02_plan").glob("validation_v*.json"), key=lambda p: int(p.stem.split("_v")[1]))
    return {"plan": plan, "markdown": render_plan_md(plan), "version": len(versions),
            "validation": json.loads(vals[-1].read_text(encoding="utf-8")) if vals else None,
            "approval": st.read_json("02_plan/approval.json")}


class Approve(BaseModel):
    selected: list[str]
    note: str = ""


class Revise(BaseModel):
    feedback: str


@app.post("/api/runs/{run_id}/approve")
def approve(run_id: str, body: Approve):
    _store(run_id)
    try:
        svc.approve(run_id, body.selected, body.note)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.post("/api/runs/{run_id}/revise")
def revise(run_id: str, body: Revise):
    _store(run_id)
    try:
        svc.revise(run_id, body.feedback)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.post("/api/runs/{run_id}/resume")
def resume(run_id: str):
    _store(run_id)
    try:
        svc.resume(run_id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.get("/api/runs/{run_id}/phases/{phase}")
def phase_detail(run_id: str, phase: str):
    st = _store(run_id)
    io = st.read_json(f"traces/phases/{phase}.json", {})
    logs = [e for e in st.events_since(0) if e["phase"] == phase and e["type"] in {"log", "tool", "phase"}][-500:]
    llm_dir = st.root / "traces" / "llm_calls" / phase
    calls = []
    if llm_dir.exists():
        for f in sorted(llm_dir.glob("*.json")):
            rec = json.loads(f.read_text(encoding="utf-8"))
            calls.append({"file": f.name, **{k: rec.get(k) for k in ("agent", "model", "reasoning_effort", "latency_s", "usage", "cassette")}})
    return {"phase": st.read_json("phases.json", {}).get(phase, {}), "inputs": io.get("inputs"),
            "outputs": io.get("outputs"), "logs": logs, "llm_calls": calls}


@app.get("/api/runs/{run_id}/llm/{phase}/{name}")
def llm_call(run_id: str, phase: str, name: str):
    st = _store(run_id)
    p = (st.root / "traces" / "llm_calls" / phase / name).resolve()
    if st.root.resolve() not in p.parents or not p.exists():
        raise HTTPException(404)
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str, since: int = 0):
    st = _store(run_id)

    async def gen():
        pos = since
        while True:
            new = st.events_since(pos)
            for e in new:
                pos = e["seq"]
                yield {"id": str(e["seq"]), "event": "trace", "data": json.dumps(e)}
            await asyncio.sleep(0.6)

    return EventSourceResponse(gen())


@app.get("/api/runs/{run_id}/tree")
def tree(run_id: str):
    st = _store(run_id)
    out = []
    for p in sorted(st.root.rglob("*")):
        rel = p.relative_to(st.root).as_posix()
        if p.is_file() and "/data/" not in f"/{rel}" and "__pycache__" not in rel and "dataset/" not in rel:
            out.append({"path": rel, "size": p.stat().st_size})
    return out


@app.get("/api/runs/{run_id}/file")
def get_file(run_id: str, path: str, download: bool = False):
    st = _store(run_id)
    p = (st.root / path).resolve()
    if st.root.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    if download:
        return FileResponse(p, filename=p.name)
    if p.stat().st_size > 2_000_000:
        return {"path": path, "content": "(file too large to preview - download it)"}
    return {"path": path, "content": p.read_text(encoding="utf-8", errors="replace")}


app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
