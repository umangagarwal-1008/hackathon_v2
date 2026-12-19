"""Re-record fixture cassettes:  python -m tests.record_cassettes

Records with the scripted stub model by default. To record against the REAL model instead:
  set RECORD_SOURCE=real (needs OPENAI_API_KEY) - the cassette then holds genuine model output.
Re-run whenever a prompt or skill changes (replay fails with a cassette miss until you do)."""
import os
import shutil
import tempfile
from pathlib import Path

from app import llm
from tests import stub_llm
from tests.harness import CASSETTES, run_to_end

# name -> (selected artifacts, human feedback to send once before approving)
SCENARIOS = {
    "happy": (["mentor", "notebook", "repo", "deployment", "n8n"], None),
    "unfixable": (["notebook"], None),
    "checklist_fix": (["notebook"], None),
    "plan_fix": (["notebook"], None),
    "revise": (["notebook"], "Please add a section on data quality."),
}

if __name__ == "__main__":
    real = os.getenv("RECORD_SOURCE") == "real"
    CASSETTES.mkdir(parents=True, exist_ok=True)
    for name, (selected, feedback) in SCENARIOS.items():
        if real and name != "happy":
            continue  # scripted failure scenarios only make sense with the stub
        path = CASSETTES / f"{name}.json"
        path.unlink(missing_ok=True)
        os.environ.update(LLM_CASSETTE_MODE="record", LLM_CASSETTE_FILE=str(path), RUNS_DIR=tempfile.mkdtemp())
        os.environ.setdefault("OPENAI_API_KEY", "stub")
        stub_llm.reset(name)
        llm.set_source(None if real else stub_llm.stub)
        tmp = Path(tempfile.mkdtemp())
        store, graph, cfg = run_to_end(tmp, selected, revise_first=feedback)
        print(name, "->", store.read_json("run.json")["status"], f"({len(path.read_text().splitlines())} lines)")
        shutil.rmtree(tmp, ignore_errors=True)
