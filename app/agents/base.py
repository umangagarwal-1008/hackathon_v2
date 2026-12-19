"""AgentSpec: the declarative definition of an (sub-)agent.

name    -> key for per-agent model/effort in .env (AGENT_<name>_MODEL / _REASONING_EFFORT)
prompt  -> prompts/<prompt>.md
skills  -> skills/<skill>.md files injected into the system prompt
tools   -> names from app.tools.TOOLS this agent is allowed to use
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import llm
from ..prompts_skills import render

REGISTRY: dict[str, "AgentSpec"] = {}


@dataclass(frozen=True)
class AgentSpec:
    name: str
    prompt: str
    description: str
    skills: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()

    def __post_init__(self):
        REGISTRY[self.name] = self

    def run(self, **variables):
        """Render prompt + skills, call the model, parse JSON (one repair attempt)."""
        system, user, h = render(self.prompt, self.skills, variables)
        raw = llm.call(self.name, system, user, h)
        try:
            return llm.parse_json(raw)
        except ValueError:
            fixed = llm.call(
                f"{self.name}_REPAIR",
                "Return ONLY the valid JSON object the text below was meant to be. No commentary.",
                raw, "repair",
            )
            return llm.parse_json(fixed)
