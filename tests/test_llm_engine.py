from pathlib import Path

from analysisdaily.clustering.clusterer import HdbscanClusterer
from analysisdaily.clustering.embedder import Embedder
from analysisdaily.config import Settings
from analysisdaily.facts.llm_engine import LLMFactEngine
from analysisdaily.ingestion.fixture import load_fixture_dir

FIXTURE = Path(__file__).resolve().parents[1] / "data" / "e2e_sample"


def _engine_and_cluster():
    settings = Settings(embedding_backend="tfidf")
    embedder = Embedder(settings)
    clusters = HdbscanClusterer(embedder).cluster(load_fixture_dir(FIXTURE), "20260902")
    return LLMFactEngine(settings, embedder), max(clusters, key=lambda c: c.size)


def test_llm_selects_original_facts_with_their_quotes(monkeypatch):
    engine, cluster = _engine_and_cluster()
    baseline = engine.rules.analyze(cluster)
    monkeypatch.setattr(engine, "_call", lambda pkg: '{"same_event": true, "fact_ids": [2, 2, true, 999]}')
    result = engine.analyze(cluster)
    assert result.engine == "llm"
    assert result.verified_facts == [baseline.verified_facts[1]]
    assert result.summary == result.verified_facts[0].text
    assert any(q.quote == result.summary for q in result.verified_facts[0].quote_spans)


def test_llm_engine_falls_back_when_unparsable(monkeypatch):
    engine, cluster = _engine_and_cluster()
    monkeypatch.setattr(engine, "_call", lambda pkg: "not json at all")
    result = engine.analyze(cluster)
    assert result.engine == "rules"
    assert result.verified_facts


def test_llm_can_reject_a_mixed_cluster(monkeypatch):
    engine, cluster = _engine_and_cluster()
    monkeypatch.setattr(engine, "_call", lambda pkg: '{"same_event": false, "fact_ids": []}')
    assert not engine.analyze(cluster).verified_facts
