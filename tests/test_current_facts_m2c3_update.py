"""Phase M2-C3 Current Facts Update Processing Tests (ADD, UPDATE, HOLD, Anomalies with Safety & Rollback)."""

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
    create_source_event,
    ensure_experience_metadata_schema,
    get_active_facts,
    get_current_fact,
    get_fact_history,
    save_current_fact,
    supersede_fact,
)
from trace_recall.experience_units import SubjectOwner


@pytest.fixture
def memory_store(tmp_path):
    db_file = tmp_path / "test_m2c3_store.db"
    store = ThreadedConceptMemoryStore(str(db_file))
    ensure_experience_metadata_schema(store)
    return store


def test_add_fact(memory_store):
    """2. ADDテスト"""
    event = create_source_event(memory_store, "私はパズルゲームが好きです", "user", 1, "2026-12-08T10:00:00Z")

    fact = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="hobby",
        fact_text="パズルゲームが好き",
        status=FactStatus.ACTIVE,
        confidence=1.0,
        source_event_id=event.source_event_id,
    )

    assert fact.fact_id.startswith("fact_")
    assert fact.subject_owner == SubjectOwner.USER
    assert fact.attribute == "hobby"
    assert fact.fact_text == "パズルゲームが好き"
    assert fact.status == FactStatus.ACTIVE
    assert fact.supersedes_fact_id is None

    fetched = get_current_fact(memory_store, fact.fact_id)
    assert fetched == fact

    active_facts = get_active_facts(memory_store, subject_owner=SubjectOwner.USER)
    assert len(active_facts) == 1
    assert active_facts[0].fact_id == fact.fact_id

    event_fetched = get_current_fact(memory_store, fact.fact_id)
    assert event_fetched.source_event_id == event.source_event_id


def test_update_fact(memory_store):
    """3. UPDATEテスト"""
    event_old = create_source_event(memory_store, "大阪に住んでいる", "user", 1, "2026-12-01T10:00:00Z")
    fact_old = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="大阪に住んでいる",
        status=FactStatus.ACTIVE,
        source_event_id=event_old.source_event_id,
        fact_id="fact_old",
    )

    event_new = create_source_event(memory_store, "東京に住んでいる", "user", 2, "2026-12-08T10:00:00Z")
    fact_new = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="東京に住んでいる",
        status=FactStatus.ACTIVE,
        source_event_id=event_new.source_event_id,
        supersedes_fact_id=fact_old.fact_id,
    )

    # Old Fact should be SUPERSEDED
    old_fetched = get_current_fact(memory_store, fact_old.fact_id)
    assert old_fetched.status == FactStatus.SUPERSEDED
    assert old_fetched.fact_text == "大阪に住んでいる"  # Text unchanged

    # New Fact should be ACTIVE and supersede fact_old
    assert fact_new.status == FactStatus.ACTIVE
    assert fact_new.supersedes_fact_id == fact_old.fact_id

    # get_active_facts() should only return new fact
    active_facts = get_active_facts(memory_store, subject_owner=SubjectOwner.USER)
    assert len(active_facts) == 1
    assert active_facts[0].fact_id == fact_new.fact_id

    # get_fact_history() should return both new and old
    history = get_fact_history(memory_store, attribute="user.location", subject_owner=SubjectOwner.USER)
    assert len(history) == 2
    assert history[0].fact_id == fact_new.fact_id
    assert history[1].fact_id == fact_old.fact_id


def test_update_anomalies(memory_store):
    """4. UPDATE異常系テスト (A, B, C, D, E)"""
    event = create_source_event(memory_store, "大阪に住んでいる", "user", 1, "2026-12-01T10:00:00Z")
    fact_old = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="大阪に住んでいる",
        status=FactStatus.ACTIVE,
        source_event_id=event.source_event_id,
        fact_id="fact_old",
    )

    # A: target_fact_id does not exist -> ValueError
    with pytest.raises(ValueError, match="unknown supersedes_fact_id"):
        save_current_fact(
            memory_store,
            subject_owner=SubjectOwner.USER,
            attribute="user.location",
            fact_text="東京に住んでいる",
            supersedes_fact_id="nonexistent_id",
        )

    # B: Update target is already SUPERSEDED -> ValueError
    event2 = create_source_event(memory_store, "名古屋に住んでいる", "user", 2, "2026-12-05T10:00:00Z")
    fact_mid = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="user.location",
        fact_text="名古屋に住んでいる",
        supersedes_fact_id=fact_old.fact_id,
        source_event_id=event2.source_event_id,
        fact_id="fact_mid",
    )
    # Now fact_old is SUPERSEDED. Try to supersede fact_old again -> ValueError
    with pytest.raises(ValueError, match="not ACTIVE"):
        save_current_fact(
            memory_store,
            subject_owner=SubjectOwner.USER,
            attribute="user.location",
            fact_text="福岡に住んでいる",
            supersedes_fact_id=fact_old.fact_id,
            source_event_id=event2.source_event_id,
        )

    # C: Subject mismatch -> ValueError
    with pytest.raises(ValueError, match="subject_owner mismatch"):
        save_current_fact(
            memory_store,
            subject_owner=SubjectOwner.SELF,  # Mismatched subject
            attribute="user.location",
            fact_text="東京に住んでいる",
            supersedes_fact_id=fact_mid.fact_id,
            source_event_id=event2.source_event_id,
        )

    # D: Attribute mismatch -> ValueError
    with pytest.raises(ValueError, match="attribute mismatch"):
        save_current_fact(
            memory_store,
            subject_owner=SubjectOwner.USER,
            attribute="preferred_drink",  # Mismatched attribute
            fact_text="コーヒーが好き",
            supersedes_fact_id=fact_mid.fact_id,
            source_event_id=event2.source_event_id,
        )

    # E: UPDATE途中で例外が発生した場合のrollback確認
    fact_target = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="hobby",
        fact_text="読書が好き",
        status=FactStatus.ACTIVE,
        fact_id="fact_hobby_target",
    )

    class MockCursor:
        def __init__(self, real_cursor):
            self._real = real_cursor
        def execute(self, sql, parameters=()):
            if "INSERT OR REPLACE INTO current_facts" in sql:
                raise sqlite3.OperationalError("Simulated DB error during INSERT")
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
    event_err = create_source_event(memory_store, "映画が好き", "user", 3, "2026-12-09T10:00:00Z")
    with pytest.raises(sqlite3.OperationalError, match="Simulated DB error during INSERT"):
        save_current_fact(
            mock_store,
            subject_owner=SubjectOwner.USER,
            attribute="hobby",
            fact_text="映画が好き",
            supersedes_fact_id="fact_hobby_target",
            source_event_id=event_err.source_event_id,
        )

    # Verify rollback: fact_hobby_target must still be ACTIVE, not SUPERSEDED
    target_after_rollback = get_current_fact(memory_store, "fact_hobby_target")
    assert target_after_rollback.status == FactStatus.ACTIVE


def test_hold_fact(memory_store):
    """5. HOLDテスト"""
    event = create_source_event(memory_store, "コーヒーが好き", "user", 1, "2026-12-01T10:00:00Z")
    fact_old = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="preferred_drink",
        fact_text="コーヒーが好き",
        status=FactStatus.ACTIVE,
        source_event_id=event.source_event_id,
    )

    # HOLD decision: no save_current_fact called
    old_fetched = get_current_fact(memory_store, fact_old.fact_id)
    assert old_fetched.status == FactStatus.ACTIVE
    assert old_fetched.fact_text == "コーヒーが好き"

    active_facts = get_active_facts(memory_store, subject_owner=SubjectOwner.USER)
    assert len(active_facts) == 1
    assert active_facts[0].fact_id == fact_old.fact_id

    history = get_fact_history(memory_store, attribute="preferred_drink", subject_owner=SubjectOwner.USER)
    assert len(history) == 1


def test_experience_protection(memory_store):
    """6. Experience保護テスト"""
    event = create_source_event(memory_store, "テスト発話", "user", 1, "2026-12-08T10:00:00Z")

    fact = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="test_attr",
        fact_text="テスト事実1",
        source_event_id=event.source_event_id,
    )

    event2 = create_source_event(memory_store, "テスト発話2", "user", 2, "2026-12-08T11:00:00Z")
    save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="test_attr",
        fact_text="テスト事実2",
        source_event_id=event2.source_event_id,
        supersedes_fact_id=fact.fact_id,
    )

    source_event_fetched = memory_store.conn.execute(
        "SELECT source_text FROM source_events WHERE source_event_id = ?",
        (event.source_event_id,)
    ).fetchone()
    assert source_event_fetched["source_text"] == "テスト発話"
