"""Phase M2-C3 Integration Tests for apply_fact_update_decision."""

import os
import sys
from pathlib import Path
import pytest
import sqlite3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from threaded_concept_memory_probe import ThreadedConceptMemoryStore
from trace_recall import (
    CurrentFact,
    FactStatus,
    FactUpdateResult,
    apply_fact_update_decision,
    create_source_event,
    ensure_experience_metadata_schema,
    get_active_facts,
    get_current_fact,
    get_fact_history,
    save_current_fact,
)
from trace_recall.experience_units import FactCandidate, SubjectOwner


@pytest.fixture
def memory_store(tmp_path):
    db_file = tmp_path / "test_m2c3_apply_store.db"
    store = ThreadedConceptMemoryStore(str(db_file))
    ensure_experience_metadata_schema(store)
    return store


def test_1_add_normal(memory_store):
    """① ADD正常"""
    event = create_source_event(memory_store, "私はパズルゲームが好きです", "user", 1, "2026-12-08T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER,
        attribute="hobby",
        fact_text="パズルゲームが好き",
        evidence="パズルゲームが好きです",
        confidence=0.9,
    )
    decision = {"decision": "ADD", "target_fact_id": None}

    res = apply_fact_update_decision(memory_store, cand, decision, event.source_event_id)

    assert res.status == "OK"
    assert res.action == "ADD"
    assert res.applied is True
    assert res.fact_id is not None

    fact = get_current_fact(memory_store, res.fact_id)
    assert fact.status == FactStatus.ACTIVE
    assert fact.subject_owner == SubjectOwner.USER
    assert fact.attribute == "hobby"
    assert fact.fact_text == "パズルゲームが好き"
    assert fact.source_event_id == event.source_event_id
    assert fact.supersedes_fact_id is None


def test_2_update_normal(memory_store):
    """② UPDATE正常"""
    event1 = create_source_event(memory_store, "大阪に住んでいる", "user", 1, "2026-12-01T10:00:00Z")
    fact_old = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="大阪に住んでいる",
        status=FactStatus.ACTIVE,
        source_event_id=event1.source_event_id,
        fact_id="fact_loc_old",
    )

    event2 = create_source_event(memory_store, "今は東京に住んでいる", "user", 2, "2026-12-08T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="東京に住んでいる",
        evidence="東京に住んでいる",
        confidence=0.95,
    )
    decision = {"decision": "UPDATE", "target_fact_id": "fact_loc_old"}

    res = apply_fact_update_decision(memory_store, cand, decision, event2.source_event_id)

    assert res.status == "OK"
    assert res.action == "UPDATE"
    assert res.applied is True
    assert res.fact_id is not None

    old_fact = get_current_fact(memory_store, "fact_loc_old")
    assert old_fact.status == FactStatus.SUPERSEDED
    assert old_fact.fact_text == "大阪に住んでいる"

    new_fact = get_current_fact(memory_store, res.fact_id)
    assert new_fact.status == FactStatus.ACTIVE
    assert new_fact.supersedes_fact_id == "fact_loc_old"

    active_facts = get_active_facts(memory_store, subject_owner=SubjectOwner.USER)
    assert len(active_facts) == 1
    assert active_facts[0].fact_id == res.fact_id


def test_3_hold_normal(memory_store):
    """③ HOLD正常"""
    event = create_source_event(memory_store, "コーヒーが好き", "user", 1, "2026-12-01T10:00:00Z")
    fact_old = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="preferred_drink",
        fact_text="コーヒーが好き",
        status=FactStatus.ACTIVE,
        source_event_id=event.source_event_id,
        fact_id="fact_drink_old",
    )

    cand = FactCandidate(
        subject_owner=SubjectOwner.USER,
        attribute="preferred_drink",
        fact_text="最近は紅茶の方が好きかも",
        evidence="紅茶",
        confidence=0.7,
    )
    decision = {"decision": "HOLD", "target_fact_id": "fact_drink_old"}

    res = apply_fact_update_decision(memory_store, cand, decision, event.source_event_id)

    assert res.status == "OK"
    assert res.action == "HOLD"
    assert res.applied is False
    assert res.fact_id is None

    # DB unchanged
    fact_check = get_current_fact(memory_store, "fact_drink_old")
    assert fact_check.status == FactStatus.ACTIVE
    assert len(get_active_facts(memory_store, subject_owner=SubjectOwner.USER)) == 1


def test_4_keep_ignore_review_no_db_change(memory_store):
    """④ KEEP/IGNORE/REVIEWでDB非変更"""
    event = create_source_event(memory_store, "テスト発話", "user", 1, "2026-12-01T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER,
        attribute="test_attr",
        fact_text="テストテキスト",
        evidence="テスト発話",
        confidence=0.8,
    )

    for dec_val in ["KEEP", "IGNORE", "REVIEW"]:
        decision = {"decision": dec_val, "target_fact_id": None}
        res = apply_fact_update_decision(memory_store, cand, decision, event.source_event_id)

        assert res.status == "OK"
        assert res.action == dec_val
        assert res.applied is False
        assert len(get_active_facts(memory_store)) == 0


def test_5_unknown_subject_rejection(memory_store):
    """⑤ UNKNOWN主体で登録拒否"""
    event = create_source_event(memory_store, "誰かの発話", "user", 1, "2026-12-01T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.UNKNOWN,
        attribute="unresolved",
        fact_text="不明な主体",
        evidence="誰かの発話",
        confidence=0.5,
    )
    decision = {"decision": "ADD", "target_fact_id": None}

    res = apply_fact_update_decision(memory_store, cand, decision, event.source_event_id)

    assert res.status == "REJECTED"
    assert res.applied is False
    assert "UNKNOWN subject owner" in res.reason
    assert len(get_active_facts(memory_store)) == 0


def test_6_evidence_mismatch_rejection(memory_store):
    """⑥ Evidence不一致で登録拒否"""
    event = create_source_event(memory_store, "私はパズルゲームが好きです", "user", 1, "2026-12-08T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER,
        attribute="hobby",
        fact_text="パズルゲームが好き",
        evidence="存在しないエビデンス文字列",
        confidence=0.9,
    )
    decision = {"decision": "ADD", "target_fact_id": None}

    res = apply_fact_update_decision(memory_store, cand, decision, event.source_event_id)

    assert res.status == "REJECTED"
    assert res.applied is False
    assert "Evidence string not found" in res.reason
    assert len(get_active_facts(memory_store)) == 0


def test_7_unknown_source_event_rejection(memory_store):
    """⑦ SourceEvent不存在で登録拒否"""
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER,
        attribute="hobby",
        fact_text="読書が好き",
        evidence="読書が好き",
        confidence=0.9,
    )
    decision = {"decision": "ADD", "target_fact_id": None}

    res = apply_fact_update_decision(memory_store, cand, decision, "nonexistent_event_id")

    assert res.status == "REJECTED"
    assert res.applied is False
    assert "Unknown source_event_id" in res.reason
    assert len(get_active_facts(memory_store)) == 0


def test_8_update_nonexistent_target_rejection(memory_store):
    """⑧ UPDATE対象不存在で拒否"""
    event = create_source_event(memory_store, "東京に住んでいる", "user", 1, "2026-12-08T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="東京に住んでいる",
        evidence="東京に住んでいる",
        confidence=0.9,
    )
    decision = {"decision": "UPDATE", "target_fact_id": "nonexistent_fact_id"}

    res = apply_fact_update_decision(memory_store, cand, decision, event.source_event_id)

    assert res.status == "REJECTED"
    assert res.applied is False
    assert "not found" in res.reason
    assert len(get_active_facts(memory_store)) == 0


def test_9_update_non_active_target_rejection(memory_store):
    """⑨ UPDATE対象非ACTIVEで拒否"""
    event1 = create_source_event(memory_store, "大阪に住んでいる", "user", 1, "2026-12-01T10:00:00Z")
    fact_old = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="大阪に住んでいる",
        status=FactStatus.ACTIVE,
        source_event_id=event1.source_event_id,
        fact_id="fact_old_9",
    )

    event2 = create_source_event(memory_store, "名古屋に住んでいる", "user", 2, "2026-12-05T10:00:00Z")
    cand2 = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="user.location", fact_text="名古屋に住んでいる", evidence="名古屋に住んでいる", confidence=0.9
    )
    res2 = apply_fact_update_decision(memory_store, cand2, {"decision": "UPDATE", "target_fact_id": "fact_old_9"}, event2.source_event_id)
    assert res2.status == "OK"

    # fact_old_9 is now SUPERSEDED. Trying to update it again must be rejected.
    event3 = create_source_event(memory_store, "福岡に住んでいる", "user", 3, "2026-12-10T10:00:00Z")
    cand3 = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="user.location", fact_text="福岡に住んでいる", evidence="福岡に住んでいる", confidence=0.9
    )
    res3 = apply_fact_update_decision(memory_store, cand3, {"decision": "UPDATE", "target_fact_id": "fact_old_9"}, event3.source_event_id)

    assert res3.status == "REJECTED"
    assert res3.applied is False
    assert "not ACTIVE" in res3.reason


def test_10_update_subject_mismatch_rejection(memory_store):
    """⑩ Subject不一致で拒否"""
    event1 = create_source_event(memory_store, "ユーザーの場所", "user", 1, "2026-12-01T10:00:00Z")
    save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="大阪に住んでいる",
        status=FactStatus.ACTIVE,
        source_event_id=event1.source_event_id,
        fact_id="fact_user_loc",
    )

    event2 = create_source_event(memory_store, "アシスタントの場所", "assistant", 2, "2026-12-08T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.SELF,  # Mismatch (target is USER)
        attribute="user.location",
        fact_text="東京に住んでいる",
        evidence="アシスタントの場所",
        confidence=0.9,
    )
    decision = {"decision": "UPDATE", "target_fact_id": "fact_user_loc"}

    res = apply_fact_update_decision(memory_store, cand, decision, event2.source_event_id)

    assert res.status == "REJECTED"
    assert res.applied is False
    assert "Subject mismatch" in res.reason


def test_11_update_attribute_mismatch_rejection(memory_store):
    """⑪ Attribute不一致で拒否"""
    event1 = create_source_event(memory_store, "ユーザーの場所", "user", 1, "2026-12-01T10:00:00Z")
    save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="大阪に住んでいる",
        status=FactStatus.ACTIVE,
        source_event_id=event1.source_event_id,
        fact_id="fact_loc_11",
    )

    event2 = create_source_event(memory_store, "好きな飲み物", "user", 2, "2026-12-08T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER,
        attribute="preferred_drink",  # Mismatch (target is user.location)
        fact_text="紅茶が好き",
        evidence="好きな飲み物",
        confidence=0.9,
    )
    decision = {"decision": "UPDATE", "target_fact_id": "fact_loc_11"}

    res = apply_fact_update_decision(memory_store, cand, decision, event2.source_event_id)

    assert res.status == "REJECTED"
    assert res.applied is False
    assert "Attribute mismatch" in res.reason


def test_12_update_rollback_on_failure(memory_store):
    """⑫ UPDATE途中失敗時rollback"""
    event1 = create_source_event(memory_store, "読書が好き", "user", 1, "2026-12-01T10:00:00Z")
    save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="hobby",
        fact_text="読書が好き",
        status=FactStatus.ACTIVE,
        source_event_id=event1.source_event_id,
        fact_id="fact_hobby_rollback",
    )

    class MockCursor:
        def __init__(self, real_cursor):
            self._real = real_cursor
        def execute(self, sql, parameters=()):
            if "INSERT OR REPLACE INTO current_facts" in sql:
                raise sqlite3.OperationalError("Simulated error during INSERT")
            return self._real.execute(sql, parameters)
        def __getattr__(self, name):
            return getattr(self._real, name)

    class MockConn:
        def __init__(self, real_conn):
            self._real = real_conn
        def cursor(self):
            return MockCursor(self._real.cursor())
        def commit(self):
            return self._real.commit()
        def rollback(self):
            return self._real.rollback()
        def execute(self, *args, **kwargs):
            return self._real.execute(*args, **kwargs)

    class MockStore:
        def __init__(self, real_store):
            self.conn = MockConn(real_store.conn)

    mock_store = MockStore(memory_store)
    event2 = create_source_event(memory_store, "映画が好き", "user", 2, "2026-12-08T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="hobby", fact_text="映画が好き", evidence="映画が好き", confidence=0.9
    )
    decision = {"decision": "UPDATE", "target_fact_id": "fact_hobby_rollback"}

    res = apply_fact_update_decision(mock_store, cand, decision, event2.source_event_id)

    assert res.status == "ERROR"
    assert res.applied is False

    # Old fact MUST remain ACTIVE
    target = get_current_fact(memory_store, "fact_hobby_rollback")
    assert target.status == FactStatus.ACTIVE


def test_13_invalid_decision_value_rejection(memory_store):
    """⑬ 不正decision値で拒否"""
    event = create_source_event(memory_store, "テスト", "user", 1, "2026-12-01T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="hobby", fact_text="テスト", evidence="テスト", confidence=0.9
    )

    res = apply_fact_update_decision(memory_store, cand, {"decision": "INVALID_DECISION"}, event.source_event_id)

    assert res.status == "REJECTED"
    assert res.applied is False
    assert "Invalid decision value" in res.reason


def test_14_invalid_target_fact_id_format_rejection(memory_store):
    """⑭ 不正target_fact_idで拒否"""
    event = create_source_event(memory_store, "テスト発話", "user", 1, "2026-12-01T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="hobby", fact_text="テスト", evidence="テスト発話", confidence=0.9
    )

    # ADD decision with non-None target_fact_id -> REJECTED
    res_add = apply_fact_update_decision(
        memory_store, cand, {"decision": "ADD", "target_fact_id": "should_be_none"}, event.source_event_id
    )
    assert res_add.status == "REJECTED"

    # UPDATE decision with None target_fact_id -> REJECTED
    res_upd = apply_fact_update_decision(
        memory_store, cand, {"decision": "UPDATE", "target_fact_id": None}, event.source_event_id
    )
    assert res_upd.status == "REJECTED"


def test_15_fallback_rejection(memory_store):
    """⑮ Fallback時にDB非変更"""
    event = create_source_event(memory_store, "テスト発話", "user", 1, "2026-12-01T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="hobby", fact_text="テスト", evidence="テスト発話", confidence=0.9
    )

    res = apply_fact_update_decision(
        memory_store, cand, {"decision": "ADD", "target_fact_id": None}, event.source_event_id, fallback_used=True
    )

    assert res.status == "REJECTED"
    assert res.applied is False
    assert len(get_active_facts(memory_store)) == 0


def test_16_source_event_preservation(memory_store):
    """⑯ SourceEventが変更されない"""
    event = create_source_event(memory_store, "元テキスト", "user", 1, "2026-12-01T10:00:00Z")
    cand = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="test_attr", fact_text="事実", evidence="元テキスト", confidence=0.9
    )

    apply_fact_update_decision(memory_store, cand, {"decision": "ADD", "target_fact_id": None}, event.source_event_id)

    event_check = memory_store.conn.execute(
        "SELECT source_text FROM source_events WHERE source_event_id = ?", (event.source_event_id,)
    ).fetchone()
    assert event_check["source_text"] == "元テキスト"


def test_17_history_consistency(memory_store):
    """⑰ 履歴整合性"""
    event1 = create_source_event(memory_store, "東京", "user", 1, "2026-12-01T10:00:00Z")
    cand1 = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="user.city", fact_text="東京に住んでいる", evidence="東京", confidence=0.9
    )
    res1 = apply_fact_update_decision(memory_store, cand1, {"decision": "ADD", "target_fact_id": None}, event1.source_event_id)
    assert res1.status == "OK"

    event2 = create_source_event(memory_store, "大阪", "user", 2, "2026-12-05T10:00:00Z")
    cand2 = FactCandidate(
        subject_owner=SubjectOwner.USER, attribute="user.city", fact_text="大阪に引っ越した", evidence="大阪", confidence=0.9
    )
    res2 = apply_fact_update_decision(memory_store, cand2, {"decision": "UPDATE", "target_fact_id": res1.fact_id}, event2.source_event_id)
    assert res2.status == "OK"

    history = get_fact_history(memory_store, attribute="user.city", subject_owner=SubjectOwner.USER)
    assert len(history) == 2
    assert history[0].fact_id == res2.fact_id
    assert history[0].status == FactStatus.ACTIVE
    assert history[1].fact_id == res1.fact_id
    assert history[1].status == FactStatus.SUPERSEDED
