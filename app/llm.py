"""LLM client: per-agent model/effort, full call tracing, and cassette record/replay.

Cassette key = "<AGENT>#<n>:<template-hash>" where n is the n-th call by that agent in
the run. Editing a prompt or skill changes the hash, so replay fails loudly until the
cassette is re-recorded.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from . import tracing
from .settings import get_settings

_lock = threading.Lock()
_source_override = None  # tests may inject: fn(agent, system, user, cfg) -> str | dict


class CassetteMiss(RuntimeError):
    pass


def set_source(fn) -> None:
    global _source_override
    _source_override = fn


def parse_json(text: str):
    text = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        a, b = text.find("{"), text.rfind("}")
        if a == -1 or b <= a:
            raise
        return json.loads(text[a : b + 1])


def _openai_source(agent: str, system: str, user: str, cfg) -> dict:
    from openai import OpenAI

    s = get_settings()
    client = OpenAI(api_key=s.api_key, base_url=s.base_url, timeout=s.request_timeout_s)
    kwargs = {
        "model": cfg.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
    }
    if cfg.reasoning_effort:
        kwargs["reasoning_effort"] = cfg.reasoning_effort
    if s.temperature is not None:
        kwargs["temperature"] = s.temperature
    if s.max_output_tokens:
        kwargs["max_completion_tokens"] = s.max_output_tokens
    last = None
    for attempt in range(3):
        try:
            r = client.chat.completions.create(**kwargs)
            u = getattr(r, "usage", None)
            return {"text": r.choices[0].message.content or "",
                    "usage": {"prompt": getattr(u, "prompt_tokens", None),
                              "completion": getattr(u, "completion_tokens", None)}}
        except Exception as e:
            last = e
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"LLM call failed after retries: {last}")


def _load_cassette(path: str) -> dict:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def call(agent: str, system: str, user: str, template_hash: str) -> str:
    s = get_settings()
    cfg = s.agent(agent)
    ctx = tracing.current()
    store, phase = ctx if ctx else (None, "none")
    idx = store.llm_index(agent) if store else 0
    key = f"{agent}#{idx}:{template_hash}"
    t0 = time.time()
    cassette_used = None

    if s.cassette_mode == "replay":
        data = _load_cassette(s.cassette_file)
        if key not in data:
            raise CassetteMiss(
                f"No recorded response for {key}. A prompt/skill changed or the flow changed - re-record the cassette."
            )
        out, cassette_used = {"text": data[key], "usage": None}, "replay"
    else:
        src = _source_override or _openai_source
        out = src(agent, system, user, cfg)
        if isinstance(out, str):
            out = {"text": out, "usage": None}
        if s.cassette_mode == "record":
            with _lock:
                data = _load_cassette(s.cassette_file)
                data[key] = out["text"]
                Path(s.cassette_file).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            cassette_used = "record"

    if store:
        store.record_llm(phase, agent, {
            "agent": agent, "model": cfg.model, "reasoning_effort": cfg.reasoning_effort,
            "latency_s": round(time.time() - t0, 2), "usage": out.get("usage"), "cassette": cassette_used,
            "template_hash": template_hash, "system": system, "user": user, "response": out["text"],
        })
        store.set_run(models={agent: {"model": cfg.model, "reasoning_effort": cfg.reasoning_effort}})
    return out["text"]
