# Business Problem -> Artifact Pipeline

Input: business-problem `.md` + dataset `.zip`. Output: executed notebook (with observations and recommendations), modular repo ZIP, deployment files, n8n workflow, mentor callouts, and an execution/validation report. You choose which to generate.

## Setup and run
```
pip install -r requirements.txt
copy .env.example .env        # OPENAI_API_KEY, OPENAI_BASE_URL, LLM_MODEL, per-agent AGENT_<NAME>_* overrides, TAVILY_API_KEY
python -m ipykernel install --user --name python3
python -m uvicorn app.api:app --port 8000      # then open http://localhost:8000
python -m pytest tests                          # offline regression + unit tests (no API key needed)
```
No Node/npm is needed. The UI is React served as static files from `frontend/` (React and htm are vendored in `frontend/vendor/`).

## Layout
| Path | What |
|---|---|
| `app/graph/` | LangGraph: `builder.py` (main graph + generation sub-graph), `nodes.py` (one node per phase), `state.py` |
| `app/agents/` | Sub-agent definitions (`AgentSpec`: prompt + skills + tools + per-agent model). `planning.py`, `generation.py`, `execution.py` |
| `app/tools/` | Tools: `dataset` (ingest, profile, integrity), `search` (Tavily), `execution` (notebook/repo runners), `checks` (deployment/n8n/mentor), `files` |
| `prompts/` | One `.md` per agent (system `---USER---` user) |
| `skills/` | Reusable guidance `.md` files that agents load (declared in each `AgentSpec`) |
| `app/validation.py` | Validation layers: plan, notebook structure/content, final checklist (`prompts/final_notebook_checklist.md`) |
| `app/tracing.py` | Run folder, phase status, event stream, LLM and tool traces |
| `app/api.py`, `app/service.py` | FastAPI + SSE live stream; runs graphs in threads; SQLite checkpointer |
| `frontend/` | React UI: phase timeline with live status, inputs/outputs/logs/LLM calls per phase, approval screen, run folder browser |
| `tests/` | `unit/`, `regression/` (full graph replayed from cassettes), `record_cassettes.py` |

## Flow (LangGraph)
`ingest -> analyze -> draft_plan -> validate_plan <-> auto_revise -> approval (interrupt) <-> human_revise -> generate_gate -> generate (notebook -> repo/mentor -> deployment -> n8n) -> run_checks <-> debug (max 5) -> observations -> checklist <-> checklist_fix -> package`

- **Human approval** is a LangGraph `interrupt()`. State is checkpointed in `runs/checkpoints.db`, so a run waiting for approval survives a server restart. `generate_gate` refuses to continue unless the current plan hash was approved.
- **Execution limit:** first run plus at most `MAX_DEBUG_ITERATIONS` (5) fix cycles, then FAILED with `raw_files/` and `debugging_report.md`.
- **Input integrity:** inputs are hashed, locked read-only and re-verified after every phase.

## Every run is kept: `runs/<run_id>/`
```
run.json  phases.json
00_inputs/ 01_analysis/ 02_plan/ (plan_vN, validation_vN, human_feedback_vN, approval.json)
03_generation/<artifact>/ (raw files, validation per version)
04_execution/attempt_N/ (issues.json, debugger_patch.json, artifact snapshot, executed notebook)  + workspace/
05_observations/ 06_checklist/ 07_deliverables/
traces/ events.jsonl  tools.jsonl  llm_calls/<phase>/NNNN_<AGENT>.json (prompt, response, model, effort, tokens)  phases/<phase>.json (inputs/outputs)
```
Nothing is deleted or overwritten between versions or between runs.

## Per-agent models
`LLM_MODEL` / `LLM_REASONING_EFFORT` are defaults; `AGENT_<NAME>_MODEL` and `AGENT_<NAME>_REASONING_EFFORT` override one agent. The model and effort used are stored in each LLM trace.

## Regression tests and cassettes
A cassette is a saved set of LLM responses. In `replay` mode the pipeline gets its LLM answers from `tests/fixtures/cassettes/*.json` while everything else (notebook/repo execution, graph routing, approval gate, folder layout) runs for real. The key is `AGENT#n:<hash of prompt+skill templates>`, so editing a prompt or skill makes replay fail with "re-record".
- Re-record with the scripted stub: `python -m tests.record_cassettes`
- Re-record the happy path with the real model: `RECORD_SOURCE=real python -m tests.record_cassettes` (needs API key)

## Notes
- The shipped cassettes were recorded from a scripted stub, not the real model. They prove pipeline behaviour, not LLM output quality.
- Deployment files are only statically checked; they are not built or run. The n8n workflow is validated structurally.
- The notebook runs in the current Python environment's `python3` kernel. Use a venv.
