"""Tool registry. Tools are plain callables registered with a name + description.
Agents list the tools they may use (see app/agents); every call is traced to
traces/tools.jsonl and shown live in the UI."""
from __future__ import annotations

import functools
import time

from .. import tracing

TOOLS: dict[str, dict] = {}


def tool(name: str, description: str):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            ctx = tracing.current()
            t0 = time.time()
            try:
                res = fn(*args, **kwargs)
                if ctx:
                    ctx[0].record_tool(ctx[1], name, _brief(kwargs or args), _brief(res), True, time.time() - t0)
                return res
            except Exception as e:
                if ctx:
                    ctx[0].record_tool(ctx[1], name, _brief(kwargs or args), repr(e), False, time.time() - t0)
                raise

        TOOLS[name] = {"name": name, "description": description, "fn": wrapper}
        return wrapper

    return deco


def _brief(x, limit: int = 1500):
    s = repr(x)
    return s if len(s) <= limit else s[:limit] + "...[truncated]"
