import pytest

from app import llm
from tests.harness import CASSETTES


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    llm.set_source(None)
    for k in ("TAVILY_API_KEY", "LLM_CASSETTE_MODE", "LLM_CASSETTE_FILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("MAX_DEBUG_ITERATIONS", "5")
    monkeypatch.setenv("RUNS_DIR", str(tmp_path / "runs"))
    yield
    llm.set_source(None)


@pytest.fixture
def replay(monkeypatch):
    def use(name: str):
        monkeypatch.setenv("LLM_CASSETTE_MODE", "replay")
        monkeypatch.setenv("LLM_CASSETTE_FILE", str(CASSETTES / f"{name}.json"))
    return use
