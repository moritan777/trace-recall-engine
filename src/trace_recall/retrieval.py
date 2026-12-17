"""BM25, Embedding Vector, RRF Hybrid, and Canonical Deduplication for Trace Recall Engine.

This module implements Phase M1 retrieval paths without modifying existing
Production Activation/Gate paths.
"""
from __future__ import annotations

import collections
from dataclasses import dataclass, field
import math
import re
from typing import Any

from .embedding import EmbeddingProvider
from .experience_metadata import get_thread_subject_bindings

try:
    from threaded_concept_memory_probe import GatedThreadGroup
except ImportError:
    @dataclass
    class GatedThreadGroup:  # type: ignore[no-redef]
        canonical_key: str
        representative_thread_id: str
        occurrence_count: int
        score: float
        group_score: float
        base_score: float
        common_bonus: float
        effective_strength: float
        words: list[str]
        direct_words: list[str]
        core_words: list[str]
        support_words: list[str]
        suppressed_words: list[str]
        member_thread_ids: list[str]
        created_by_counts: dict[str, int]
        dominant_created_by: str | None
        source_texts: list[str] = field(default_factory=list)
        source_event_ids: list[str] = field(default_factory=list)
        subject_bindings_by_thread: dict[str, list[Any]] = field(default_factory=dict)


@dataclass
class RetrievalCandidate:
    """One candidate experience thread returned by a search engine."""

    thread_id: str
    canonical_key: str
    source_text: str
    score: float
    rank: int
    created_by: str
    source_event_id: str | None = None
    subject_bindings: list[Any] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    retrieval_source: str = "BM25"  # "BM25", "VECTOR", "HYBRID"
    created_turn: int | None = None
    last_seen_turn: int | None = None


def grams(s: str, n: int = 2) -> list[str]:
    """Extract character n-grams for Japanese BM25 tokenization."""
    cleaned = re.sub(r"[\s、。！？!?「」（）()]", "", s)
    if not cleaned:
        return []
    if len(cleaned) < n:
        return [cleaned]
    return [cleaned[i : i + n] for i in range(len(cleaned) - n + 1)]


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    """Compute cosine similarity between two float vectors."""
    if len(v1) != len(v2) or not v1:
        raise ValueError("Embedding dimension mismatch or empty vector")
    dot = sum(a * b for a, b in zip(v1, v2))
    norm1 = math.sqrt(sum(a * a for a in v1))
    norm2 = math.sqrt(sum(b * b for b in v2))
    if norm1 == 0.0 or norm2 == 0.0:
        raise ValueError("Zero embedding vector encountered")
    return dot / (norm1 * norm2)


class BM25Retriever:
    """Deterministic BM25 retriever over experience thread source_text."""

    def __init__(self, k1: float = 2.2, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b

    def search(
        self,
        store: Any,
        query_text: str,
        top_k: int = 64,
    ) -> list[RetrievalCandidate]:
        """Search experience threads in store using BM25.

        Deterministic tie-breaking: (-score, thread_id).
        """
        threads = store.list_threads(limit=10000)
        if not threads:
            return []

        doc_data: list[tuple[Any, collections.Counter[str], int]] = []
        df: collections.Counter[str] = collections.Counter()

        for thread in threads:
            text = thread.source_text or thread.canonical_key or " ".join(thread.words)
            g = collections.Counter(grams(text, 2))
            doc_data.append((thread, g, sum(g.values())))
            df.update(g.keys())

        n_docs = len(doc_data)
        avg_len = sum(length for _, _, length in doc_data) / max(1, n_docs)
        query_grams = set(grams(query_text, 2))

        scored: list[tuple[float, Any]] = []

        for thread, g, length in doc_data:
            if length == 0:
                continue
            score = 0.0
            for term in query_grams:
                if term in g:
                    doc_freq = df[term]
                    idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
                    tf = g[term]
                    denom = tf + self.k1 * (1.0 - self.b + self.b * (length / avg_len))
                    score += idf * (tf * (self.k1 + 1.0)) / denom
            if score > 0.0:
                scored.append((score, thread))

        # Deterministic sorting on (-score, thread_id)
        scored.sort(key=lambda item: (-item[0], item[1].thread_id))

        results: list[RetrievalCandidate] = []
        for rank, (score, thread) in enumerate(scored[:top_k], 1):
            bindings = getattr(thread, "subject_bindings", [])
            results.append(
                RetrievalCandidate(
                    thread_id=thread.thread_id,
                    canonical_key=thread.canonical_key,
                    source_text=thread.source_text or "",
                    score=float(score),
                    rank=rank,
                    created_by=thread.created_by,
                    source_event_id=thread.source_event_id,
                    subject_bindings=bindings,
                    words=list(thread.words),
                    retrieval_source="BM25",
                    created_turn=thread.created_turn,
                    last_seen_turn=thread.last_seen_turn,
                )
            )
        return results


class VectorRetriever:
    """Vector similarity retriever over experience thread source_text."""

    def search(
        self,
        store: Any,
        query_text: str,
        provider: EmbeddingProvider,
        top_k: int = 64,
    ) -> list[RetrievalCandidate]:
        """Search experience threads in store using embedding vector similarity.

        Deterministic tie-breaking: (-score, thread_id).
        """
        threads = store.list_threads(limit=10000)
        if not threads:
            return []

        query_vec = provider.embed_query(query_text)
        scored: list[tuple[float, Any]] = []

        for thread in threads:
            text = thread.source_text or thread.canonical_key or " ".join(thread.words)
            if not text or not text.strip():
                continue
            doc_vec = provider.embed_document(text)
            sim = cosine_similarity(query_vec, doc_vec)
            scored.append((sim, thread))

        scored.sort(key=lambda item: (-item[0], item[1].thread_id))

        results: list[RetrievalCandidate] = []
        for rank, (sim, thread) in enumerate(scored[:top_k], 1):
            bindings = getattr(thread, "subject_bindings", [])
            results.append(
                RetrievalCandidate(
                    thread_id=thread.thread_id,
                    canonical_key=thread.canonical_key,
                    source_text=thread.source_text or "",
                    score=float(sim),
                    rank=rank,
                    created_by=thread.created_by,
                    source_event_id=thread.source_event_id,
                    subject_bindings=bindings,
                    words=list(thread.words),
                    retrieval_source="VECTOR",
                    created_turn=thread.created_turn,
                    last_seen_turn=thread.last_seen_turn,
                )
            )
        return results


class HybridRetriever:
    """Reciprocal Rank Fusion (RRF) retriever combining BM25 and Vector candidates."""

    def search(
        self,
        bm25_candidates: list[RetrievalCandidate],
        vector_candidates: list[RetrievalCandidate],
        rrf_k: int = 60,
    ) -> list[RetrievalCandidate]:
        """Fuse BM25 and Vector candidate rankings using RRF.

        RRF(d) = sum(1 / (rrf_k + r_m(d))) for m in {BM25, VECTOR}
        Candidates present in neither list get 0 contribution.
        Deterministic tie-breaking: (-rrf_score, thread_id).
        """
        candidate_map: dict[str, RetrievalCandidate] = {}
        bm25_ranks: dict[str, int] = {}
        vector_ranks: dict[str, int] = {}

        for cand in bm25_candidates:
            candidate_map[cand.thread_id] = cand
            bm25_ranks[cand.thread_id] = cand.rank

        for cand in vector_candidates:
            if cand.thread_id not in candidate_map:
                candidate_map[cand.thread_id] = cand
            vector_ranks[cand.thread_id] = cand.rank

        fused_scores: list[tuple[float, RetrievalCandidate]] = []

        for thread_id, cand in candidate_map.items():
            rrf_score = 0.0
            if thread_id in bm25_ranks:
                rrf_score += 1.0 / (rrf_k + bm25_ranks[thread_id])
            if thread_id in vector_ranks:
                rrf_score += 1.0 / (rrf_k + vector_ranks[thread_id])

            fused_cand = RetrievalCandidate(
                thread_id=cand.thread_id,
                canonical_key=cand.canonical_key,
                source_text=cand.source_text,
                score=float(rrf_score),
                rank=0,
                created_by=cand.created_by,
                source_event_id=cand.source_event_id,
                subject_bindings=list(cand.subject_bindings),
                words=list(cand.words),
                retrieval_source="HYBRID",
                created_turn=cand.created_turn,
                last_seen_turn=cand.last_seen_turn,
            )
            fused_scores.append((rrf_score, fused_cand))

        # Deterministic sort on (-rrf_score, thread_id)
        fused_scores.sort(key=lambda item: (-item[0], item[1].thread_id))

        results: list[RetrievalCandidate] = []
        for rank, (score, cand) in enumerate(fused_scores, 1):
            cand.rank = rank
            results.append(cand)
        return results


def deduplicate_candidates(
    store: Any,
    candidates: list[RetrievalCandidate],
    top_k: int = 8,
) -> list[GatedThreadGroup]:
    """Group candidates sharing canonical_key BEFORE top_k truncation.

    Prevents duplicate canonical memories from occupying multiple top_k slots
    while preserving member thread IDs, subject bindings, and source text provenance.
    """
    if not candidates:
        return []

    groups: dict[str, list[RetrievalCandidate]] = collections.defaultdict(list)
    for cand in candidates:
        group_key = cand.canonical_key or cand.source_text or cand.thread_id
        groups[group_key].append(cand)

    aggregated_groups: list[tuple[float, int, str, GatedThreadGroup]] = []

    for group_key, members in groups.items():
        # Representative is candidate with highest score, tiebreak on latest turn / thread_id
        members.sort(key=lambda c: (-c.score, -(c.created_turn or 0), c.thread_id))
        rep = members[0]
        max_score = rep.score

        member_thread_ids = [c.thread_id for c in members]

        created_by_counts: collections.Counter[str] = collections.Counter()
        source_texts: list[str] = []
        source_event_ids: list[str] = []
        subject_bindings_by_thread: dict[str, list[Any]] = {}

        for c in members:
            created_by_counts[c.created_by] += 1
            if c.source_text and c.source_text not in source_texts:
                source_texts.append(c.source_text)
            if c.source_event_id and c.source_event_id not in source_event_ids:
                source_event_ids.append(c.source_event_id)

            # Retrieve subject bindings from store if not already present
            bindings = list(c.subject_bindings)
            if not bindings and hasattr(store, "conn"):
                try:
                    bindings = get_thread_subject_bindings(store, c.thread_id)
                except Exception:
                    bindings = []
            subject_bindings_by_thread[c.thread_id] = bindings

        dominant_created_by = (
            created_by_counts.most_common(1)[0][0] if created_by_counts else rep.created_by
        )

        group_obj = GatedThreadGroup(
            canonical_key=group_key,
            representative_thread_id=rep.thread_id,
            occurrence_count=len(members),
            score=float(max_score),
            group_score=float(max_score),
            base_score=float(max_score),
            common_bonus=0.0,
            effective_strength=1.0,
            words=list(rep.words),
            direct_words=list(rep.words),
            core_words=list(rep.words),
            support_words=[],
            suppressed_words=[],
            member_thread_ids=member_thread_ids,
            created_by_counts=dict(created_by_counts),
            dominant_created_by=dominant_created_by,
            source_texts=source_texts,
            source_event_ids=source_event_ids,
            subject_bindings_by_thread=subject_bindings_by_thread,
        )

        rep_turn = rep.created_turn if rep.created_turn is not None else 0
        aggregated_groups.append((max_score, rep_turn, rep.thread_id, group_obj))

    # Sort groups deterministically on (-max_score, -rep_turn, rep_thread_id) BEFORE truncation
    aggregated_groups.sort(key=lambda item: (-item[0], -item[1], item[2]))

    selected_groups = [g for _, _, _, g in aggregated_groups[:top_k]]
    return selected_groups
