"""Phase M1 unit tests for BM25, Vector, Hybrid RRF, Deduplication, Caching, and Search Interface."""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from threaded_concept_memory_probe import (
    ActivationEngine,
    ActivationGate,
    ThreadedConceptMemoryStore,
    TraceExtractor,
)
from trace_recall import (
    BM25Retriever,
    CachedEmbeddingProvider,
    EmbeddingCache,
    EmbeddingProvider,
    GeminiEmbeddingProvider,
    HybridRetriever,
    LocalEmbeddingProvider,
    RetrievalCandidate,
    VectorRetriever,
    WorkingMemoryContract,
    build_working_memory_contract,
    deduplicate_candidates,
    extract_and_save_experiences,
    render_working_memory,
    search_experiences,
)
from trace_recall.experience_units import (
    ExtractedExperience,
    ExperienceExtractionResult,
    SubjectBinding,
    SubjectOwner,
)
from trace_recall.extractors.base import ExtractedWord


class DummyEmbeddingProvider(EmbeddingProvider):
    """Deterministic mock embedding provider for testing."""

    def __init__(self, model_id: str = "test-embed", dimension: int = 4) -> None:
        self._model_id = model_id
        self._dimension = dimension

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int | None:
        return self._dimension

    def _generate_vector(self, text: str) -> list[float]:
        # Simple deterministic vector mapping based on string keywords
        if "抹茶" in text or "ラテ" in text:
            return [1.0, 0.0, 0.0, 0.0]
        if "コーヒー" in text:
            return [0.8, 0.2, 0.0, 0.0]
        if "公園" in text or "散歩" in text:
            return [0.0, 1.0, 0.0, 0.0]
        if "ゲーム" in text or "ゼルダ" in text:
            return [0.0, 0.0, 1.0, 0.0]
        return [0.1, 0.1, 0.1, 0.1]

    def embed_document(self, text: str) -> list[float]:
        return self._generate_vector(text)

    def embed_query(self, text: str) -> list[float]:
        return self._generate_vector(text)


class DummyTraceExtractor:
    """Mock extractor for query extraction in tests."""

    def extract_experiences(self, text: str, created_by: str, **kwargs) -> ExperienceExtractionResult:
        words = [ExtractedWord(w, 1.0) for w in text.split() if w] or [ExtractedWord(text, 1.0)]
        return ExperienceExtractionResult(
            source_text=text,
            experiences=[
                ExtractedExperience(
                    text=text,
                    subjects=[SubjectBinding(owner=SubjectOwner.USER, confidence=0.9, evidence=text)],
                    words=words,
                )
            ],
        )


@pytest.fixture
def memory_store(tmp_path):
    db_file = tmp_path / "test_m1_store.db"
    store = ThreadedConceptMemoryStore(str(db_file))

    extractor = DummyTraceExtractor()
    # Save test experience threads
    extract_and_save_experiences(
        store,
        extractor,
        text="今日コンビニで抹茶ラテを飲んだ",
        created_by="user",
        turn_no=1,
    )
    extract_and_save_experiences(
        store,
        extractor,
        text="週末に公園へ散歩に行きたい",
        created_by="user",
        turn_no=2,
    )
    extract_and_save_experiences(
        store,
        extractor,
        text="ゲームのゼルダの伝説が楽しみ",
        created_by="user",
        turn_no=3,
    )
    # Duplicate canonical key / text experience
    extract_and_save_experiences(
        store,
        extractor,
        text="今日コンビニで抹茶ラテを飲んだ",
        created_by="user",
        turn_no=4,
    )
    return store


def test_bm25_retriever(memory_store):
    retriever = BM25Retriever()
    candidates = retriever.search(memory_store, "抹茶ラテ コンビニ", top_k=5)

    assert len(candidates) > 0
    assert "抹茶ラテ" in candidates[0].source_text
    assert candidates[0].retrieval_source == "BM25"
    assert candidates[0].rank == 1
    # Check deterministic order: top score first
    assert candidates[0].score >= candidates[-1].score


def test_vector_retriever(memory_store):
    provider = DummyEmbeddingProvider()
    retriever = VectorRetriever()
    candidates = retriever.search(memory_store, "抹茶ラテ", provider=provider, top_k=5)

    assert len(candidates) > 0
    assert "抹茶ラテ" in candidates[0].source_text
    assert candidates[0].retrieval_source == "VECTOR"


def test_hybrid_rrf_retriever(memory_store):
    provider = DummyEmbeddingProvider()
    bm25 = BM25Retriever()
    vec = VectorRetriever()
    hybrid = HybridRetriever()

    bm25_cands = bm25.search(memory_store, "抹茶ラテ", top_k=5)
    vec_cands = vec.search(memory_store, "抹茶ラテ", provider=provider, top_k=5)

    fused = hybrid.search(bm25_cands, vec_cands, rrf_k=60)
    assert len(fused) > 0
    assert fused[0].retrieval_source == "HYBRID"
    assert fused[0].rank == 1


def test_canonical_deduplication(memory_store):
    provider = DummyEmbeddingProvider()
    vec = VectorRetriever()
    candidates = vec.search(memory_store, "抹茶ラテ", provider=provider, top_k=10)

    # Note: store has 2 threads with "今日コンビニで抹茶ラテを飲んだ"
    raw_count = sum(1 for c in candidates if "抹茶ラテ" in c.source_text)
    assert raw_count == 2

    deduped = deduplicate_candidates(memory_store, candidates, top_k=5)
    # Deduplication groups duplicate canonical keys into 1 GatedThreadGroup
    match_groups = [g for g in deduped if any("抹茶ラテ" in st for st in g.source_texts)]
    assert len(match_groups) == 1
    assert match_groups[0].occurrence_count == 2
    assert len(match_groups[0].member_thread_ids) == 2


def test_embedding_cache_and_model_isolation():
    cache = EmbeddingCache(":memory:")
    provider1 = DummyEmbeddingProvider(model_id="model-a", dimension=4)
    provider2 = DummyEmbeddingProvider(model_id="model-b", dimension=4)

    cached1 = CachedEmbeddingProvider(provider1, cache)
    cached2 = CachedEmbeddingProvider(provider2, cache)

    vec1 = cached1.embed_document("抹茶")
    vec2 = cached2.embed_document("抹茶")

    assert vec1 == [1.0, 0.0, 0.0, 0.0]
    assert vec2 == [1.0, 0.0, 0.0, 0.0]

    # Verify model isolation in cache
    row1 = cache.get("model-a", provider1.config_hash, "document", "抹茶", expected_dimension=4)
    row2 = cache.get("model-b", provider2.config_hash, "document", "抹茶", expected_dimension=4)
    assert row1 == vec1
    assert row2 == vec2


def test_embedding_dimension_mismatch_error():
    cache = EmbeddingCache(":memory:")
    provider = DummyEmbeddingProvider(model_id="model-a", dimension=4)

    # Store a 4-dimensional vector in cache
    cache.put("model-a", provider.config_hash, "document", "test text", [1.0, 2.0, 3.0, 4.0])

    # Requesting with expected_dimension=8 should raise ValueError
    with pytest.raises(ValueError, match="dimension mismatch"):
        cache.get("model-a", provider.config_hash, "document", "test text", expected_dimension=8)


def test_no_zero_vectors_on_error():
    provider = GeminiEmbeddingProvider(api_key="", model_id="gemini-embedding-001")
    with pytest.raises(RuntimeError):
        provider.embed_document("test text")


def test_search_experiences_interface(memory_store):
    extractor = DummyTraceExtractor()
    provider = DummyEmbeddingProvider()

    # Legacy mode requires engine and gate
    engine = MagicMock()
    gate = MagicMock()

    # Legacy mode test
    with patch("trace_recall.experience_integration.recall_experiences") as mock_legacy:
        search_experiences(
            memory_store, extractor, "抹茶", "user",
            retrieval_mode="legacy", engine=engine, gate=gate
        )
        assert mock_legacy.called

    # BM25 mode test
    res_bm25 = search_experiences(memory_store, extractor, "抹茶ラテ", "user", retrieval_mode="bm25")
    assert res_bm25.gated.retrieval_mode == "bm25"
    assert len(res_bm25.gated.threads) > 0

    # Vector mode test
    res_vec = search_experiences(
        memory_store, extractor, "抹茶ラテ", "user",
        retrieval_mode="vector", embedding_provider=provider
    )
    assert res_vec.gated.retrieval_mode == "vector"
    assert len(res_vec.gated.threads) > 0

    # Hybrid mode test
    res_hybrid = search_experiences(
        memory_store, extractor, "抹茶ラテ", "user",
        retrieval_mode="hybrid", embedding_provider=provider
    )
    assert res_hybrid.gated.retrieval_mode == "hybrid"
    assert len(res_hybrid.gated.threads) > 0


def test_working_memory_contract_with_new_retrieval(memory_store):
    extractor = DummyTraceExtractor()
    provider = DummyEmbeddingProvider()

    res = search_experiences(
        memory_store, extractor, "抹茶ラテ", "user",
        retrieval_mode="hybrid", embedding_provider=provider
    )

    contract = build_working_memory_contract(
        memory_store, "抹茶ラテ", res.query_extraction, res.gated
    )

    assert isinstance(contract, WorkingMemoryContract)
    assert len(contract.recalled_experiences) > 0

    exp = contract.recalled_experiences[0]
    assert exp.retrieval_mode == "hybrid"
    assert exp.source_text != ""
    assert exp.recorded_speaker == "user"

    rendered = render_working_memory(contract)
    assert "[Memory context]" in rendered
    assert "抹茶ラテ" in rendered
