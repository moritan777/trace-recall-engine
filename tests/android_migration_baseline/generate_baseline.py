"""Phase 0-B Baseline Golden Data Generator for Trace Recall Engine (TRE) Android Migration.

This script executes Phase 0-B tasks without modifying any production code or existing databases.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone

# Ensure TRE src is in sys.path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TRE_SRC_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "src"))
if TRE_SRC_DIR not in sys.path:
    sys.path.insert(0, TRE_SRC_DIR)

from threaded_concept_memory_probe import (
    ThreadedConceptMemoryStore,
    ActivationEngine,
    ActivationGate,
)
from trace_recall.experience_units import (
    ExperienceExtractionResult,
    ExtractedExperience,
    SubjectBinding,
    SubjectOwner,
    ParticipantContext,
)
from trace_recall.extractors.base import ExtractedWord
from trace_recall.experience_save import save_experience_extraction
from trace_recall.temporal_concept import build_production_recall_query
from trace_recall.experience_integration import ExperienceRecallResult
from trace_recall.working_memory_contract import (
    build_working_memory_contract,
    render_working_memory,
)

FIXTURES_DIR = os.path.join(SCRIPT_DIR, "fixtures")
EXPECTED_DIR = os.path.join(SCRIPT_DIR, "expected")
REPORTS_DIR = os.path.join(SCRIPT_DIR, "reports")

TEMP_DB_PATH = os.path.join(SCRIPT_DIR, "temp_baseline.sqlite")
ABNORMAL_DB_PATH = os.path.join(SCRIPT_DIR, "temp_abnormal.sqlite")


def build_fixed_experiences() -> list[dict]:
    """Returns definitions of the 5 fixed experience units."""
    return [
        {
            "id": "E01",
            "speaker": "user",
            "source_text": "私は休日に静かなカフェで読書をするのが好きです。",
            "experiences": [
                {
                    "text": "私は休日に静かなカフェで読書をするのが好きです。",
                    "subjects": [{"owner": "USER", "confidence": 1.0, "evidence": "私は...好きです"}],
                    "words": [
                        {"word": "休日", "weight": 1.0},
                        {"word": "静か", "weight": 1.0},
                        {"word": "カフェ", "weight": 1.0},
                        {"word": "読書", "weight": 1.0},
                        {"word": "好き", "weight": 1.0},
                    ],
                }
            ],
        },
        {
            "id": "E02",
            "speaker": "assistant",
            "source_text": "私は雨の日に家で漫画を読むのが好きです。",
            "experiences": [
                {
                    "text": "私は雨の日に家で漫画を読むのが好きです。",
                    "subjects": [{"owner": "SELF", "confidence": 1.0, "evidence": "私は...好きです"}],
                    "words": [
                        {"word": "雨の日", "weight": 1.0},
                        {"word": "家", "weight": 1.0},
                        {"word": "漫画", "weight": 1.0},
                        {"word": "読む", "weight": 1.0},
                        {"word": "好き", "weight": 1.0},
                    ],
                }
            ],
        },
        {
            "id": "E03",
            "speaker": "user",
            "source_text": "今度、のりこと一緒に海を見に行こう。",
            "experiences": [
                {
                    "text": "今度、のりこと一緒に海を見に行こう。",
                    "subjects": [{"owner": "SHARED", "confidence": 1.0, "evidence": "のりこと一緒に"}],
                    "words": [
                        {"word": "のりこ", "weight": 1.0},
                        {"word": "一緒", "weight": 1.0},
                        {"word": "海", "weight": 1.0},
                        {"word": "見に行く", "weight": 1.0},
                    ],
                }
            ],
        },
        {
            "id": "E04",
            "speaker": "user",
            "source_text": "昨日、公園で黄色い花を見つけました。",
            "experiences": [
                {
                    "text": "昨日、公園で黄色い花を見つけました。",
                    "subjects": [{"owner": "USER", "confidence": 1.0, "evidence": "私が見つけました"}],
                    "words": [
                        {"word": "公園", "weight": 1.0},
                        {"word": "黄色", "weight": 1.0},
                        {"word": "花", "weight": 1.0},
                        {"word": "見つける", "weight": 1.0},
                    ],
                }
            ],
        },
        {
            "id": "E05",
            "speaker": "user",
            "source_text": "友人の田中さんはジャズが好きです。",
            "experiences": [
                {
                    "text": "友人の田中さんはジャズが好きです。",
                    "subjects": [{"owner": "THIRD_PARTY", "confidence": 1.0, "evidence": "友人の田中さん"}],
                    "words": [
                        {"word": "友人", "weight": 1.0},
                        {"word": "田中さん", "weight": 1.0},
                        {"word": "ジャズ", "weight": 1.0},
                        {"word": "好き", "weight": 1.0},
                    ],
                }
            ],
        },
    ]


def build_fixed_queries() -> list[dict]:
    """Returns definitions of the 5 fixed recall queries."""
    return [
        {
            "id": "Q01",
            "query_text": "休日はどんな場所で本を読むのが好き？",
            "words": [
                {"word": "休日", "weight": 1.0},
                {"word": "本", "weight": 1.0},
                {"word": "読む", "weight": 1.0},
                {"word": "好き", "weight": 1.0},
            ],
            "subjects": [{"owner": "USER", "confidence": 1.0, "evidence": "ユーザーの好み"}],
        },
        {
            "id": "Q02",
            "query_text": "のりこは雨の日に何をして過ごす？",
            "words": [
                {"word": "雨の日", "weight": 1.0},
                {"word": "何", "weight": 1.0},
                {"word": "過ごす", "weight": 1.0},
            ],
            "subjects": [{"owner": "SELF", "confidence": 1.0, "evidence": "のりこの行動"}],
        },
        {
            "id": "Q03",
            "query_text": "二人で海に行く話を覚えてる？",
            "words": [
                {"word": "海", "weight": 1.0},
                {"word": "行く", "weight": 1.0},
                {"word": "話", "weight": 1.0},
                {"word": "覚える", "weight": 1.0},
            ],
            "subjects": [{"owner": "SHARED", "confidence": 1.0, "evidence": "二人の約束"}],
        },
        {
            "id": "Q04",
            "query_text": "昨日見つけた花のことを覚えてる？",
            "words": [
                {"word": "花", "weight": 1.0},
                {"word": "覚える", "weight": 1.0},
            ],
            "subjects": [{"owner": "USER", "confidence": 1.0, "evidence": "見つけた花"}],
        },
        {
            "id": "Q05",
            "query_text": "田中さんの好きな音楽は？",
            "words": [
                {"word": "田中さん", "weight": 1.0},
                {"word": "好き", "weight": 1.0},
                {"word": "音楽", "weight": 1.0},
            ],
            "subjects": [{"owner": "THIRD_PARTY", "confidence": 1.0, "evidence": "田中さんの好み"}],
        },
    ]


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


def dump_sqlite_tables(db_path: str) -> dict:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    tables = [
        "words",
        "threads",
        "word_threads",
        "conversation_state",
        "conversation_exposures",
        "source_events",
        "thread_subject_bindings",
        "current_facts",
        "embedding_cache",
    ]
    snapshot = {}
    for t in tables:
        try:
            rows = conn.execute(f"SELECT * FROM {t}").fetchall()
            snapshot[t] = [dict(r) for r in rows]
        except sqlite3.OperationalError:
            snapshot[t] = []
    conn.close()
    return snapshot


def normalize_sqlite_snapshot(snapshot: dict) -> dict:
    norm = {}
    # Replace UUID-like IDs with deterministic placeholders while preserving relations
    id_map = {}

    def map_id(raw_id: str, prefix: str) -> str:
        if not raw_id:
            return raw_id
        if raw_id not in id_map:
            id_map[raw_id] = f"{prefix}_{len(id_map)+1:03d}"
        return id_map[raw_id]

    # Map thread_ids, word_ids, source_event_ids
    for row in snapshot.get("threads", []):
        map_id(row["thread_id"], "NORM_THREAD")
        if row.get("source_event_id"):
            map_id(row["source_event_id"], "NORM_EVENT")

    for row in snapshot.get("words", []):
        map_id(row["word_id"], "NORM_WORD")

    for row in snapshot.get("source_events", []):
        map_id(row["source_event_id"], "NORM_EVENT")

    # Build normalized output
    for table_name, rows in snapshot.items():
        norm_rows = []
        for row in rows:
            r = dict(row)
            if "thread_id" in r and r["thread_id"]:
                r["thread_id"] = map_id(r["thread_id"], "NORM_THREAD")
            if "word_id" in r and r["word_id"]:
                r["word_id"] = map_id(r["word_id"], "NORM_WORD")
            if "source_event_id" in r and r["source_event_id"]:
                r["source_event_id"] = map_id(r["source_event_id"], "NORM_EVENT")
            # Mask dynamic timestamps for exact comparison
            for time_col in ("created_at", "last_seen", "first_seen", "added_at"):
                if time_col in r and r[time_col]:
                    r[time_col] = "<TIMESTAMP>"
            norm_rows.append(r)
        norm[table_name] = norm_rows
    return norm


def run_phase_0b() -> dict:
    os.makedirs(FIXTURES_DIR, exist_ok=True)
    os.makedirs(EXPECTED_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)

    # Check pre-existing DB files
    if os.path.exists(TEMP_DB_PATH):
        os.remove(TEMP_DB_PATH)
    if os.path.exists(ABNORMAL_DB_PATH):
        os.remove(ABNORMAL_DB_PATH)

    # Step 3: Write Fixtures
    fixed_exps = build_fixed_experiences()
    fixed_queries = build_fixed_queries()

    with open(os.path.join(FIXTURES_DIR, "fixed_experiences.json"), "w", encoding="utf-8") as f:
        json.dump(fixed_exps, f, ensure_ascii=False, indent=2)

    with open(os.path.join(FIXTURES_DIR, "fixed_queries.json"), "w", encoding="utf-8") as f:
        json.dump(fixed_queries, f, ensure_ascii=False, indent=2)

    # Step 4: Save Pipeline Baseline
    store = ThreadedConceptMemoryStore(TEMP_DB_PATH)
    store.init_schema()

    save_results_raw = []
    fixed_ref_time = datetime(2026, 3, 31, 12, 0, 0, tzinfo=timezone.utc)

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
        save_results_raw.append({
            "id": item["id"],
            "source_event_id": batch.source_event_id,
            "turn_no": batch.turn_no,
            "created_by": batch.created_by,
            "threads_count": len(batch.threads),
            "threads": [
                {
                    "thread_id": th.thread_id,
                    "source_event_id": th.source_event_id,
                    "source_text": th.source_text,
                    "turn_no": th.turn_no,
                }
                for th in batch.threads
            ],
        })

    with open(os.path.join(EXPECTED_DIR, "save_results.json"), "w", encoding="utf-8") as f:
        json.dump(save_results_raw, f, ensure_ascii=False, indent=2)

    raw_snapshot = dump_sqlite_tables(TEMP_DB_PATH)
    norm_snapshot = normalize_sqlite_snapshot(raw_snapshot)

    with open(os.path.join(EXPECTED_DIR, "sqlite_snapshot.json"), "w", encoding="utf-8") as f:
        json.dump({"raw": raw_snapshot, "normalized": norm_snapshot}, f, ensure_ascii=False, indent=2)

    # Step 5 & 6: Recall & Working Memory Baseline
    engine = ActivationEngine(store)
    gate = ActivationGate(store=store)

    recall_results = []
    wm_results = []

    for q_item in fixed_queries:
        q_ext_res = to_extraction_result({
            "source_text": q_item["query_text"],
            "experiences": [
                {
                    "text": q_item["query_text"],
                    "subjects": q_item["subjects"],
                    "words": q_item["words"],
                }
            ],
        })

        q_semantic_words = [ExtractedWord(w["word"], w["weight"]) for w in q_item["words"]]

        merged_words = build_production_recall_query(
            semantic_words=q_semantic_words,
            reference_time=fixed_ref_time,
            user_utterance=q_item["query_text"],
            window_days=7,
            enable_month_cue=True,
        )

        activation = engine.activate(input_words=merged_words, top_words=20, top_threads=8)
        gated = gate.gate(activation)
        exp_recall_res = ExperienceRecallResult(query_extraction=q_ext_res, activation=activation, gated=gated)

        wm_contract = build_working_memory_contract(
            store,
            query_text=q_item["query_text"],
            query_extraction=q_ext_res,
            gated=gated,
            retrieval_mode="legacy",
        )
        wm_rendered = render_working_memory(wm_contract)

        recalled_candidates = []
        for th in (gated.threads if gated and hasattr(gated, "threads") and gated.threads else []):
            recalled_candidates.append({
                "representative_thread_id": th.representative_thread_id,
                "canonical_key": th.canonical_key,
                "score": float(th.score),
                "group_score": float(th.group_score),
                "words": list(th.words),
                "member_thread_ids": list(th.member_thread_ids),
                "dominant_created_by": th.dominant_created_by,
            })

        recall_results.append({
            "id": q_item["id"],
            "query_text": q_item["query_text"],
            "retrieval_mode": "legacy",
            "candidates_count": len(recalled_candidates),
            "candidates": recalled_candidates,
        })

        wm_experiences = []
        if wm_contract and getattr(wm_contract, "recalled_experiences", None):
            for exp in wm_contract.recalled_experiences:
                wm_experiences.append({
                    "thread_id": exp.thread_id,
                    "canonical_key": exp.canonical_key,
                    "score": float(exp.score) if exp.score is not None else 0.0,
                    "recorded_speaker": exp.recorded_speaker,
                    "subjects": [s.owner.value for s in exp.subjects] if exp.subjects else [],
                    "source_text": exp.source_text,
                    "words": exp.words,
                    "temporal_dates": exp.temporal_dates,
                    "temporal_months": exp.temporal_months,
                })

        wm_results.append({
            "id": q_item["id"],
            "query_text": q_item["query_text"],
            "rendered_text": wm_rendered,
            "recalled_experiences": wm_experiences,
        })

    with open(os.path.join(EXPECTED_DIR, "recall_results.json"), "w", encoding="utf-8") as f:
        json.dump(recall_results, f, ensure_ascii=False, indent=2)

    with open(os.path.join(EXPECTED_DIR, "working_memory_results.json"), "w", encoding="utf-8") as f:
        json.dump(wm_results, f, ensure_ascii=False, indent=2)

    # Step 7: Restart / Persistence Verification
    store.close()
    reopen_store = ThreadedConceptMemoryStore(TEMP_DB_PATH)
    reopen_snapshot = dump_sqlite_tables(TEMP_DB_PATH)
    reopen_engine = ActivationEngine(reopen_store)
    reopen_gate = ActivationGate(store=reopen_store)

    reopen_q01 = fixed_queries[0]
    q01_words = [ExtractedWord(w["word"], w["weight"]) for w in reopen_q01["words"]]
    reopen_merged = build_production_recall_query(
        semantic_words=q01_words,
        reference_time=fixed_ref_time,
        user_utterance=reopen_q01["query_text"],
    )
    reopen_act = reopen_engine.activate(input_words=reopen_merged, top_words=20, top_threads=8)
    reopen_gated = reopen_gate.gate(reopen_act)
    reopen_store.close()

    restart_pass = (
        len(reopen_snapshot["threads"]) == 5
        and len(reopen_snapshot["source_events"]) == 5
        and len(reopen_gated.threads) == len(recall_results[0]["candidates"])
    )

    # Step 8: Abnormal Case Auditing (Dedicated temp_abnormal.sqlite)
    abnormal_store = ThreadedConceptMemoryStore(ABNORMAL_DB_PATH)
    abnormal_store.init_schema()

    abnormal_results = {}

    # Case 1: Empty text experience
    try:
        to_extraction_result({
            "source_text": "",
            "experiences": [{"text": "test", "subjects": [{"owner": "USER", "confidence": 1.0}], "words": [{"word": "test", "weight": 1.0}]}],
        })
        abnormal_results["empty_text_check"] = "FAILED_TO_RAISE"
    except ValueError as ve:
        abnormal_results["empty_text_check"] = f"RAISED_VALUE_ERROR: {ve}"

    # Case 2: UNKNOWN subject owner
    unk_item = {
        "id": "E_UNK",
        "speaker": "user",
        "source_text": "何かどこかで見かけました。",
        "experiences": [
            {
                "text": "何かどこかで見かけました。",
                "subjects": [{"owner": "UNKNOWN", "confidence": 0.5, "evidence": "不明"}],
                "words": [{"word": "見かける", "weight": 1.0}],
            }
        ],
    }
    unk_batch = save_experience_extraction(abnormal_store, to_extraction_result(unk_item), created_by="user")
    abnormal_results["unknown_subject_save"] = f"SUCCESS_THREAD_{unk_batch.threads[0].thread_id}"

    # Case 3: Re-saving identical experience
    re_batch = save_experience_extraction(abnormal_store, to_extraction_result(unk_item), created_by="user")
    abnormal_results["resave_identical_experience"] = f"SUCCESS_THREAD_{re_batch.threads[0].thread_id}"

    # Case 4: Mid-operation exception and transaction persistence
    # Perform begin_turn(), create_source_event(), then raise artificial exception
    eff_turn = abnormal_store.begin_turn()
    try:
        cur = abnormal_store.conn.cursor()
        cur.execute("INSERT INTO source_events VALUES (?, ?, ?, ?, ?)", ("ev_fail_test", "fail text", "user", eff_turn, "2026-03-31T12:00:00Z"))
        abnormal_store.conn.commit()
        # Exception occurs before creating threads or linking
        raise RuntimeError("Artificial mid-save transport crash!")
    except RuntimeError as re_err:
        abnormal_results["mid_save_failure_audit"] = f"CAUGHT_EXCEPTION: {re_err}"

    abnormal_snapshot = dump_sqlite_tables(ABNORMAL_DB_PATH)
    abnormal_store.close()

    # Clean up temp files if desired or keep temp for report
    # We remove temp DBs after audit
    if os.path.exists(TEMP_DB_PATH):
        os.remove(TEMP_DB_PATH)
    if os.path.exists(ABNORMAL_DB_PATH):
        os.remove(ABNORMAL_DB_PATH)

    return {
        "save_count": len(save_results_raw),
        "recall_count": len(recall_results),
        "restart_pass": restart_pass,
        "abnormal_results": abnormal_results,
    }


if __name__ == "__main__":
    res = run_phase_0b()
    print("Phase 0-B Baseline Execution Result:")
    print(json.dumps(res, ensure_ascii=False, indent=2))
