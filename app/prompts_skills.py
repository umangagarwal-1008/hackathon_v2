"""Loads prompts/<name>.md and skills/<name>.md and renders them for an agent.

Prompt file: system text, a line `---USER---`, user text. {{var}} placeholders.
Skills are appended to the system prompt under '# Skills'.
"""
from __future__ import annotations

import hashlib
import json

from .settings import PROMPTS_DIR, SKILLS_DIR

SEP = "---USER---"


def _read(folder, name: str) -> str:
    p = folder / f"{name}.md"
    if not p.exists():
        raise FileNotFoundError(f"Missing file: {p}")
    return p.read_text(encoding="utf-8")


def render(prompt: str, skills: tuple[str, ...], variables: dict) -> tuple[str, str, str]:
    """Returns (system, user, template_hash). The hash covers the prompt and skill TEMPLATES
    (not the variable values), so editing a prompt or skill invalidates recorded cassettes."""
    raw = _read(PROMPTS_DIR, prompt)
    skill_text = "\n\n".join(f"## Skill: {s}\n{_read(SKILLS_DIR, s)}" for s in skills)
    template_hash = hashlib.sha256((raw + "\n" + skill_text).encode()).hexdigest()[:12]
    for key, value in variables.items():
        if not isinstance(value, str):
            value = json.dumps(value, indent=2, ensure_ascii=False, default=str)
        raw = raw.replace("{{" + key + "}}", value)
    system, _, user = raw.partition(SEP)
    if skill_text:
        system = f"{system.strip()}\n\n# Skills (follow these)\n{skill_text}"
    return system.strip(), user.strip(), template_hash
