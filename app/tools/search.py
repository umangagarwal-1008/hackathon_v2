"""Tavily web-search tool (supplementary research only)."""
from __future__ import annotations

from ..settings import get_settings
from . import tool


@tool("tavily_search", "Web search via Tavily; returns title/url/snippet bullets.")
def tavily_search(query: str, max_results: int = 3) -> str:
    s = get_settings()
    if not (s.research_enabled and s.tavily_api_key):
        return ""
    from tavily import TavilyClient

    res = TavilyClient(api_key=s.tavily_api_key).search(query, max_results=max_results, search_depth="basic")
    return "\n".join(
        f"- [{r.get('title')}]({r.get('url')}): {(r.get('content') or '')[:500]}" for r in res.get("results", [])
    )
