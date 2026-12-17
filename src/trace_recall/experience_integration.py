"""Opt-in end-to-end Experience extraction, persistence, and recall.

This module composes the Phase S1 extractor, Phase S4 save API, existing
legacy Activation/Gate classes, and Phase M1 BM25/Vector/Hybrid search paths.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .embedding import EmbeddingProvider
from .experience_save import SavedExperienceBatch, save_experience_extraction
from .experience_units import ExperienceExtractionResult, ParticipantContext
from .retrieval import (
    BM25Retriever,
    HybridRetriever,
    VectorRetriever,
    deduplicate_candidates,
)

try:
    from threaded_concept_memory_probe import GatedContext
except ImportError:
    @dataclass
    class GatedContext:  # type: ignore[no-redef]
        threads: list[Any]
        words: list[Any] = field(default_factory=list)
        suppressed_words: list[Any] = field(default_factory=list)
        summary: str = ""
        outcome: str = "CANDIDATES_SELECTED"
        topic_reentry_words: list[str] | None = None


@dataclass(frozen=True)
class ExperienceRecallResult:
    query_extraction: ExperienceExtractionResult
    activation: Any
    gated: Any


def extract_and_save_experiences(
    store,
    extractor,
    text: str,
    created_by: str,
    *,
    participants: ParticipantContext | None = None,
    context: list[dict[str, str]] | None = None,
    turn_no: int | None = None,
    source_event_id: str | None = None,
    extractor_version: int = 1,
    reference_time: datetime | None = None,
    enable_temporal_binding: bool = True,
) -> SavedExperienceBatch:
    extraction = extractor.extract_experiences(
        text=text,
        created_by=created_by,
        participants=participants,
        context=context,
    )
    return save_experience_extraction(
        store,
        extraction,
        created_by,
        turn_no=turn_no,
        source_event_id=source_event_id,
        extractor_version=extractor_version,
        reference_time=reference_time,
        enable_temporal_binding=enable_temporal_binding,
    )


def recall_experiences(
    store,
    extractor,
    engine,
    gate,
    query_text: str,
    created_by: str,
    *,
    participants: ParticipantContext | None = None,
    context: list[dict[str, str]] | None = None,
    top_words: int = 20,
    top_threads: int = 8,
) -> ExperienceRecallResult:
    query_extraction = extractor.extract_experiences(
        text=query_text,
        created_by=created_by,
        participants=participants,
        context=context,
    )
    query_words = []
    for unit in query_extraction.experiences:
        query_words.extend(unit.words)
    activation = engine.activate(query_words, top_words=top_words, top_threads=top_threads)
    gated = gate.gate(activation)
    return ExperienceRecallResult(query_extraction, activation, gated)


def search_experiences(
    store,
    extractor,
    query_text: str,
    created_by: str,
    *,
    retrieval_mode: str = "legacy",
    engine: Any = None,
    gate: Any = None,
    embedding_provider: EmbeddingProvider | None = None,
    top_words: int = 20,
    top_threads: int = 8,
    rrf_k: int = 60,
    participants: ParticipantContext | None = None,
    context: list[dict[str, str]] | None = None,
) -> ExperienceRecallResult:
    """Unified search API with opt-in retrieval_mode ('legacy', 'bm25', 'vector', 'hybrid').

    Default retrieval_mode is 'legacy', preserving exact behavior of recall_experiences.
    """
    mode = (retrieval_mode or "legacy").lower()
    if mode not in {"legacy", "bm25", "vector", "hybrid"}:
        raise ValueError(f"Unknown retrieval_mode: {retrieval_mode}. Must be legacy, bm25, vector, or hybrid.")

    if mode == "legacy":
        if engine is None or gate is None:
            raise ValueError("engine and gate parameters are required when retrieval_mode is 'legacy'")
        return recall_experiences(
            store,
            extractor,
            engine,
            gate,
            query_text,
            created_by,
            participants=participants,
            context=context,
            top_words=top_words,
            top_threads=top_threads,
        )

    # Extract query experiences for working memory subject contract
    query_extraction = extractor.extract_experiences(
        text=query_text,
        created_by=created_by,
        participants=participants,
        context=context,
    )

    if mode == "bm25":
        bm25 = BM25Retriever()
        candidates = bm25.search(store, query_text, top_k=max(64, top_threads * 4))
        deduped = deduplicate_candidates(store, candidates, top_k=top_threads)
        gated = GatedContext(
            threads=deduped,
            words=[],
            suppressed_words=[],
            summary="BM25 experience search",
            outcome="CANDIDATES_SELECTED" if deduped else "NO_CANDIDATES",
        )
        setattr(gated, "retrieval_mode", "bm25")
        return ExperienceRecallResult(query_extraction=query_extraction, activation=None, gated=gated)

    if mode == "vector":
        if embedding_provider is None:
            raise ValueError("embedding_provider parameter is required when retrieval_mode is 'vector'")
        vec_retriever = VectorRetriever()
        candidates = vec_retriever.search(store, query_text, provider=embedding_provider, top_k=max(64, top_threads * 4))
        deduped = deduplicate_candidates(store, candidates, top_k=top_threads)
        gated = GatedContext(
            threads=deduped,
            words=[],
            suppressed_words=[],
            summary="Vector embedding experience search",
            outcome="CANDIDATES_SELECTED" if deduped else "NO_CANDIDATES",
        )
        setattr(gated, "retrieval_mode", "vector")
        return ExperienceRecallResult(query_extraction=query_extraction, activation=None, gated=gated)

    # mode == "hybrid"
    if embedding_provider is None:
        raise ValueError("embedding_provider parameter is required when retrieval_mode is 'hybrid'")

    bm25_retriever = BM25Retriever()
    vec_retriever = VectorRetriever()
    bm25_candidates = bm25_retriever.search(store, query_text, top_k=max(64, top_threads * 4))
    vector_candidates = vec_retriever.search(store, query_text, provider=embedding_provider, top_k=max(64, top_threads * 4))

    hybrid = HybridRetriever()
    fused_candidates = hybrid.search(bm25_candidates, vector_candidates, rrf_k=rrf_k)
    deduped = deduplicate_candidates(store, fused_candidates, top_k=top_threads)
    gated = GatedContext(
        threads=deduped,
        words=[],
        suppressed_words=[],
        summary="Hybrid RRF experience search",
        outcome="CANDIDATES_SELECTED" if deduped else "NO_CANDIDATES",
    )
    setattr(gated, "retrieval_mode", "hybrid")
    return ExperienceRecallResult(query_extraction=query_extraction, activation=None, gated=gated)
