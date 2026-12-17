"""Phase 0-B Hybrid Retrieval Baseline Golden Data Generator.

Executes BM25, Vector, Hybrid RRF, Deduplication, and WorkingMemoryContract
using test-only fixed embeddings and dedicated temporary SQLite storage.
No production files or existing DBs/golden data are modified.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import sys
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TRE_SRC_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "src"))
if TRE_SRC_DIR not in sys.path:
    sys.path.insert(0, TRE_SRC_DIR)

from threaded_concept_memory_probe import ThreadedConceptMemoryStore
from trace_recall.embedding import EmbeddingProvider, CachedEmbeddingProvider
from trace_recall.experience_units import (
    ExperienceExtractionResult,
    ExtractedExperience,
    SubjectBinding,
    SubjectOwner,
)
from trace_recall.extractors.base import ExtractedWord
from trace_recall.experience_save import save_experience_extraction
from trace_recall.retrieval import (
    BM25Retriever,
    VectorRetriever,
    HybridRetriever,
    deduplicate_candidates,
    RetrievalCandidate,
)
from trace_recall.working_memory_contract import (
    build_working_memory_contract,
    render_working_memory,
)

FIXTURES_DIR = os.path.join(SCRIPT_DIR, "fixtures")
EXPECTED_DIR = os.path.join(SCRIPT_DIR, "expected")
REPORTS_DIR = os.path.join(SCRIPT_DIR, "reports")

TEMP_HYBRID_DB_PATH = os.path.join(SCRIPT_DIR, "temp_hybrid_baseline.sqlite")
EMBEDDINGS_FILE = os.path.join(FIXTURES_DIR, "fixed_embeddings.json")
EXPERIENCES_FILE = os.path.join(FIXTURES_DIR, "fixed_experiences.json")
QUERIES_FILE = os.path.join(FIXTURES_DIR, "fixed_queries.json")


class FixedEmbeddingProvider(EmbeddingProvider):
    """Test-only deterministic EmbeddingProvider backed by fixed JSON mapping."""

    def __init__(self, json_path: str) -> None:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self._model_id = data["model_id"]
        self._dimension = data["dimension"]
        self._map = data["embeddings"]
        self.call_count = 0

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int | None:
        return self._dimension

    def embed_document(self, text: str) -> list[float]:
        self.call_count += 1
        clean = text.strip()
        if clean not in self._map:
            raise KeyError(f"Unregistered document text for fixed embedding test: '{clean}'")
        return list(self._map[clean])

    def embed_query(self, text: str) -> list[float]:
        self.call_count += 1
        clean = text.strip()
        if clean not in self._map:
            raise KeyError(f"Unregistered query text for fixed embedding test: '{clean}'")
        return list(self._map[clean])


def load_json(path: str) -> list | dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def to_extraction_result(item: dict) -> ExperienceExtractionResult:
    exp_units = []
    for exp_dict in item["experiences"]:
        words = [ExtractedWord(w["word"], w["weight"]) for w in exp_dict["words"]]
        subs = [
            SubjectBinding(
                owner=SubjectOwner(s["owner"]),
                confidence=s["confidence"],
                evidence=s.get("evidence"),
            )
            for s in exp_dict["subjects"]
        ]
        exp_units.append(ExtractedExperience(text=exp_dict["text"], subjects=subs, words=words))
    return ExperienceExtractionResult(source_text=item["source_text"], experiences=exp_units)


def candidate_to_dict(cand: RetrievalCandidate) -> dict:
    return {
        "thread_id": cand.thread_id,
        "canonical_key": cand.canonical_key,
        "source_text": cand.source_text,
        "score": float(cand.score),
        "rank": cand.rank,
        "created_by": cand.created_by,
        "source_event_id": cand.source_event_id,
        "retrieval_source": cand.retrieval_source,
        "words": list(cand.words),
    }


def run_hybrid_baseline() -> dict:
    if os.path.exists(TEMP_HYBRID_DB_PATH):
        os.remove(TEMP_HYBRID_DB_PATH)

    fixed_exps = load_json(EXPERIENCES_FILE)
    fixed_queries = load_json(QUERIES_FILE)
    fixed_embed_provider = FixedEmbeddingProvider(EMBEDDINGS_FILE)

    # Populate temporary DB with E01..E05
    store = ThreadedConceptMemoryStore(TEMP_HYBRID_DB_PATH)
    store.init_schema()

    fixed_ref_time = datetime(2026, 3, 31, 12, 0, 0, tzinfo=timezone.utc)
    saved_batches = []
    for item in fixed_exps:
        ext_res = to_extraction_result(item)
        batch = save_experience_extraction(
            store,
            ext_res,
            created_by=item["speaker"],
            turn_no=None,
            reference_time=fixed_ref_time,
            enable_temporal_binding=True,
        )
        saved_batches.append(batch)

    # Wrap provider with CachedEmbeddingProvider
    cached_provider = CachedEmbeddingProvider(fixed_embed_provider, cache=store)

    # 1. BM25 Search (BM25Retriever)
    bm25_retriever = BM25Retriever(k1=2.2, b=0.75)
    bm25_results = []
    bm25_candidates_by_query = {}

    for q in fixed_queries:
        cands = bm25_retriever.search(store, q["query_text"], top_k=64)
        bm25_candidates_by_query[q["id"]] = cands
        bm25_results.append({
            "query_id": q["id"],
            "query_text": q["query_text"],
            "candidates_count": len(cands),
            "candidates": [candidate_to_dict(c) for c in cands],
        })

    with open(os.path.join(EXPECTED_DIR, "bm25_results.json"), "w", encoding="utf-8") as f:
        json.dump(bm25_results, f, ensure_ascii=False, indent=2)

    # 2. Vector Search (VectorRetriever & EmbeddingCache)
    vec_retriever = VectorRetriever()
    initial_provider_calls = fixed_embed_provider.call_count

    vector_results = []
    vec_candidates_by_query = {}

    for q in fixed_queries:
        cands = vec_retriever.search(store, q["query_text"], provider=cached_provider, top_k=64)
        vec_candidates_by_query[q["id"]] = cands
        vector_results.append({
            "query_id": q["id"],
            "query_text": q["query_text"],
            "candidates_count": len(cands),
            "candidates": [candidate_to_dict(c) for c in cands],
        })

    calls_after_first_pass = fixed_embed_provider.call_count

    # Verify EmbeddingCache: 2nd pass over queries should use DB cache and NOT increment provider.call_count
    for q in fixed_queries:
        _ = vec_retriever.search(store, q["query_text"], provider=cached_provider, top_k=64)

    calls_after_second_pass = fixed_embed_provider.call_count
    cache_effective = (calls_after_second_pass == calls_after_first_pass)

    with open(os.path.join(EXPECTED_DIR, "vector_results.json"), "w", encoding="utf-8") as f:
        json.dump(vector_results, f, ensure_ascii=False, indent=2)

    # 3. Hybrid RRF Search (HybridRetriever rrf_k=60)
    hybrid_retriever = HybridRetriever()
    hybrid_results = []
    hybrid_candidates_by_query = {}

    for q in fixed_queries:
        bm25_cands = bm25_candidates_by_query[q["id"]]
        vec_cands = vec_candidates_by_query[q["id"]]
        fused = hybrid_retriever.search(bm25_cands, vec_cands, rrf_k=60)
        hybrid_candidates_by_query[q["id"]] = fused
        hybrid_results.append({
            "query_id": q["id"],
            "query_text": q["query_text"],
            "rrf_k": 60,
            "fused_count": len(fused),
            "candidates": [candidate_to_dict(c) for c in fused],
        })

    with open(os.path.join(EXPECTED_DIR, "hybrid_rrf_results.json"), "w", encoding="utf-8") as f:
        json.dump(hybrid_results, f, ensure_ascii=False, indent=2)

    # Reproducibility Check (Pass 1 vs Pass 2 with 1e-9 tolerance before modifying DB state)
    reproducibility_pass = True
    max_score_diff = 0.0

    for q in fixed_queries:
        pass1_fused = hybrid_candidates_by_query[q["id"]]
        p2_bm25 = bm25_retriever.search(store, q["query_text"], top_k=64)
        p2_vec = vec_retriever.search(store, q["query_text"], provider=cached_provider, top_k=64)
        pass2_fused = hybrid_retriever.search(p2_bm25, p2_vec, rrf_k=60)

        if len(pass1_fused) != len(pass2_fused):
            reproducibility_pass = False
            break

        for c1, c2 in zip(pass1_fused, pass2_fused):
            if c1.thread_id != c2.thread_id:
                reproducibility_pass = False
                break
            diff = abs(c1.score - c2.score)
            max_score_diff = max(max_score_diff, diff)
            if diff > 1e-9:
                reproducibility_pass = False
                break

    # 4. Deduplication Audit (deduplicate_candidates)
    # Add a dedicated fixed duplicate experience case (E01 duplicate) to test multi-thread canonical deduplication
    dup_item = {
        "id": "E01_DUP",
        "speaker": "user",
        "source_text": "私は休日に静かなカフェで読書をするのが好きです。",  # Same source text and canonical key
        "experiences": [
            {
                "text": "私は休日に静かなカフェで読書をするのが好きです。",
                "subjects": [{"owner": "USER", "confidence": 1.0, "evidence": "私もカフェ読書が好き"}],
                "words": [
                    {"word": "休日", "weight": 1.0},
                    {"word": "静か", "weight": 1.0},
                    {"word": "カフェ", "weight": 1.0},
                    {"word": "読書", "weight": 1.0},
                    {"word": "好き", "weight": 1.0},
                ],
            }
        ],
    }
    _ = save_experience_extraction(store, to_extraction_result(dup_item), created_by="user", turn_no=6)

    # Re-run hybrid for Q01 on store with duplicate
    q01_bm25 = bm25_retriever.search(store, fixed_queries[0]["query_text"], top_k=64)
    q01_vec = vec_retriever.search(store, fixed_queries[0]["query_text"], provider=cached_provider, top_k=64)
    q01_fused = hybrid_retriever.search(q01_bm25, q01_vec, rrf_k=60)
    deduped_groups = deduplicate_candidates(store, q01_fused, top_k=8)

    dedup_results = []
    for grp in deduped_groups:
        dedup_results.append({
            "canonical_key": grp.canonical_key,
            "representative_thread_id": grp.representative_thread_id,
            "occurrence_count": grp.occurrence_count,
            "score": float(grp.score),
            "group_score": float(grp.group_score),
            "member_thread_ids": grp.member_thread_ids,
            "dominant_created_by": grp.dominant_created_by,
            "words": grp.words,
            "source_texts": grp.source_texts,
        })

    with open(os.path.join(EXPECTED_DIR, "deduplication_results.json"), "w", encoding="utf-8") as f:
        json.dump(dedup_results, f, ensure_ascii=False, indent=2)

    # 5. Hybrid WorkingMemoryContract Output
    hybrid_wm_results = []
    for q in fixed_queries:
        cands = hybrid_candidates_by_query[q["id"]]
        deduped = deduplicate_candidates(store, cands, top_k=8)

        class MockGatedContext:
            def __init__(self, threads):
                self.threads = threads
                self.words = []
                self.suppressed_words = []
                self.summary = "Hybrid RRF experience search"
                self.outcome = "CANDIDATES_SELECTED" if threads else "NO_CANDIDATES"

        mock_gated = MockGatedContext(deduped)
        q_ext_res = to_extraction_result({
            "source_text": q["query_text"],
            "experiences": [{"text": q["query_text"], "subjects": q["subjects"], "words": q["words"]}],
        })

        contract = build_working_memory_contract(
            store,
            query_text=q["query_text"],
            query_extraction=q_ext_res,
            gated=mock_gated,
            retrieval_mode="hybrid",
        )
        rendered = render_working_memory(contract)

        wm_exps = []
        if contract and getattr(contract, "recalled_experiences", None):
            for exp in contract.recalled_experiences:
                wm_exps.append({
                    "thread_id": exp.thread_id,
                    "canonical_key": exp.canonical_key,
                    "score": float(exp.score) if exp.score is not None else 0.0,
                    "recorded_speaker": exp.recorded_speaker,
                    "subjects": [s.owner.value for s in exp.subjects] if exp.subjects else [],
                    "source_text": exp.source_text,
                    "words": exp.words,
                })

        hybrid_wm_results.append({
            "query_id": q["id"],
            "query_text": q["query_text"],
            "rendered_text": rendered,
            "recalled_experiences": wm_exps,
        })

    with open(os.path.join(EXPECTED_DIR, "hybrid_working_memory_results.json"), "w", encoding="utf-8") as f:
        json.dump(hybrid_wm_results, f, ensure_ascii=False, indent=2)

    store.close()
    if os.path.exists(TEMP_HYBRID_DB_PATH):
        os.remove(TEMP_HYBRID_DB_PATH)

    return {
        "cache_effective": cache_effective,
        "dedup_occurrence_count": deduped_groups[0].occurrence_count if deduped_groups else 0,
        "reproducibility_pass": reproducibility_pass,
        "max_score_diff": max_score_diff,
        "queries_processed": len(fixed_queries),
    }


if __name__ == "__main__":
    res = run_hybrid_baseline()
    print("Phase 0-B Hybrid Baseline Execution Result:")
    print(json.dumps(res, ensure_ascii=False, indent=2))
