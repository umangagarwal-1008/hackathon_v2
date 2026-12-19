"""Configuration from .env, including per-agent model and reasoning effort.

AGENT_<NAME>_MODEL / AGENT_<NAME>_REASONING_EFFORT override LLM_MODEL / LLM_REASONING_EFFORT.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT / "prompts"
SKILLS_DIR = ROOT / "skills"
FRONTEND_DIR = ROOT / "frontend"
load_dotenv(ROOT / ".env")

AGENT_NAMES = [
    "ANALYZER", "PLANNER", "PLAN_VALIDATOR", "PLAN_REVISER", "RESEARCHER",
    "NOTEBOOK_GEN", "NOTEBOOK_VALIDATOR", "REPO_GEN", "DEPLOYMENT_GEN", "N8N_GEN", "MENTOR",
    "DEBUGGER", "OBSERVATIONS", "CHECKLIST_REVIEWER", "CHECKLIST_FIXER",
]


def _b(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if not v else v.strip().lower() in {"1", "true", "yes", "on"}


def _i(name: str, default: int) -> int:
    v = os.getenv(name)
    return int(v) if v else default


@dataclass(frozen=True)
class AgentConfig:
    model: str
    reasoning_effort: str | None


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str | None
    default_model: str
    default_effort: str | None
    temperature: float | None
    max_output_tokens: int | None
    request_timeout_s: int
    tavily_api_key: str | None
    research_enabled: bool
    max_debug_iterations: int
    plan_validation_rounds: int
    notebook_validation_rounds: int
    checklist_fix_rounds: int
    notebook_cell_timeout_s: int
    repo_run_timeout_s: int
    auto_install: bool
    runs_dir: Path
    cassette_mode: str  # off | record | replay
    cassette_file: str | None
    agents: dict = field(default_factory=dict)

    def agent(self, name: str) -> AgentConfig:
        base = name.removesuffix("_REPAIR")
        return self.agents.get(base, AgentConfig(self.default_model, self.default_effort))


def get_settings() -> Settings:
    model = os.getenv("LLM_MODEL", "gpt-6-luna")
    effort = os.getenv("LLM_REASONING_EFFORT") or None
    agents = {
        n: AgentConfig(
            os.getenv(f"AGENT_{n}_MODEL") or model,
            os.getenv(f"AGENT_{n}_REASONING_EFFORT") or effort,
        )
        for n in AGENT_NAMES
    }
    runs = Path(os.getenv("RUNS_DIR") or "runs")
    temp = os.getenv("LLM_TEMPERATURE")
    return Settings(
        api_key=os.getenv("OPENAI_API_KEY", ""),
        base_url=os.getenv("OPENAI_BASE_URL") or None,
        default_model=model,
        default_effort=effort,
        temperature=float(temp) if temp else None,
        max_output_tokens=_i("LLM_MAX_OUTPUT_TOKENS", 0) or None,
        request_timeout_s=_i("LLM_REQUEST_TIMEOUT_S", 600),
        tavily_api_key=os.getenv("TAVILY_API_KEY") or None,
        research_enabled=_b("ENABLE_RESEARCH", True),
        max_debug_iterations=_i("MAX_DEBUG_ITERATIONS", 5),
        plan_validation_rounds=_i("PLAN_VALIDATION_ROUNDS", 3),
        notebook_validation_rounds=_i("NOTEBOOK_VALIDATION_ROUNDS", 2),
        checklist_fix_rounds=_i("CHECKLIST_FIX_ROUNDS", 2),
        notebook_cell_timeout_s=_i("NOTEBOOK_CELL_TIMEOUT_S", 600),
        repo_run_timeout_s=_i("REPO_RUN_TIMEOUT_S", 900),
        auto_install=_b("AUTO_INSTALL_REQUIREMENTS", True),
        runs_dir=runs if runs.is_absolute() else ROOT / runs,
        cassette_mode=os.getenv("LLM_CASSETTE_MODE", "off"),
        cassette_file=os.getenv("LLM_CASSETTE_FILE") or None,
        agents=agents,
    )
